# rollback-across-merge-phases.sh: part of rollback-across-merge.sh, which
# loads it with `.`; it is not run on its own. It holds the stem guard
# (run_stem_guard, the same code as rollback-update.sh's), carry_env,
# the five phases (phase_stopping to phase_starting) and run_from.
# rollback-across-merge.sh loads it before the first phase.
#
# Version: 0.5.0

# The stem guard, run on DUMP_FILE before anything is stopped.
run_stem_guard() {
# ---- verbatim from scripts/rollback-update.sh:1321-1615 (this release) ----
STEMS_AT_RISK_FILE="$BACKUP_DIR/rollback-stems-at-risk"
STORAGE_OVERRIDE_FILE="$STATE_DIR/storage-override.json"

# The projects roots to look under, one per line, no duplicates.
stem_roots() {
    local override="" default
    if [ -f "$STORAGE_OVERRIDE_FILE" ]; then
        if command -v python3 >/dev/null 2>&1; then
            override="$(python3 -c 'import json,sys
try:
    v = json.load(open(sys.argv[1], encoding="utf-8")).get("projects_root") or ""
except Exception:
    v = ""
print(v)' "$STORAGE_OVERRIDE_FILE" 2>/dev/null)"
        else
            override="$(sed -n 's/.*"projects_root"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$STORAGE_OVERRIDE_FILE" 2>/dev/null | head -n 1)"
        fi
    fi
    if [ -n "${PROJECTS_ROOT:-}" ]; then
        default="$PROJECTS_ROOT"
    else
        default="$(backend_path "$(captua_env DATA_DIR /var/lib/dtk)")/projects"
    fi
    [ -z "$override" ] || override="$(backend_path "$override")"
    printf '%s\n%s\n' "$override" "$(backend_path "$default")" | awk 'NF && !seen[$0]++'
}

