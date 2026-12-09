# shellcheck shell=bash
# Part of scripts/rollback-update.sh: steps 1c and 1d (the backup directory,
# the volumes the restore would cut off from their files), the move back to
# the dtk names, step 2 (the stop), step 3 (the code) and the start of step
# 4 (the database container).
# rollback-update.sh loads it with `.` from beside itself (the checkout's
# scripts/, or the state directory for the kept copy), where these lines
# stand in the run, before anything is stopped or moved. Not run on its
# own.
#
# Version: 0.5.0

# ---------------------------------------------------------------------------
# 1c. The backup directory, before anything is stopped. The record this
#     script writes before its DROP lives there, and a unit that was never
#     updated by a script that creates it may not have one: restoring a dump
#     from elsewhere (a USB stick) is a supported case. Created and secured as
#     update.sh's secure_backup_dir does (root:root, 0700, never through a
#     symbolic link or over a non-directory); if that fails, nothing has been
#     stopped and nothing is written.
# ---------------------------------------------------------------------------
if [ -L "$BACKUP_DIR" ]; then
    echo "✗ $BACKUP_DIR is a symbolic link. The backups and the record of an"
    echo "  unresolved restore must be in a directory of their own. Move the link"
    echo "  aside and run this again."
    echo "  Aborting with nothing changed — the database is untouched."
    exit 1
fi
if [ -e "$BACKUP_DIR" ] && [ ! -d "$BACKUP_DIR" ]; then
    echo "✗ $BACKUP_DIR exists and is not a directory. Move it aside and run"
    echo "  this again."
    echo "  Aborting with nothing changed — the database is untouched."
    exit 1
fi
if ! { mkdir -p "$BACKUP_DIR" && chown root:root "$BACKUP_DIR" && chmod 0700 "$BACKUP_DIR"; }; then
    echo "✗ Could not create $BACKUP_DIR as root, mode 0700."
    echo "  Aborting with nothing changed — the database is untouched."
    exit 1
fi

# ---------------------------------------------------------------------------
# 1d. Volumes the restore would cut off from their files, asked while the
#     unit still runs and before anything is stopped or written.
#
#     The question is whether, after the restore, the catalogue would point
#     at files that are not there. A backup taken before the backend moved a
#     volume's files (into <projects root>/<stem>/ when its stem was set, or
#     into <stem>/captures/ by the layout pass at startup, which rewrites the
#     paths and keeps the stem) records paths that hold nothing now. A stem
#     that matches proves nothing, so the backup's own image rows are
#     checked:
#
#     • Every image the dump records (record_images.file_path, joined to its
#       volume through records.collection_id, or records.volume_id in a
#       dump taken from revision 600735f4205d on) is looked for on disk now,
#       resolved as the backend resolves it (Path(file_path).resolve(): an
#       absolute path as stored, a relative one against the backend's working
#       directory, <project>/backend). A master freed to offsite storage
#       (master_freed_at set; the column exists from migration c4e8f1a3b5d7
#       on, and its absence means none is freed) is absent by design and not
#       counted. A volume is at risk when any of its images is missing;
#       the count and one example path are reported.
#     • A volume with a stem directory in the current database that the dump
#       does not have at all would be gone from the catalogue, its files left
#       in the directory: reported as not in the backup.
#     • If the dump's image or record rows cannot be read, every volume with
#       a stem directory is listed, and the message says some may be safe.
#
#     The dump is plain pg_dump SQL (this script loads it with psql), read in
#     one streaming pass; its rows go to a private temporary directory, so
#     memory holds only the records map, whatever the number of images.
#
#     The projects root is checked where the backend may have it (backend
#     app/core/config.py, storage_override.py): the root named in
#     /var/lib/captua/storage-override.json if it can be read, and the default,
#     PROJECTS_ROOT or <CAPTUA_DATA_DIR>/projects, from .env. A stem directory
#     under either counts.
#
#     The list goes to STEMS_AT_RISK_FILE, beside the unresolved record,
#     root's and 0600. Refused unless --accept-lost-stems, which records the
#     acceptance there and in the restore record. A database that cannot be
#     asked is a refusal: a check that cannot answer is not a negative answer.
# ---------------------------------------------------------------------------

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
        default="$(backend_path "$(captua_env DATA_DIR /var/lib/captua)")/projects"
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
        # A dump from either side of the rename holds either names; the disk
        # holds the ones the unit has now.
        if [ "$RB" -eq 1 ]; then
            if [ "$(rename_back_row state)" = done ]; then full="$(rename_old_path "$full")"; else full="$(rename_new_path "$full")"; fi
        fi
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
    echo "  (sudo systemctl start captua, or start its container alone) and run this"
    echo "  again."
    stem_guard_db_down
    exit 1
}

# Once the reversal has begun the question was answered by the run that
# began it, and the database must not be started under names it no longer
# has.
if [ "$RB_BEGUN" -ne 1 ]; then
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
STEM_WORK="$(umask 077; mktemp -d "${TMPDIR:-/tmp}/captua-stem-guard.XXXXXX")" \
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
fi

# The move back to the dtk names, asked before anything changes: no reverse
# row found mixed; no stored path under the new checkout, which no row
# rewrites; and the package registries the environment's install reads
# answer (a conda channel host from the old version's lockfile, and PyPI).
rb_refuse() {
    local line
    for line in "$@"; do echo "$line"; done
    echo "  Nothing has been changed by this run."
    stem_guard_db_down 2>/dev/null || true
    exit 1
}
if [ "$RB" -eq 1 ]; then
    if RB_MIXED="$(rename_back_mixed)"; then
        rb_refuse "✗ The move back to the dtk names cannot go back at its ${RB_MIXED%%:*} row: ${RB_MIXED#*: }."
    fi
    # The database answers before the stop, which a later run is past.
    if [ "$RB_BEGUN" -ne 1 ]; then
        if ! RB_C="$(rename_checkout_paths_count row /home/pi/captua/)"; then
            rb_refuse "✗ Could not count the stored paths under /home/pi/captua/."
        fi
        if [ "$RB_C" != 0 ]; then
            rb_refuse "✗ $RB_C stored image path(s) begin with /home/pi/captua/, which this rollback does" \
                "  not rewrite. Find out where those files are before going on."
        fi
    fi
    if [ "$(rename_back_row environment)" != done ]; then
        # The first conda host: awk reads the whole lockfile, so no reader
        # closes the pipe early.
        RB_CONDA="$(run_as_repo_owner git -C "$PROJECT_ROOT" show "$RENAME_FROM:backend/pixi.lock" 2>/dev/null \
            | awk 'h == "" && match($0, /https:\/\/[A-Za-z0-9.-]+/) {
                       u = substr($0, RSTART, RLENGTH)
                       if (u !~ /\/\/(pypi\.org|files\.pythonhosted\.org|github\.com)$/) h = u
                   }
                   END { print h }')"
        # Each host is given three tries, 10 seconds each, 2 seconds apart.
        for RB_HOST in "${RB_CONDA:-https://conda.anaconda.org}" https://pypi.org; do
            RB_TRY=1
            until curl -sS -o /dev/null --max-time 10 "$RB_HOST/" >/dev/null 2>&1; do
                if [ "$RB_TRY" -ge 3 ]; then
                    rb_refuse "✗ ${RB_HOST#https://} did not answer (three tries). Going back to the dtk names" \
                        "  installs the backend's environment again from the packages there. Run this again on a network."
                fi
                RB_TRY=$((RB_TRY + 1))
                sleep 2
            done
        done
    fi
fi

echo "This will:"
echo "  • RESTORE the database from:"
echo "      $DUMP_FILE   (${DUMP_BYTES} bytes)"
echo "    ⚠  This DISCARDS anything saved since that backup was taken."
if [ -n "$TARGET_SHA" ]; then
    echo "  • Return the code to commit: $TARGET_SHA"
else
    echo "  • (No pre-update commit recorded — code will be left as-is.)"
fi
echo "  • Restart the appliance."
echo ""