# backend_path <path>: the path as the backend resolves it. Its settings
# become Path objects resolved against its working directory, which is
# <project>/backend (start.sh cds there): an absolute path as it is, a
# relative one under that directory. Not the project root, where this script
# runs. check_dump_images resolves image paths the same way.
backend_path() {
    case "$1" in
        /*) printf '%s' "$1" ;;
        *)  printf '%s' "$PROJECT_ROOT/backend/$1" ;;
    esac
}

# read_dump_catalogue <dir>: stream the dump once and write, in <dir>,
#   collections  <id>\t<name>\t<stem>          (stem as in the dump, \N for none)
#   records      <id>\t<volume id>
#   images       <record_id>\t<file_path>      (masters not freed to offsite)
# The volumes are the table `collections` with records.collection_id in a
# dump from before revision 600735f4205d, and `volumes` with
# records.volume_id from it on; either is read.
# Exit 0 when the dump has COPY blocks for record_images (with record_id and
# file_path) and records (with id and a volume column); 1 otherwise. COPY text
# escapes a backslash as \\; that is undone in paths and names.
read_dump_catalogue() {
    gunzip -c "$DUMP_FILE" 2>/dev/null | awk -F'\t' -v dir="$1" '
        function cols(line, prefix,    c, n, i) {
            c = line; sub(prefix, "", c); sub(/\) FROM stdin;$/, "", c)
            n = split(c, names, /, /)
            delete col
            for (i = 1; i <= n; i++) col[names[i]] = i
        }
        function unesc(v) { gsub(/\\\\/, "\\", v); return v }
        /^COPY public\.(collections|volumes) \(/ {
            cols($0, "^COPY public\\.(collections|volumes) \\(")
            if (("id" in col) && ("name" in col)) { block = "c"; cid = col["id"]; cname = col["name"]; cstem = ("filename_stem" in col) ? col["filename_stem"] : 0 }
            next
        }
        /^COPY public\.record_images \(/ {
            cols($0, "^COPY public\\.record_images \\(")
            if (("record_id" in col) && ("file_path" in col)) { block = "i"; irec = col["record_id"]; ipath = col["file_path"]; ifreed = ("master_freed_at" in col) ? col["master_freed_at"] : 0; got_i = 1 }
            next
        }
        /^COPY public\.records \(/ {
            cols($0, "^COPY public\\.records \\(")
            if (("id" in col) && (("collection_id" in col) || ("volume_id" in col))) {
                block = "r"; rid = col["id"]; rcol = ("collection_id" in col) ? col["collection_id"] : col["volume_id"]; got_r = 1
            }
            next
        }
        block != "" && $0 == "\\." { block = ""; next }
        block == "c" { print $cid "\t" unesc($cname) "\t" (cstem ? $cstem : "\\N") > (dir "/collections"); next }
        block == "i" { if (!ifreed || $ifreed == "\\N") print $irec "\t" unesc($ipath) > (dir "/images"); next }
        block == "r" { print $rid "\t" $rcol > (dir "/records"); next }
        END { exit (got_i && got_r) ? 0 : 1 }'
}

# check_dump_images <dir>: look for each image of <dir>/images on disk, as
# the backend resolves its path, and write <dir>/missing_by_volume:
#   <volume id or ->\t<name>\t<stem or ->\t<missing>\t<total>\t<first missing path>
# for each volume with at least one image missing.
check_dump_images() {
    local d="$1" rec path full
    : > "$d/checked"
    while IFS="$(printf '\t')" read -r rec path; do
        case "$path" in
            /*) full="$path" ;;
            *)  full="$PROJECT_ROOT/backend/$path" ;;
        esac
        if [ -e "$full" ]; then
            printf '%s\t1\t\n' "$rec"
        else
            printf '%s\t0\t%s\n' "$rec" "$full"
        fi
    done < "$d/images" > "$d/checked"
    : >> "$d/collections"; : >> "$d/records"
    awk -F'\t' '
        FILENAME ~ /\/collections$/ { name[$1] = $2; stem[$1] = $3; next }
        FILENAME ~ /\/records$/     { vol[$1] = $2; next }
        {
            v = ($1 in vol) ? vol[$1] : "\\N"
            if (v == "") v = "\\N"
            total[v]++
            if ($2 == "0") { missing[v]++; if (!(v in example)) example[v] = $3 }
        }
        END {
            for (v in missing) {
                if (v == "\\N") { id = "-"; n = "(no volume)"; st = "-" }
                else { id = v; n = (v in name) ? name[v] : "(not in the backup)"; st = (v in stem && stem[v] != "\\N") ? stem[v] : "-" }
                print id "\t" n "\t" st "\t" missing[v] "\t" total[v] "\t" example[v]
            }
        }' "$d/collections" "$d/records" "$d/checked" | sort -t"$(printf '\t')" -k1,1n > "$d/missing_by_volume"
}

STEM_DB_STARTED=0
stem_guard_db_down() {
    if [ "$STEM_DB_STARTED" -eq 1 ]; then
        $COMPOSE stop db >/dev/null 2>&1 || true
    fi
}
stem_guard_refuse_unanswered() {
    echo "✗ Could not check the current database for volumes with a stem directory"
    echo "  ($1). A check that cannot answer is not a clean result, so the"
    echo "  rollback is refused with nothing changed. Make the database reachable"
    echo "  (sudo systemctl start dtk, or start its container alone) and run this"
    echo "  again."
    stem_guard_db_down
    exit 1
}

echo "→ Checking for volumes the restore would cut off from their files..."
if ! RUNNING_DB="$($COMPOSE ps --services --status running 2>/dev/null)"; then
    stem_guard_refuse_unanswered "docker compose ps failed"
fi
if ! printf '%s\n' "$RUNNING_DB" | grep -qx db; then
    # Only the db container, as update.sh does for its backup; stopped again
    # below if the rollback is refused.
    STEM_DB_STARTED=1
    # Until the rollback is confirmed and step 2 takes over the containers,
    # every exit stops it again: a refusal, a declined confirmation, no
    # terminal, a failed read. Cleared before step 2; no other EXIT trap
    # is set in this script.
    trap 'stem_guard_db_down' EXIT
    $COMPOSE up -d --no-recreate db >/dev/null 2>&1 || stem_guard_refuse_unanswered "the db container could not be started"
fi
# The server is asked through the maintenance database, postgres: a restore
# interrupted between its DROP and its CREATE leaves no application database
# to connect to, and that is the state the retry this script prints exists to
# repair.
for i in $(seq 1 30); do
    if $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d postgres >/dev/null 2>&1; then
        break
    fi
    [ "$i" -lt 30 ] || stem_guard_refuse_unanswered "the database did not become ready in 60s"
    sleep 2
done
if ! DB_EXISTS="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -At \
        -c "SELECT 1 FROM pg_database WHERE datname = '$DATABASE_NAME'" 2>/dev/null)"; then
    stem_guard_refuse_unanswered "the query failed"
fi
# The volumes table: `volumes` from revision 600735f4205d on, `collections`
# before it.
VOLUMES_TABLE=""
HAS_STEM_COLUMN=""
if [ -n "$DB_EXISTS" ]; then
    if ! VOLUMES_TABLE="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At \
            -c "SELECT CASE WHEN to_regclass('public.volumes') IS NOT NULL THEN 'volumes' WHEN to_regclass('public.collections') IS NOT NULL THEN 'collections' END" 2>/dev/null)"; then
        stem_guard_refuse_unanswered "the query failed"
    fi
    case "$VOLUMES_TABLE" in
        volumes|collections|"") ;;
        *) stem_guard_refuse_unanswered "the volumes table could not be told apart" ;;
    esac
    # A database with a schema version and neither table is one this check
    # cannot read; it is not a database without volumes.
    if [ -z "$VOLUMES_TABLE" ]; then
        if ! HAS_SCHEMA_VERSION="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At \
                -c "SELECT to_regclass('public.alembic_version')" 2>/dev/null)"; then
            stem_guard_refuse_unanswered "the query failed"
        fi
        if [ -n "$HAS_SCHEMA_VERSION" ]; then
            echo "✗ The current database has a schema version (alembic_version) but neither"
            echo "  a volumes nor a collections table, so this script cannot tell which"
            echo "  volumes the restore would cut off from their files. The rollback is"
            echo "  refused with nothing changed. Check the database by hand before running"
            echo "  this again."
            stem_guard_db_down
            exit 1
        fi
    fi
    # A schema from before the stem migration has the table without the
    # column; then no volume has a stem in the current database.
    if [ -n "$VOLUMES_TABLE" ] && ! HAS_STEM_COLUMN="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At \
            -c "SELECT 1 FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '$VOLUMES_TABLE' AND column_name = 'filename_stem'" 2>/dev/null)"; then
        stem_guard_refuse_unanswered "the query failed"
    fi
fi
STEMS_AT_RISK=""
DUMP_CHECKED=1
STEM_WORK="$(umask 077; mktemp -d "${TMPDIR:-/tmp}/dtk-stem-guard.XXXXXX")" \
    || stem_guard_refuse_unanswered "no temporary directory for reading the backup"
# The backup's own images, against the disk.
if read_dump_catalogue "$STEM_WORK"; then
    : >> "$STEM_WORK/images"
    check_dump_images "$STEM_WORK"
    while IFS="$(printf '\t')" read -r vid vname vstem vmiss vtotal vex; do
        [ -n "$vid" ] || continue
        STEMS_AT_RISK="${STEMS_AT_RISK}$(printf '%s\t%s\t%s\t%s\t%s\t%s' "$vid" "$vname" "$vstem" "$vmiss" "$vtotal" "$vex")"$'\n'
    done < "$STEM_WORK/missing_by_volume"
else
    DUMP_CHECKED=0
fi
# The current database: volumes with a stem directory that the backup does
# not have (or, when the backup could not be read, every one of them).
if [ -z "$DB_EXISTS" ]; then
    # Dropped and not created again: a restore interrupted after its DROP.
    echo "  The database $DATABASE_NAME does not exist: an interrupted restore removed it."
    echo "  It holds no volume, so none can lose its files."
elif [ -z "$VOLUMES_TABLE" ]; then
    # Dropped, or never created, with no schema version either: a restore
    # that failed part-way leaves this.
    echo "  The current database has no volumes table, so no volume can lose its files."
elif [ -z "$HAS_STEM_COLUMN" ]; then
    echo "  The current database predates file name stems, so no volume in it has a"
    echo "  stem directory to lose; the backup's own images are still checked."
else
    if ! STEMMED="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -F "$(printf '\t')" \
            -c "SELECT id, translate(name, E'\t\n\r', '   '), filename_stem FROM $VOLUMES_TABLE WHERE filename_stem IS NOT NULL ORDER BY id" 2>/dev/null)"; then
        rm -rf "$STEM_WORK"
        stem_guard_refuse_unanswered "the query failed"
    fi
    if [ -n "$STEMMED" ]; then
        ROOTS="$(stem_roots)"
        while IFS="$(printf '\t')" read -r vid vname vstem; do
            [ -n "$vid" ] || continue
            vdir=""
            while IFS= read -r root; do
                [ -n "$root" ] || continue
                if [ -d "$root/$vstem" ]; then vdir="$root/$vstem"; break; fi
            done <<< "$ROOTS"
            [ -n "$vdir" ] || continue
            if [ "$DUMP_CHECKED" -eq 1 ]; then
                if cut -f1 "$STEM_WORK/collections" 2>/dev/null | grep -qxF "$vid"; then
                    continue
                fi
                STEMS_AT_RISK="${STEMS_AT_RISK}$(printf '%s\t%s\t%s\tnot-in-backup\t-\t%s' "$vid" "$vname" "$vstem" "$vdir")"$'\n'
            else
                STEMS_AT_RISK="${STEMS_AT_RISK}$(printf '%s\t%s\t%s\tunknown\t-\t%s' "$vid" "$vname" "$vstem" "$vdir")"$'\n'
            fi
        done <<< "$STEMMED"
    fi
fi
rm -rf "$STEM_WORK"

if [ -n "$STEMS_AT_RISK" ]; then
    if ! ( umask 077
           {
               echo "# rollback-update.sh, $(date +%Y-%m-%dT%H:%M:%S%z): volumes whose images, as the"
               echo "# backup being restored records them, are not on disk now, or that the backup"
               echo "# does not have."
               echo "# dump: $DUMP_FILE"
               if [ "$ACCEPT_LOST_STEMS" -eq 1 ]; then
                   echo "# accepted: yes (--accept-lost-stems)"
               else
                   echo "# accepted: no"
               fi
               if [ "$DUMP_CHECKED" -eq 1 ]; then
                   echo "# dump-check: per image"
               else
                   echo "# dump-check: not possible; every volume with a stem directory is listed"
               fi
               printf 'id\tname\tfilename_stem\timages_missing\timages_total\texample\n'
               printf '%s' "$STEMS_AT_RISK"
           } > "$STEMS_AT_RISK_FILE.tmp" ) || ! mv -f "$STEMS_AT_RISK_FILE.tmp" "$STEMS_AT_RISK_FILE"; then
        rm -f "$STEMS_AT_RISK_FILE.tmp" 2>/dev/null || true
        echo "✗ Could not write the list of volumes at risk to $STEMS_AT_RISK_FILE."
        echo "  Aborting with nothing changed — the database is untouched."
        stem_guard_db_down
        exit 1
    fi
    if [ "$ACCEPT_LOST_STEMS" -ne 1 ]; then
        echo "✗ Restoring this backup may cut volumes off from their files:"
        while IFS="$(printf '\t')" read -r vid vname vstem vmiss vtotal vex; do
            [ -n "$vid" ] || continue
            case "$vmiss" in
                not-in-backup) echo "    id $vid  \"$vname\"  stem $vstem: not in the backup; its files are in $vex" ;;
                unknown)       echo "    id $vid  \"$vname\"  stem $vstem: its files are in $vex" ;;
                *)  if [ "$vid" = "-" ]; then
                        echo "    no volume: $vmiss of $vtotal images not on disk, e.g. $vex"
                    else
                        echo "    id $vid  \"$vname\"  stem $vstem: $vmiss of $vtotal images not on disk, e.g. $vex"
                    fi ;;
            esac
        done <<< "$STEMS_AT_RISK"
        echo "  After the rollback the catalogue would be as it is in the backup"
        echo "  $DUMP_FILE."
        echo "  Its records would point at image files that are not where it says,"
        echo "  for instance because they were moved into the volume's stem directory"
        echo "  after the backup was taken; and a volume the backup does not have would"
        echo "  be gone from the catalogue, its files left in its directory. Masters"
        echo "  freed to offsite storage are not counted."
        if [ "$DUMP_CHECKED" -ne 1 ]; then
            echo "  The backup's images could not be read, so every volume with a stem"
            echo "  directory is listed; some of them may be safe."
        fi
        echo "  The list is in $STEMS_AT_RISK_FILE."
        echo "  Nothing has been changed. To roll back anyway, accepting this, run the"
        echo "  same command again with --accept-lost-stems."
        stem_guard_db_down
        exit 1
    fi
    echo "  --accept-lost-stems: rolling back anyway. The volumes at risk are listed"
    echo "  in $STEMS_AT_RISK_FILE."
    # A retry of an interrupted run is the same decision.
    RESUME_CMD="$RESUME_CMD --accept-lost-stems"
else
    echo "  None."
fi
echo ""
# ---- end of the verbatim copy ----
}

# carry_env: the merged checkout's .env, at <post>/.env, copied over the
# old checkout's, with the old file's owner and mode, through a temporary
# file renamed over it; the old one kept first, 0600, at the record's
# envkeep. Both durable. Nothing when they are the same or the merged
# checkout has none.
carry_env() {
    python3 -c '
import os, sys, time
src, dst, kept = sys.argv[1:4]
def fsync_dir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
def write(path, data, mode, owner=None):
    tmp = path + ".tmp"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(fd, mode)
        if owner:
            os.fchown(fd, *owner)
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.rename(tmp, path)
    fsync_dir(os.path.dirname(path))
if not os.path.lexists(src):
    print("  The merged checkout has no .env; the old checkout keeps its own.")
    sys.exit(0)
with open(src, "rb") as f:
    new = f.read()
st = os.lstat(dst)
if not os.path.isfile(dst) or os.path.islink(dst):
    sys.exit("%s is not a regular file" % dst)
with open(dst, "rb") as f:
    old = f.read()
if old == new:
    print("  .env: the same in both checkouts.")
    sys.exit(0)
# A keep this rollback wrote in an earlier run (cut off before the copy
# below) already holds the old .env: it is not written again.
if not os.path.lexists(kept):
    write(kept, old, 0o600)
write(dst, new, st.st_mode & 0o7777, (st.st_uid, st.st_gid))
print("  .env: the merged checkout'"'"'s, copied over the old one (kept as %s)." % kept)
' "$A_POST/.env" "$A_ROOT/.env" "$A_ENVKEEP"
}

# ---------------------------------------------------------------------------
# The phases.
# ---------------------------------------------------------------------------
phase_stopping() {
    set_phase stopping || exit 1
    echo "→ Stopping dtk, with the start flag set..."
    if crossing_absent "$UNRESOLVED_FLAG"; then
        state_write 600 "$UNRESOLVED_FLAG" "" || { echo "✗ Could not set the start flag $UNRESOLVED_FLAG."; exit 1; }
    fi
    ensure_unresolved_dropin || { echo "✗ Could not install the start guard ($UNRESOLVED_DROPIN)."; exit 1; }
    systemctl stop dtk 2>/dev/null || true
    $COMPOSE down --remove-orphans
    if ! wait_backend_stopped; then
        echo "✗ The backend did not stop (systemctl status dtk; pgrep -af uvicorn)."
        exit 1
    fi
}

phase_restoring() {
    local now
    db_env_check "restoring" || exit 1
    set_phase restoring || exit 1
    if [ "$A_DUMP" = none ]; then
        echo "→ No database restore: the crossed install never migrated."
        return 0
    fi
    echo "→ Restoring the database from $A_DUMP..."
    db_ready || { echo "✗ The database did not become ready."; exit 1; }
    $COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -v ON_ERROR_STOP=1 \
        -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DATABASE_NAME' AND pid <> pg_backend_pid();" \
        >/dev/null
    $COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -v ON_ERROR_STOP=1 \
        -c "DROP DATABASE IF EXISTS \"$DATABASE_NAME\";" \
        -c "CREATE DATABASE \"$DATABASE_NAME\" OWNER \"$DATABASE_USER\";" \
        >/dev/null
    if ! ( set -o pipefail; gunzip -c "$A_DUMP" | $COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -v ON_ERROR_STOP=1 >/dev/null ); then
        echo "✗ Restore FAILED while loading the dump; the database may be partial."
        exit 1
    fi
    if ! now="$(db_restore_check "$A_DUMP" "$A_DIGEST")"; then
        echo "✗ After the load the database is not the dump's: $now."
        exit 1
    fi
    $COMPOSE down --remove-orphans
    echo "  ✓ The database is the dump's."
}

phase_exchanging() {
    local st
    set_phase exchanging || exit 1
    st="$(dirs_state)"
    if [ "$st" = before ]; then
        echo "→ Exchanging $A_ROOT and $A_PRE..."
        crossing_sync || exit 1
        crossing_exchange "$A_ROOT" "$A_PRE" || true
        st="$(dirs_state)"
        [ "$st" = exchanged ] || { echo "✗ After the exchange, $A_ROOT and $A_PRE are not exchanged."; exit 1; }
        crossing_sync || exit 1
    fi
    fail_point exchanged
    if [ "$st" = exchanged ]; then
        run_as_repo_owner mv -- "$A_PRE" "$A_POST" || { echo "✗ Could not rename $A_PRE to $A_POST."; exit 1; }
        st="$(dirs_state)"
        crossing_sync || exit 1
    fi
    [ "$st" = renamed ] || { echo "✗ The checkouts are not as the exchange leaves them."; exit 1; }
    echo "  ✓ The old checkout ($A_OLD) is at $A_ROOT; the merged one at $A_POST."
}

phase_reinstalling() {
    local name now
    set_phase reinstalling || exit 1
    echo "→ Putting back what the old layout needs..."
    carry_env || { echo "✗ Could not copy the merged checkout's .env into $A_ROOT."; exit 1; }
    db_env_check "going on" || exit 1
    "$A_ROOT/scripts/install-system-helper.sh" || { echo "✗ The old checkout's install-system-helper.sh failed."; exit 1; }
    "$A_ROOT/scripts/install-network-permissions.sh" || { echo "✗ The old checkout's install-network-permissions.sh failed."; exit 1; }
    ensure_unresolved_dropin || { echo "✗ Could not install the start guard ($UNRESOLVED_DROPIN)."; exit 1; }
    name="$(frontend_image_name)"
    [ -n "$name" ] || { echo "✗ Compose does not name the frontend image."; exit 1; }
    docker tag "$A_IMAGE" "$name" || { echo "✗ docker tag $A_IMAGE $name failed."; exit 1; }
    now="$(docker image inspect --format '{{.Id}}' "$name" 2>/dev/null || true)"
    [ "$now" = "$A_IMAGE" ] || { echo "✗ $name is ${now:-nothing}, not $A_IMAGE, after the tag."; exit 1; }
    echo "  ✓ $name is $A_IMAGE again; the helper and its drop-in are the old checkout's."
}

phase_starting() {
    local img
    db_env_check "starting the old version" || exit 1
    set_phase starting || exit 1
    state_remove "$UNRESOLVED_FLAG" || { echo "✗ Could not remove $UNRESOLVED_FLAG."; exit 1; }
    echo "→ Starting $A_OLD..."
    systemctl start dtk
    echo "  Waiting up to ${HEALTH_TIMEOUT}s for the backend to answer /health..."
    wait_for_health "$HEALTH_TIMEOUT" || { echo "✗ The backend of $A_OLD did not answer /health."; exit 1; }
    img="$(frontend_image_id || true)"
    [ "$img" = "$A_IMAGE" ] || { echo "✗ The frontend serving is ${img:-unreadable}, not $A_IMAGE."; exit 1; }
    state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $A_OLD"$'\n'"image: $A_IMAGE"$'\n' \
        || { echo "✗ Could not write $LAST_DEPLOYED_FRONTEND_FILE."; exit 1; }
    state_write 644 "$LAST_DEPLOYED_SHA_FILE" "$A_OLD"$'\n' \
        || { echo "✗ Could not write $LAST_DEPLOYED_SHA_FILE."; exit 1; }
    set_phase done || exit 1
}

run_from() {  # run_from <phase>: that phase and every one after it
    case "$1" in
        stopping)     phase_stopping; phase_restoring; phase_exchanging; phase_reinstalling; phase_starting ;;
        restoring)    phase_restoring; phase_exchanging; phase_reinstalling; phase_starting ;;
        exchanging)   phase_exchanging; phase_reinstalling; phase_starting ;;
        reinstalling) phase_reinstalling; phase_starting ;;
        starting)     phase_starting ;;
    esac
    finish_done
}