if [ "$ASSUME_YES" -ne 1 ]; then
    if [ ! -t 0 ]; then
        echo "✗ No terminal to confirm on, and --yes was not given. Aborting."
        exit 1
    fi
    printf "Proceed with rollback? [y/N] "
    read -r reply
    case "$reply" in
        y|Y|yes|YES) echo "" ;;
        *) echo ""; echo "Aborted by operator. Nothing changed."; exit 1 ;;
    esac
fi

# Confirmed: step 2 below takes the containers down itself.
trap - EXIT

# The update page (scripts/update-page), served on port 80 by
# captua-system-helper while rollback-update.sh has the stack down. This script owns
# it; nothing else starts it. mark_update_page writes the marker the helper
# requires (root's, in /run) immediately before the deliberate stop of captua,
# so a crash of the backend before then, and systemd's restart of it, show
# nothing. show_update_page asks for the page once the stack is down.
# end_update_page stops it and removes the marker, immediately before every
# start of captua, so port 80 is free for nginx. show_update_page_if_unresolved
# runs on exit: with the unresolved flag left, the page stays up (or comes
# up) saying the update failed; otherwise a page this run wanted is stopped.
#
# nginx serves the same page while it is up and nothing answers behind it
# (NEH-411): mark_update_page also copies the installed page into
# NGINX_PAGE_DIR, which the Pi's nginx container mounts (docker-compose.pi.yml,
# nginx.conf), so the page covers the stop and the start as well. It stays
# until the backend answers /health after the last start (end_nginx_page), and
# the exit hook removes it on every other way out.
#
# Each call tolerates a helper without the verbs, or none, and never changes
# how the script ends. Since the update.sh that runs an update is the copy
# from before its pull, the page first appears on the update after the one
# that installs this code: from then on this script, the helper and start.sh
# all know the page, and so does any version a failed update restores.
# nginx's copy of the update page, and the installed page it is copied from.
NGINX_PAGE_DIR="/run/captua-nginx-page"
UPDATE_PAGE_SRC="/usr/local/share/captua-update-page"
mark_update_page() {
    ( umask 022; : > "$UPDATE_PAGE_MARKER" ) 2>/dev/null || true
    # nginx's copy (NEH-411): state.json first, index.html last and whole,
    # since nginx answers with the page only while index.html is there.
    ( umask 022
      mkdir -p "$NGINX_PAGE_DIR" \
          && printf '{"state":"updating"}\n' > "$NGINX_PAGE_DIR/state.json" \
          && cp "$UPDATE_PAGE_SRC/index.html" "$NGINX_PAGE_DIR/index.html.tmp" \
          && mv -f "$NGINX_PAGE_DIR/index.html.tmp" "$NGINX_PAGE_DIR/index.html" ) 2>/dev/null || true
}
show_update_page() {
    if [ -x "$SYSTEM_HELPER" ]; then
        "$SYSTEM_HELPER" update-page-start >/dev/null 2>&1 || true
    fi
    return 0
}
end_update_page() {
    if [ -x "$SYSTEM_HELPER" ]; then
        "$SYSTEM_HELPER" update-page-stop >/dev/null 2>&1 || true
    fi
    rm -f "$UPDATE_PAGE_MARKER" 2>/dev/null || true
}
# nginx's copy of the page goes, index.html first; the directory stays, since
# nginx has it mounted and would not see one made again.
end_nginx_page() {
    rm -f "$NGINX_PAGE_DIR/index.html" "$NGINX_PAGE_DIR/index.html.tmp" "$NGINX_PAGE_DIR/state.json" 2>/dev/null || true
}
show_update_page_if_unresolved() {
    end_nginx_page
    if [ -e "$UNRESOLVED_FLAG" ]; then
        rm -f "$UPDATE_PAGE_MARKER" 2>/dev/null || true
        show_update_page
    elif [ -e "$UPDATE_PAGE_MARKER" ]; then
        end_update_page
    fi
    return 0
}
trap 'show_update_page_if_unresolved' EXIT

# ---------------------------------------------------------------------------
# 2. Stop the appliance.
# ---------------------------------------------------------------------------
echo "→ Stopping the appliance..."
mark_update_page
systemctl stop "$UNIT" 2>/dev/null || true
$COMPOSE down --remove-orphans >/dev/null 2>&1 || true
# The database is about to be replaced: nothing may still be writing to it.
if ! wait_backend_stopped; then
    echo "✗ The backend did not stop (systemctl status $UNIT; pgrep -af uvicorn)."
    echo "  Nothing has been restored; the code and the database are as they were."
    exit 1
fi
# The stack is down: the update page answers on port 80 until the start.
show_update_page
echo ""

# rb_rows <row>...: reverse rows of the rename, each followed by the names
# it leaves (rb_paths). A row that stops ends the run with the command that
# goes on from it, the kept copy under the name its directory has now.
rb_rows() {
    local row
    for row in "$@"; do
        [ "$row" != volatile ] || end_update_page
        if ! rename_back "$row"; then
            rb_paths
            echo ""
            echo "✗ The rollback stopped part-way, at the move back to the dtk names. The unit"
            echo "  is stopped, and nothing starts it on a reboot. Run this again to go on:"
            echo "      sudo $RESUME_CMD"
            exit 1
        fi
        rb_paths
        [ "$row" != checkout ] || cd "$PROJECT_ROOT"
    done
}
if [ "$RB" -eq 1 ]; then
    echo "→ Moving this unit back to the dtk names (record: $RENAME_RECORD)..."
    rb_rows finish origin boot kiosk paths database settings volatile docker state checkout
fi

# ---------------------------------------------------------------------------
# 3. Return the code to the pre-update commit (pins respected — no --remote).
#
#    Before the database, so a failure here leaves the database as it was and
#    the backup unopened. What this step does NOT do is put the code back
#    where it was. Predicting the move and undoing it both fail on inputs
#    where git's idea of "back" and the script's disagree: a staged gitlink,
#    an off-pin submodule, a lock taken after the files have moved, a commit
#    that is local but no longer ref-reachable. 1b accepts only a clean tree
#    on its pins, and from there the move either completes or stops with the
#    target still local, the dump still on disk, a marker saying which move
#    was interrupted and a copy of this script outside the tree to finish it
#    with.
# ---------------------------------------------------------------------------
CODE_ROLLED_BACK=0
ROLLBACK_BACKUP_CREATED=""

# Where the unit was when this run started: the branch, so it is the branch
# that moves rather than a detached HEAD; the commit, so it is kept under a
# name before the branch leaves it. Read from the repository, once, before
# anything changes.
PREV_BRANCH="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
PREV_SUPER="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"

# Did the tree move at all? Asked of the repository -- HEAD, index, working
# tree and submodule heads together -- and never of a command's exit status: a
# checkout that fails on the branch lock has already written the index and
# the files (verified), and a post-checkout hook that fails runs after the refs
# moved. Meaningful only when the run started from a clean tree, which 1b
# required unless it is resuming; on a resume the answer is always "it did".
code_never_moved() {
    [ "$RESUMING" -ne 1 ] || return 1
    [ -n "$PREV_SUPER" ] || return 1
    [ "$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null)" = "$PREV_SUPER" ] || return 1
    tree_clean || return 1
    return 0
}

# The move failed. Nothing has been restored and nothing is put back: say
# where things stand and how to finish. The appliance is started only when the
# repository says nothing moved; otherwise what it would run is not known, and
# a stopped unit is the one state an operator can be told about accurately.
stop_before_restore() {
    echo ""
    echo "✗ The code could not be moved to $TARGET_SHA: $1"
    echo ""
    echo "  Nothing has been restored. The database was never opened and the"
    echo "  backup is intact at:"
    echo "      $DUMP_FILE"
    if [ -n "$ROLLBACK_BACKUP_CREATED" ]; then
        echo "  The version this unit was running is kept as branch"
        echo "  '$ROLLBACK_BACKUP_CREATED' ($PREV_SUPER)."
    fi
    echo ""
    if [ "$RB" -ne 1 ] && code_never_moved; then
        echo "  The code never moved: the unit is still on $PREV_SUPER."
        rm -f "$ROLLBACK_MARKER"
        if [ -e "$UNRESOLVED_FLAG" ]; then
            echo "  The appliance is NOT started: $UNRESOLVED_FLAG exists (an update"
            echo "  was left unresolved, $UNRESOLVED_FILE), and systemd does not start"
            echo "  captua while it does."
            echo ""
            echo "  Clear what is named above and run this script again."
            exit 1
        fi
        echo "→ Starting the appliance..."
        end_update_page
        systemctl start "$UNIT" || true
        sleep 5
        if systemctl is-active --quiet "$UNIT"; then
            echo "  ✓ Running the version it was running before this script started."
        else
            echo "  ⚠ The appliance did not come back up, although nothing was"
            echo "    rolled back. Check:  journalctl -u $UNIT -n 50"
        fi
        echo ""
        echo "  Clear what is named above and run this script again."
        exit 1
    fi
    echo "  The code is part-way between versions, so the appliance has NOT been"
    echo "  started. To see where it is:"
    echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT status"
    echo "  Clear what is named above, then finish the rollback. This command"
    echo "  knows a move to $TARGET_SHA was interrupted and continues it:"
    echo "      sudo $RESUME_CMD"
    echo "  ($ROLLBACK_SCRIPT_COPY is a copy of this script kept outside the"
    echo "   checkout; the checkout's own copy may now be the target's.)"
    exit 1
}

if [ -n "$TARGET_SHA" ]; then
    echo "→ Returning code to commit $TARGET_SHA ..."
    # Which branch the unit is on, and the commit it is at, were read above,
    # before anything changed. A plain
    # `git checkout <sha>` detaches HEAD, and update.sh then has no branch to
    # pull into and refuses to run, which blocks the upgrade path until
    # someone checks out dev by hand (NEH-273). `checkout -B` moves the
    # branch to the target and stays on it, which keeps the next `git pull --ff-only` working: the
    # target is an ancestor of the remote tip in the case that matters, a
    # rollback to the previously deployed commit.
    #
    # Run git as the repo owner (dubious-ownership under sudo) WITH the
    # owner's HOME, so the appliance's global insteadOf rewrite (NEH-217)
    # applies to the SSH submodule URLs .gitmodules registers.
    if [ -n "$PREV_BRANCH" ]; then
        # Moving the branch discards its old tip, and if that tip is an
        # unpushed field hotfix the branch was the only reference naming
        # it — verified: after `checkout -B`, no ref points at it and only
        # the reflog holds it, until that expires. Leave a real ref behind
        # first, so the commit is recoverable by name.
        if [ "$RESUMING" -ne 1 ] && [ -n "$PREV_SUPER" ] && [ "$PREV_SUPER" != "$TARGET_SHA" ]; then
            ROLLBACK_BACKUP_REF="pre-rollback/$(date +%Y%m%d-%H%M%S)"
            # Recorded as created only once it exists: the failure handler
            # tells the operator the old version is kept there, and that has
            # to be true when it says it.
            if sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" branch "$ROLLBACK_BACKUP_REF" "$PREV_SUPER" 2>/dev/null; then
                echo "  Previous tip kept as branch '$ROLLBACK_BACKUP_REF' ($PREV_SUPER)."
                ROLLBACK_BACKUP_CREATED="$ROLLBACK_BACKUP_REF"
            else
                echo "  ⚠ Could not record the previous tip as a branch. It was"
                echo "    $PREV_SUPER — note it down before the reflog expires"
                echo "    if this unit had commits that were never pushed."
            fi
        fi
    fi
    # From here the tree changes. Record that first, so a run interrupted
    # anywhere below is recognised by the next one (1b reads this), and stop
    # if the record cannot be written: without it an interrupted move would be
    # refused as a dirty tree, with no way through but by hand. Nothing has
    # moved yet, so the stop restarts the appliance.
    # Written to a temporary name and renamed, so an interruption leaves
    # either the old marker or the new one and never a truncated file that
    # every later run would refuse. Not rewritten on a resume: the marker
    # that got us here is the record, and rewriting it is the one way to
    # lose it.
    if [ "$RESUMING" -ne 1 ]; then
        if ! printf 'target: %s\nproject-root: %s\ndump: %s\nstarted: %s\n' \
                "$TARGET_SHA" "$PROJECT_ROOT" "$DUMP_FILE" "$(date +%Y%m%d-%H%M%S)" \
                > "$ROLLBACK_MARKER.tmp" 2>/dev/null \
                || ! mv -f "$ROLLBACK_MARKER.tmp" "$ROLLBACK_MARKER" 2>/dev/null; then
            rm -f "$ROLLBACK_MARKER.tmp" 2>/dev/null || true
            stop_before_restore "could not write $ROLLBACK_MARKER"
        fi
    fi
    if [ -n "$PREV_BRANCH" ]; then
        sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" checkout --no-overwrite-ignore -B "$PREV_BRANCH" "$TARGET_SHA" \
            || stop_before_restore "the checkout to $TARGET_SHA failed"
    else
        # Already detached before we started — there is no branch to
        # preserve, so say so rather than inventing one.
        echo "  ⚠ This repository was already on a detached HEAD, so the"
        echo "    rollback leaves it detached. Before the next update, run:"
        echo "        sudo -u $CAPTUA_USER git -C $PROJECT_ROOT checkout dev"
        sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" checkout --no-overwrite-ignore "$TARGET_SHA" \
            || stop_before_restore "the checkout to $TARGET_SHA failed"
    fi
    sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" submodule update --init --recursive \
        || stop_before_restore "the submodules could not be synced"

    # Verified, not inferred from the exit statuses above. Three reads, each
    # with one side already known, so a read that fails fails the check rather
    # than producing an empty string that equals another empty string. HEAD
    # at the target; index
    # matching HEAD and working tree matching index, which with HEAD at the
    # target means the index's gitlinks are the target's; and every submodule
    # checked out at its index pin, which `submodule status` marks with a
    # leading space (and with +, - or U when it is ahead, uninitialised or
    # conflicted).
    NOW_HEAD="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"
    if [ "$NOW_HEAD" != "$TARGET_SHA" ]; then
        stop_before_restore "HEAD is at '${NOW_HEAD:-unreadable}' and not at $TARGET_SHA"
    fi
    TREE_STATUS=0
    tree_clean || TREE_STATUS=$?
    if [ "$TREE_STATUS" -ne 0 ]; then
        stop_before_restore "the files do not match $TARGET_SHA after the checkout (git diff exited $TREE_STATUS)"
    fi
    if ! SUB_STATUS="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" submodule status --recursive 2>/dev/null)"; then
        stop_before_restore "the submodule state could not be read after the move"
    fi
    OFFPIN_STATUS=1
    if [ -n "$SUB_STATUS" ]; then
        OFFPIN_STATUS=0
        printf '%s\n' "$SUB_STATUS" | grep -qv '^ ' || OFFPIN_STATUS=$?
    fi
    if [ "$OFFPIN_STATUS" -ne 0 ] && [ "$OFFPIN_STATUS" -ne 1 ]; then
        stop_before_restore "the submodule state could not be checked after the move (grep exited $OFFPIN_STATUS)"
    fi
    if [ "$OFFPIN_STATUS" -eq 0 ]; then
        echo "  Submodules not at the commits $TARGET_SHA pins:"
        printf '%s\n' "$SUB_STATUS" | grep -v '^ ' | sed 's/^/      /'
        stop_before_restore "a submodule is not at the commit $TARGET_SHA pins"
    fi
    rm -f "$ROLLBACK_MARKER"

    CODE_ROLLED_BACK=1
    echo "  ✓ Code restored to the pre-update version."
    if [ "$TARGET_UPDATE_PULLS" = yes ]; then
        if [ -n "$PREV_BRANCH" ]; then
            echo "    Branch '$PREV_BRANCH' now points at it, so the next update can run."
            echo "    If that update reports no change, this version's update.sh did not"
            echo "    fetch after all; run these two and deploy again:"
            echo "        sudo -u $CAPTUA_USER git -C $PROJECT_ROOT pull --ff-only"
            echo "        sudo -u $CAPTUA_USER git -C $PROJECT_ROOT submodule update --init --recursive"
        fi
    else
        if [ "$TARGET_UPDATE_PULLS" = no ]; then
            echo "  ⚠ scripts/ was rolled back with everything else, and this version's"
            echo "    update.sh does not fetch. Running it would redeploy the commit"
            echo "    already checked out and report 'Update complete'."
        else
            echo "  ⚠ scripts/ was rolled back with everything else, and this version's"
            echo "    update.sh could not be read, so whether it fetches is unknown."
            echo "    It may redeploy the commit already checked out and report success."
        fi
        echo "    To return to the current version, run these two first:"
        echo "        sudo -u $CAPTUA_USER git -C $PROJECT_ROOT pull --ff-only"
        echo "        sudo -u $CAPTUA_USER git -C $PROJECT_ROOT submodule update --init --recursive"
        echo "    and then deploy with scripts/update.sh."
    fi
    # The code is now the rolled-back version, so the deploy record has
    # to say so. Left naming the commit we rolled AWAY from, it would make
    # the next update log a false "previously-deployed" and make its
    # offline-safety check compare a commit against itself (NEH-272).
    # Only inside this branch: with no commit recorded the code is not
    # rolled back at all, the new code is still deployed, and the existing
    # record is already correct.
    # Left naming the newer version over the restored database, it would
    # also make the next update restore that version's code over it on a
    # failure, so a write that fails stops here, before the database is
    # touched.
    if state_write 644 "$LAST_DEPLOYED_SHA_FILE" "$TARGET_SHA"$'\n'; then
        echo "    Deploy record updated: $TARGET_SHA"
    else
        echo "✗ Could not write $LAST_DEPLOYED_SHA_FILE, the record of the version"
        echo "  deployed. The code is on $TARGET_SHA; the database was NOT restored and"
        echo "  the appliance is stopped. Check free space on $BACKUP_DIR"
        echo "  (df -h $BACKUP_DIR), then run this again:"
        echo "      sudo $RESUME_CMD"
        exit 1
    fi
    # last-deployed-frontend is rewritten in step 4b, once the image is
    # put back.
    echo ""
fi
# With the version before the move checked out: its environment, units and
# installed files under the dtk names.
if [ "$RB" -eq 1 ]; then
    rb_rows environment systemd files
fi
# ---------------------------------------------------------------------------
# 4. Restore the database.
#    The irreversible step, and deliberately the last one that can fail. The
#    code is already where it belongs, so a failure here leaves a retryable
#    state rather than a mismatch nobody can undo: the dump is untouched and
#    re-running this script redoes the (idempotent) code move and tries the
#    restore again.
#
#    Start only the db container, wait for it, drop & recreate the database so
#    the restore lands in a clean state, then load the dump.
# ---------------------------------------------------------------------------
echo "→ Starting the database container..."
$COMPOSE up -d db

echo "  Waiting for PostgreSQL to be ready..."
for i in $(seq 1 30); do
    if $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d "$DATABASE_NAME" >/dev/null 2>&1; then
        echo "  Database ready."
        break
    fi
    if [ "$i" -eq 30 ]; then
        echo "✗ Database did not become ready after 60s. Aborting."
        echo "  The dump at $DUMP_FILE is intact."
        if [ "$CODE_ROLLED_BACK" -eq 1 ]; then
            echo "  The code is already on $TARGET_SHA, so running this again retries"
            echo "  just the restore:"
        else
            echo "  The code was not changed, so running this again retries the restore:"
        fi
        echo "      sudo $RESUME_CMD"
        $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
        exit 1
    fi
    sleep 2
done

if ! backend_fully_stopped; then
    echo "✗ A backend is running again; the database was NOT dropped."
    echo "  The dump at $DUMP_FILE is intact. Stop $UNIT and run this again:"
    echo "      sudo $RESUME_CMD"
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
    exit 1
fi
