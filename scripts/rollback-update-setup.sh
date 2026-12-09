# shellcheck shell=bash
# Part of scripts/rollback-update.sh: the paths under the names the unit
# has (rb_paths), the arguments, the locks, the settings and helpers, the
# checks of a crossing and of a rollback across the merge, and the removal
# of partial dumps.
# rollback-update.sh loads it with `.` from beside itself (the checkout's
# scripts/, or the state directory for the kept copy), where these lines
# stand in the run, before anything is stopped or moved. Not run on its
# own.
#
# Version: 0.5.0


# rb_paths: every path and name this script uses, under the names the unit
# has now. A unit part-way back to the dtk names (the rename record's back
# lines) has each part under the name its reverse row left: the state
# directories after the state row, the units after the systemd row, the
# system helper and the update page's marker after the files row, the
# checkout after the checkout row. With no record, or none begun, they
# are all the captua names.
rb_paths() {
    local lib=/var/lib/captua etc=/etc/captua was_lib="${STATE_DIR:-}"
    UNIT=captua
    SYSTEM_HELPER="/usr/local/bin/captua-system-helper"
    UPDATE_PAGE_MARKER="/run/captua-update-page.wanted"
    # rb_moved <row> <new path>: the row is done, or begun with <new path> gone.
    rb_moved() {
        [ "$(rename_back_row "$1")" = done ] && return 0
        [ "$(rename_back_row "$1")" = started ] && rename_absent "$2"
    }
    if rb_moved state /var/lib/captua; then
        lib="$(captua_name_old /var/lib/captua)"; etc="$(captua_name_old /etc/captua)"
    fi
    if rb_moved systemd /etc/systemd/system/captua.service; then
        UNIT="$(captua_name_old captua.service)"; UNIT="${UNIT%.service}"
    fi
    # The marker is the one the installed helper reads: both change name at
    # the files row.
    if rb_moved files /usr/local/bin/captua-system-helper; then
        SYSTEM_HELPER="$(captua_name_old /usr/local/bin/captua-system-helper)"
        UPDATE_PAGE_MARKER="$(captua_name_old /run/captua-update-page.wanted)"
    fi
    if rb_moved checkout /home/pi/captua; then
        PROJECT_ROOT="$(captua_name_old /home/pi/captua)"
    fi
    COMPOSE="docker compose -f $PROJECT_ROOT/docker-compose.yml -f $PROJECT_ROOT/docker-compose.pi.yml"
    # Everything this script keeps outside the checkout lives here -- outside,
    # because step 3 replaces the checkout, scripts/ included, and anything a
    # second run needs has to survive that.
    STATE_DIR="$lib"
    BACKUP_DIR="$STATE_DIR/backups"
    SHA_FILE="$BACKUP_DIR/pre-update-SHA"
    REF_FILE="$BACKUP_DIR/pre-update-ref"
    # What the unit believes is deployed. update.sh writes it on success; this
    # script has to correct it when it takes the code back, or the unit
    # reports a version it is no longer running (NEH-272).
    LAST_DEPLOYED_SHA_FILE="$BACKUP_DIR/last-deployed-SHA"
    # The frontend image that served it ("sha:" and "image:" lines, as
    # update.sh writes it and its previous_frontend_image reads it). Step 4b
    # rewrites it for the version restored.
    LAST_DEPLOYED_FRONTEND_FILE="$BACKUP_DIR/last-deployed-frontend"
    # update.sh's record of an unresolved deployment, and the flag a systemd
    # drop-in turns into a start condition for the unit (update.sh,
    # UNRESOLVED_FILE). A rollback that restores both code and the database
    # the record names removes them; nothing else here does.
    UNRESOLVED_FILE="$BACKUP_DIR/unresolved-deployment"
    UNRESOLVED_FLAG_DIR="$etc"
    UNRESOLVED_FLAG="$UNRESOLVED_FLAG_DIR/unresolved-deployment"
    UNRESOLVED_DROPIN="/etc/systemd/system/$UNIT.service.d/unresolved.conf"
    # Written just before the code moves and removed once the move is
    # verified. On a later run its presence means a move to the commit it
    # names was interrupted, so a tree that is part-way there is the
    # expected state and not a refusal (see 1b).
    ROLLBACK_MARKER="$STATE_DIR/rollback-in-progress"
    # A copy of this script, taken before the move, with the scripts it
    # sources beside it. Afterwards the one in scripts/ is the target's --
    # older, or on some targets absent -- so every "run this again" below
    # names the copy.
    ROLLBACK_SCRIPT_COPY="$STATE_DIR/rollback-update.sh"
    STEMS_AT_RISK_FILE="$BACKUP_DIR/rollback-stems-at-risk"
    # The largest token_version read before the DROP (step 4), kept until
    # the sessions are ended.
    TOKEN_VERSION_FILE="$BACKUP_DIR/rollback-token-version"
    STORAGE_OVERRIDE_FILE="$STATE_DIR/storage-override.json"
    # A dump under the state directory follows it.
    if [ -n "$was_lib" ] && [ "$was_lib" != "$lib" ] && [ -n "${DUMP_FILE:-}" ]; then
        case "$DUMP_FILE" in "$was_lib"/*) DUMP_FILE="$lib${DUMP_FILE#"$was_lib"}" ;; esac
    fi
    if [ -n "${RESUME_CMD:-}" ] && [ -f "$ROLLBACK_SCRIPT_COPY" ]; then
        RESUME_CMD="$(printf '%q' "$ROLLBACK_SCRIPT_COPY") --project-root=$(printf '%q' "$PROJECT_ROOT")"
        [ "$ASSUME_YES" -ne 1 ] || RESUME_CMD="$RESUME_CMD --yes"
        [ "$ACCEPT_LOST_STEMS" -ne 1 ] || RESUME_CMD="$RESUME_CMD --accept-lost-stems"
        RESUME_CMD="$RESUME_CMD $(printf '%q' "$DUMP_FILE")"
    fi
}
rb_paths

# Set when this run found a record before it began. A record this run writes
# itself (before its DROP) is cleared when its own load is verified.
HAD_RECORD=0
[ -e "$UNRESOLVED_FILE" ] && HAD_RECORD=1

USAGE="Usage: sudo ./scripts/rollback-update.sh [--yes] [--accept-lost-stems] [--project-root=PATH] [<dump-file.sql.gz>]"
ASSUME_YES=0
ACCEPT_LOST_STEMS=0
DUMP_ARG=""
PROJECT_ROOT_ARG=""
for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        --accept-lost-stems) ACCEPT_LOST_STEMS=1 ;;
        --project-root=*) PROJECT_ROOT_ARG="${arg#*=}" ;;
        -h|--help)
            echo "$USAGE"
            exit 0 ;;
        -*)
            echo "✗ Unknown option: $arg"
            echo "$USAGE"
            exit 2 ;;
        *)
            if [ -n "$DUMP_ARG" ]; then
                echo "✗ Too many arguments: got both '$DUMP_ARG' and '$arg'."
                echo "  Name at most one dump file."
                echo "$USAGE"
                exit 2
            fi
            DUMP_ARG="$arg" ;;
    esac
done

# The checkout this script acts on: the parent of scripts/ when run from the
# checkout, as it normally is. The copy under $STATE_DIR is not in a checkout
# and is told where it is instead.
if [ -n "$PROJECT_ROOT_ARG" ]; then
    if ! PROJECT_ROOT="$(cd "$PROJECT_ROOT_ARG" 2>/dev/null && pwd)"; then
        echo "✗ --project-root: no such directory: $PROJECT_ROOT_ARG"
        exit 2
    fi
else
    PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
fi

# One update or rollback at a time. update.sh and rollback-update.sh (and
# its kept copy under the state directory) take the same locks, held until
# they exit, so two runs cannot interleave a stop, a backup, a migration and
# a restore. Two locks, in update.sh's order: the old one (its name in
# scripts/captua-names.sh), which 0.3.2's scripts take, on descriptor 9, then
# CAPTUA_LOCK_FILE on descriptor 8, unless the two names are one file. Each
# file is opened without truncating it, so a refused run can read the
# holder's pid; the holder writes its own once it has the lock.
CAPTUA_OLD_LOCK_FILE="$(captua_name_old /run/captua-update.lock)"
CAPTUA_LOCK_FILE="/run/captua-update.lock"
lock_one() {   # lock_one <descriptor> <file>
    local holder
    if ! eval "exec $1<>\"\$2\""; then
        echo "✗ Could not open $2."
        exit 1
    fi
    if ! flock -n "$1"; then
        holder="$(head -n 1 "$2" 2>/dev/null | tr -dc '0-9')"
        echo "✗ Another update or rollback is running (pid ${holder:-unknown}). This one"
        echo "  will not run alongside it; wait for it to finish, then run this again."
        exit 1
    fi
    printf '%s\n' "$$" > "$2" 2>/dev/null || true
}
take_update_lock() {
    if ! command -v flock >/dev/null 2>&1; then
        echo "⚠ flock is not installed: another update or rollback is not ruled out."
        return 0
    fi
    lock_one 9 "$CAPTUA_OLD_LOCK_FILE"
    if ! python3 -c 'import os, sys
try:
    a, b = os.fstat(9), os.stat(sys.argv[1])
    sys.exit(0 if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) else 1)
except OSError:
    sys.exit(1)' "$CAPTUA_LOCK_FILE" 2>/dev/null; then
        lock_one 8 "$CAPTUA_LOCK_FILE"
    fi
}
take_update_lock

# The rename record. A unit moved to the captua names by its update to
# 0.3.3, whose pre-update commit is the version from before the move (the
# record's from line), goes back to that version under the dtk names: this
# run reverses the record's rows as well (RB=1). So does any run once a
# reverse row has begun. Any other rollback on a unit with a record is an
# ordinary one, under the captua names.
RB=0
RB_BEGUN=0
if rename_present "$RENAME_RECORD"; then
    rename_read || exit 1
    rename_back_begun && RB_BEGUN=1
    rb_paths
    if [ "$RB_BEGUN" -eq 1 ] || [ "$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null)" = "$RENAME_FROM" ]; then
        RB=1
        if [ "$RENAME_INSTALL" != done ]; then
            echo "✗ $RENAME_RECORD says the install after the move to the captua names"
            echo "  did not finish (install: ${RENAME_INSTALL:-none}). This script moves a unit back"
            echo "  only from a completed update to 0.3.3; such a unit is repaired by hand."
            echo "  Nothing has been changed."
            exit 1
        fi
    fi
fi

# Load DB credentials the same way update.sh / docker compose do.
if [ -f "$PROJECT_ROOT/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$PROJECT_ROOT/.env"
    set +a
fi
DATABASE_USER="${DATABASE_USER:-user}"
DATABASE_NAME="${DATABASE_NAME:-digitization_toolkit}"

# Resolve real user. The fallback is the CHECKOUT'S OWNER, not whoami: with no
# SUDO_USER -- a systemd unit, NEH-186's admin-triggered path, anything that is
# not an interactive sudo -- whoami is root, and root-run git on a user-owned
# checkout fails dubious-ownership. Every git call in this script runs as this
# user, so getting it wrong fails all of them: the preflight in 1b then refuses
# a rollback the unit was able to perform, which is at least a refusal rather
# than a half-done rollback. update.sh asks the filesystem the same way.
if [ -n "$SUDO_USER" ]; then
    CAPTUA_USER="$SUDO_USER"
else
    CAPTUA_USER="$(stat -c %U "$PROJECT_ROOT" 2>/dev/null || whoami)"
fi
CAPTUA_USER_HOME=$(eval echo "~$CAPTUA_USER")
# What the reverse rows of the rename run as, and edit (captua-rename.sh).
PIXI_BIN="$CAPTUA_USER_HOME/.pixi/bin/pixi"
run_as_user() {
    sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" PATH="$CAPTUA_USER_HOME/.pixi/bin:$PATH" "$@"
}
RENAME_PROFILE="$CAPTUA_USER_HOME/.bash_profile"

COMPOSE="docker compose -f $PROJECT_ROOT/docker-compose.yml -f $PROJECT_ROOT/docker-compose.pi.yml"

# Is the checkout clean? 0 when the index matches HEAD and the working tree
# matches the index -- tracked files in the superproject, and in a submodule
# its checked-out commit against the gitlink -- 1 when either differs, and
# anything else when a read failed, which every caller treats as "not clean"
# rather than as clean. Two diffs, not one: `git diff HEAD` reads the working
# tree against HEAD and never consults the index, so a gitlink staged with
# nothing checked out behind it is invisible to it and visible to `--cached`.
# --ignore-submodules=untracked leaves an untracked file inside a submodule
# alone, as update.sh does, and still reports a modified tracked one.
tree_clean() {
    local rc=0
    sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" \
        git -C "$PROJECT_ROOT" diff --cached --quiet HEAD --ignore-submodules=untracked 2>/dev/null || rc=$?
    [ "$rc" -eq 0 ] || return "$rc"
    sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" \
        git -C "$PROJECT_ROOT" diff --quiet --ignore-submodules=untracked 2>/dev/null || rc=$?
    return "$rc"
}

# Is the backend fully stopped? The unit inactive or failed with no main PID,
# and no uvicorn left (stop.sh, the unit's ExecStop, finds the backend by
# "uvicorn app.main:app"). Same check as update.sh.
backend_fully_stopped() {
    local state pid
    state="$(systemctl show "$UNIT" -p ActiveState --value 2>/dev/null)"
    case "$state" in inactive|failed) ;; *) return 1 ;; esac
    pid="$(systemctl show "$UNIT" -p MainPID --value 2>/dev/null)"
    [ -z "$pid" ] || [ "$pid" = 0 ] || return 1
    ! pgrep -f '[u]vicorn app[.]main:app' >/dev/null 2>&1
}
# The drop-in update.sh installs (UNRESOLVED_DROPIN there): written when
# missing or different, always followed by a daemon-reload.
ensure_unresolved_dropin() {
    local want
    want="$(printf '%s\n' \
        "# Written by scripts/update.sh. While $UNRESOLVED_FLAG exists an update" \
        "# was left unresolved (see $UNRESOLVED_FILE) and $UNIT must not start." \
        "[Unit]" \
        "ConditionPathExists=!$UNRESOLVED_FLAG")"
    if [ "$(cat "$UNRESOLVED_DROPIN" 2>/dev/null)" != "$want" ]; then
        mkdir -p "$(dirname "$UNRESOLVED_DROPIN")" \
            && printf '%s\n' "$want" > "$UNRESOLVED_DROPIN.tmp" \
            && mv -f "$UNRESOLVED_DROPIN.tmp" "$UNRESOLVED_DROPIN" || return 1
    fi
    systemctl daemon-reload
}
wait_backend_stopped() {
    local i
    for i in $(seq 1 30); do
        backend_fully_stopped && return 0
        sleep 2
    done
    return 1
}

cd "$PROJECT_ROOT"

echo "=========================================="
echo " Digitization Toolkit — ROLL BACK an update"
echo "=========================================="
echo ""

# A rollback across the merge (rollback-across-merge.sh) that stopped
# part-way keeps its record in /etc/captua until it is resolved; while it
# exists this script refuses before anything is stopped, restored or moved,
# whatever dump it is given.
# A record at done is finished business, removed here in the states
# across_done_settle names (below), and this run goes on. The identity
# functions are the bridge's, which wrote the identities; git runs as the
# user this script runs git as everywhere else.
run_as_repo_owner() {
    sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" "$@"
}
# ---- verbatim from 0f4b969:scripts/update.sh:841-933 ----
# crossing_physical <dir>: <dir>'s path with every symlink resolved.
crossing_physical() {
    ( cd "$1" 2>/dev/null && pwd -P ) || true
}

# crossing_id <path>: "<filesystem UUID>:<st_ino>:<generation>" when <path>
# is a real
# directory (lstat: a symlink is not one) on a filesystem with a UUID; empty
# otherwise, with a non-zero status (and nothing printed) for one mounted on its own (findmnt's mount point is
# not its parent's), or one whose inode generation cannot be read. The
# generation (FS_IOC_GETVERSION, which ext4 keeps per inode and changes when
# an inode number is used again) tells a directory from another that was
# later given the same inode number. (Test only: CROSS_GEN_READER=fake, set
# by the suite, reads generations from FAKE_GENERATIONS, and fails for the
# path FAKE_GEN_FAIL names.) Not st_dev: a device's number can change across a
# reboot (a USB disk found as sdb instead of sda); its filesystem's UUID and
# an inode's number do not.
CROSS_GEN_READER="ioctl"
crossing_id() {
    local ino uuid
    ino="$(CROSS_GEN_READER="$CROSS_GEN_READER" python3 -c 'import ctypes, fcntl, os, stat, struct, sys
path = sys.argv[1]
try:
    st = os.lstat(path)
except OSError:
    sys.exit(0)
if not stat.S_ISDIR(st.st_mode):
    sys.exit(0)
if os.environ.get("CROSS_GEN_READER") == "fake":
    # Test only: the suite gives generations by path.
    gen = 1
    if os.environ.get("FAKE_GEN_FAIL") and os.path.realpath(os.environ["FAKE_GEN_FAIL"]) == os.path.realpath(path):
        sys.exit(0)
    for pair in os.environ.get("FAKE_GENERATIONS", "").split(";"):
        p, _, g = pair.rpartition("=")
        if p and p == os.path.realpath(path):
            gen = int(g)
else:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        sys.exit(0)
    try:
        size = ctypes.sizeof(ctypes.c_long)
        FS_IOC_GETVERSION = (2 << 30) | (size << 16) | (ord("v") << 8) | 1
        buf = fcntl.ioctl(fd, FS_IOC_GETVERSION, bytes(size))
        st2 = os.fstat(fd)
    except OSError:
        sys.exit(0)
    finally:
        os.close(fd)
    if st2.st_ino != st.st_ino:
        sys.exit(0)
    gen = struct.unpack("I", buf[:4])[0]
print("%d:%d" % (st.st_ino, gen))' "$1")"
    [ -n "$ino" ] || return 1
    uuid="$(findmnt -n -o UUID -T "$1" 2>/dev/null || true)"
    [ -n "$uuid" ] || return 1
    # And on the filesystem mounted where its parent is, now: a copy of the
    # filesystem (the same UUID and inodes) mounted at the path is not it.
    [ "$(findmnt -n -o TARGET -T "$1" 2>/dev/null)" = "$(findmnt -n -o TARGET -T "$(dirname "$1")" 2>/dev/null)" ] || return 1
    crossing_id_wellformed "$uuid:$ino" || return 1
    echo "$uuid:$ino"
}

# crossing_id_wellformed <id>: <id> has the three parts of an identity, a
# UUID, an inode number and a generation; empty is not one.
crossing_id_wellformed() {
    printf '%s\n' "$1" | grep -Eqx '[^:[:space:]]+:[0-9]+:[0-9]+'
}

# crossing_id_is <path> <id>: <path> has exactly identity <id>. Both sides
# must be read and well formed: an identity that cannot be read, or an empty
# recorded one, never matches, not even another empty one.
crossing_id_is() {
    local id
    crossing_id_wellformed "$2" || return 1
    id="$(crossing_id "$1")" || return 1
    [ "$id" = "$2" ]
}

# crossing_absent <path>: nothing at all is at <path>, not even a symlink.
crossing_absent() {
    [ ! -e "$1" ] && [ ! -L "$1" ]
}

# crossing_head <dir>: the HEAD of the repository whose .git is <dir>/.git
# (never one found further up); empty when there is none.
crossing_head() {
    [ -d "$1/.git" ] && [ ! -L "$1/.git" ] || return 0
    run_as_repo_owner git --git-dir="$1/.git" rev-parse --verify --quiet HEAD 2>/dev/null || true
}

# ---- end of the verbatim copy ----
# ---- from scripts/update.sh:520-531 (this release), with the unit's name in UNIT ----
# Is the unit serving? The service active AND the backend answering /health.
# is-active alone is not enough: a backend that refuses to start (a schema
# not at head, assert_schema_at_head in backend app/main.py) exits and is
# started again under Restart=on-failure, and the unit reads as active for
# part of every attempt. ExecStartPost (check-stack-health.sh) keeps the unit
# "activating" until the containers are up, so is-active covers the db and
# frontend; /health covers the backend, which answers only once its startup
# checks have passed.
backend_healthy() {
    systemctl is-active --quiet "$UNIT" 2>/dev/null || return 1
    curl -fsS --max-time 5 http://127.0.0.1:8000/health 2>/dev/null | grep -q '"status": *"ok"'
}
# ---- end of the verbatim copy ----
# ---------------------------------------------------------------------------
# A rollback across the merge left at done. rollback-across-merge.sh writes
# its record at done once the old version answers /health and is recorded as
# deployed, then removes, each durably and in this order, the crossing
# record it undid, the crossed-merge sentinel (pre-update-SHA) and the
# record itself. A record at done is finished business: across_done_settle
# finishes what done left, in done's order, in either of two states, and
# returns 0 then (ACROSS_DONE_STATE a or b), or when there is no record or it
# is not at done; it returns 1, the record kept and the reason in
# ACROSS_DONE_ERR, otherwise:
#   (a) The old checkout (the record's preid) at the record's root, at its
#       old commit; last-deployed-SHA that commit; captua healthy; and no
#       crossing record, or the one this rollback undid (its newid the
#       record's rootid, its target the record's merged). That crossing
#       record, then the sentinel when it reads crossed-merge, then the
#       record are removed.
#   (b) A crossing record at crossed whose rootid is the record's preid,
#       whose old is the record's old and whose pre is the record's pre,
#       with that checkout there at that commit, and last-deployed-SHA the
#       old commit: the bridge has crossed again from the checkout the
#       rollback restored, and that crossing is not this rollback's to
#       remove; the record is removed. This depends on the bridge leaving
#       last-deployed-SHA as it was while it crosses: 0f4b969:scripts/
#       update.sh ends a crossing with exit 3 at line 3511, before any write
#       of it, and writes it only at line 2921 (--resolve-forward) and line
#       4164 (an update that completes).
# The files it reads and removes are named here, once, for the three
# scripts that carry this block (update.sh, rollback-update.sh,
# rollback-across-merge.sh). The records are read with rollback-across-
# merge.sh's checks (no symlinks, this user's, 0600 in a 0700 directory, the
# exact header and fields). It uses crossing_id_is, crossing_head,
# crossing_absent, backend_healthy and state_remove.
# ---------------------------------------------------------------------------
# NOTE(R2): before its rename phase, 0.3.2's update.sh reads these records
# under their old names (scripts/captua-names.sh), and it refuses a crossing
# record, or a rollback-across-merge record not at done: such a unit takes
# 0.3.1 first. After the rename phase none exists.
ACROSS_RECORD="$UNRESOLVED_FLAG_DIR/rollback-across-merge"
ACROSS_CROSS_RECORD="$UNRESOLVED_FLAG_DIR/crossing"
ACROSS_DEPLOYED_FILE="$LAST_DEPLOYED_SHA_FILE"
ACROSS_SENTINEL_FILE="$SHA_FILE"
ACROSS_DONE_PY='
import os, re, stat, sys
def ok_file(f):
    d = os.path.dirname(f)
    sd, sf = os.lstat(d), os.lstat(f)
    if not stat.S_ISDIR(sd.st_mode) or sd.st_uid != os.geteuid() or stat.S_IMODE(sd.st_mode) != 0o700:
        sys.exit("%s must be a directory (not a symlink) owned by uid %d with mode 0700" % (d, os.geteuid()))
    if not stat.S_ISREG(sf.st_mode) or sf.st_uid != os.geteuid() or stat.S_IMODE(sf.st_mode) != 0o600:
        sys.exit("%s must be a regular file (not a symlink) owned by uid %d with mode 0600" % (f, os.geteuid()))
FIELDS = ["step", "rule", "crossing", "root", "rootid", "pre", "post", "preid",
          "old", "merged", "dump", "digest", "image", "flag",
          "dbname", "dbuser", "dbhost", "dbport", "envkeep"]
ID = re.compile(r"[^:\s]+:[0-9]+:[0-9]+\Z")
SHA = re.compile(r"[0-9a-f]{40,64}\Z")
rec, cross = sys.argv[1], sys.argv[2]
try:
    ok_file(rec)
    text = open(rec, encoding="utf-8").read()
    if text.endswith("\n"):
        text = text[:-1]
    lines = text.split("\n")
    if lines[0] != "captua-rollback-across-merge 1" or len(lines) != len(FIELDS) + 1:
        sys.exit("%s is not a rollback record this script reads" % rec)
    v = {}
    for key, line in zip(FIELDS, lines[1:]):
        k, sep, value = line.partition(" ")
        if k != key or not sep or not value or " " in value or "\r" in value:
            sys.exit("%s: the line %r is not the field %s" % (rec, line, key))
        v[key] = value
    if v["step"] != "done":
        print("notdone")
        sys.exit(0)
    if not ID.match(v["preid"]) or not ID.match(v["rootid"]) or not SHA.match(v["old"]) \
            or not SHA.match(v["merged"]) or v["pre"] != v["root"] + ".pre-merge":
        sys.exit("%s names no valid checkouts" % rec)
    out = [v["root"], v["pre"], v["preid"], v["old"], v["rootid"], v["merged"]]
    if os.path.lexists(cross):
        ok_file(cross)
        ctext = open(cross, encoding="utf-8").read()
        if ctext.endswith("\n"):
            ctext = ctext[:-1]
        clines = ctext.split("\n")
        if clines[0] != "captua-crossing 6":
            sys.exit("%s is not a crossing record this script reads" % cross)
        c = {}
        for line in clines[1:]:
            k, sep, value = line.partition(" ")
            if sep and k not in c:
                c[k] = value
        out += ["crossing"] + [c.get(k) or "-" for k in ("step", "rootid", "old", "pre", "newid", "target")]
    else:
        out += ["nocrossing", "-", "-", "-", "-", "-", "-"]
    print(" ".join(out))
except (OSError, UnicodeError) as e:
    sys.exit(str(e))
'
ACROSS_DONE_ERR=""
ACROSS_DONE_STATE=""
across_done_settle() {
    local out root pre preid old rootid merged has step c_rootid c_old c_pre c_newid c_target deployed
    ACROSS_DONE_ERR=""; ACROSS_DONE_STATE=""
    crossing_absent "$ACROSS_RECORD" && return 0
    if ! out="$(python3 -c "$ACROSS_DONE_PY" "$ACROSS_RECORD" "$ACROSS_CROSS_RECORD" 2>&1)"; then
        ACROSS_DONE_ERR="$out"
        return 1
    fi
    [ "$out" != notdone ] || return 1
    read -r root pre preid old rootid merged has step c_rootid c_old c_pre c_newid c_target <<< "$out"
    deployed="$(tr -d '[:space:]' < "$ACROSS_DEPLOYED_FILE" 2>/dev/null || true)"
    if crossing_id_is "$root" "$preid" && [ "$(crossing_head "$root")" = "$old" ] \
            && [ "$deployed" = "$old" ] \
            && { [ "$has" = nocrossing ] || { [ "$c_newid" = "$rootid" ] && [ "$c_target" = "$merged" ]; }; } \
            && backend_healthy; then
        if [ "$has" = crossing ] && ! state_remove "$ACROSS_CROSS_RECORD"; then
            ACROSS_DONE_ERR="could not remove $ACROSS_CROSS_RECORD"
            return 1
        fi
        if [ "$(tr -d '[:space:]' < "$ACROSS_SENTINEL_FILE" 2>/dev/null)" = crossed-merge ] \
                && ! state_remove "$ACROSS_SENTINEL_FILE"; then
            ACROSS_DONE_ERR="could not remove $ACROSS_SENTINEL_FILE"
            return 1
        fi
        ACROSS_DONE_STATE=a
    elif [ "$has" = crossing ] && [ "$step" = crossed ] && [ "$c_rootid" = "$preid" ] \
            && [ "$c_old" = "$old" ] && [ "$c_pre" = "$pre" ] && crossing_id_is "$pre" "$preid" \
            && [ "$(crossing_head "$pre")" = "$old" ] && [ "$deployed" = "$old" ]; then
        ACROSS_DONE_STATE=b
    else
        ACROSS_DONE_ERR="the rollback record is at done, but the unit is in neither state that finishes it (see across_done_settle)"
        return 1
    fi
    if ! state_remove "$ACROSS_RECORD"; then
        ACROSS_DONE_ERR="could not remove $ACROSS_RECORD"
        ACROSS_DONE_STATE=""
        return 1
    fi
    echo "→ A rollback across the merge to $old had finished; what its done phase left is removed."
}
across_done_settle || true
if [ -e "$ACROSS_RECORD" ] || [ -L "$ACROSS_RECORD" ]; then
    echo "✗ A rollback across the merge stopped part-way ($ACROSS_RECORD, phase:"
    echo "  $(sed -n 's/^step //p' "$ACROSS_RECORD" 2>/dev/null | head -n 1 | grep . || echo unreadable)). This script does not resolve it; rollback-across-merge.sh"
    echo "  does, from the merged checkout (at $(cd "$PROJECT_ROOT" 2>/dev/null && pwd -P), or at"
    echo "  $(cd "$PROJECT_ROOT" 2>/dev/null && pwd -P).post-merge once the checkouts were exchanged):"
    echo "      sudo <that checkout>/scripts/rollback-across-merge.sh --resume-after-restore"
    echo "  Nothing has been changed — the database, the code and the service are"
    echo "  as they were."
    exit 1
fi

# A crossing to the merged layout, at any step, is not this script's to undo:
# while its record exists (/etc/captua/crossing, written by the bridge
# release's update.sh and removed by the install that follows it), this
# script refuses before anything is stopped, restored or moved, whatever
# dump it is given. The record is read as update.sh reads it (a regular
# file of this user's, mode 0600, in a 0700 directory, no symlink); one that
# cannot be read so is refused too.
# NOTE(R2): before its rename phase, 0.3.2's update.sh reads these records
# under their old names (scripts/captua-names.sh), and it refuses a crossing
# record, or a rollback-across-merge record not at done: such a unit takes
# 0.3.1 first. After the rename phase none exists.
CROSS_RECORD="$UNRESOLVED_FLAG_DIR/crossing"
if [ -e "$CROSS_RECORD" ] || [ -L "$CROSS_RECORD" ]; then
    cross_step=""
    if cross_err="$(python3 -c '
import os, stat, sys
f = sys.argv[1]
d = os.path.dirname(f)
st, sf = os.lstat(d), os.lstat(f)
if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
    sys.exit("%s must be a directory (not a symlink) owned by uid %d with mode 0700" % (d, os.geteuid()))
if not stat.S_ISREG(sf.st_mode) or sf.st_uid != os.geteuid() or stat.S_IMODE(sf.st_mode) != 0o600:
    sys.exit("%s must be a regular file (not a symlink) owned by uid %d with mode 0600" % (f, os.geteuid()))
' "$CROSS_RECORD" 2>&1)" && [ "$(head -n 1 "$CROSS_RECORD" 2>/dev/null)" = "captua-crossing 6" ]; then
        cross_step="$(sed -n 's/^step //p' "$CROSS_RECORD" 2>/dev/null | head -n 1)"
        cross_pre="$(sed -n 's/^pre //p' "$CROSS_RECORD" 2>/dev/null | head -n 1)"
    fi
    echo "✗ This unit is crossing to the merged layout ($CROSS_RECORD, step: ${cross_step:-unreadable})."
    if [ -z "$cross_step" ]; then
        echo "  The record cannot be read: ${cross_err:-its first line is not 'captua-crossing 6'}."
    fi
    echo "  This script does not undo a crossing or go back across the merge. The"
    echo "  previous checkout is kept at:"
    echo "      ${cross_pre:-$(cd "$PROJECT_ROOT" 2>/dev/null && pwd -P).pre-merge}"
    echo "  Going back across the merge starts from it, with:"
    echo "      sudo $(cd "$PROJECT_ROOT" 2>/dev/null && pwd -P)/scripts/rollback-across-merge.sh"
    echo "  Nothing has been changed — the database, the code and the service are"
    echo "  as they were."
    exit 1
fi

# The first install after the crossing to the merged layout writes the
# literal crossed-merge as pre-update-SHA: the version before it is in the
# layout before the merge, and returning to it crosses the merge back, which
# this script does not do. It refuses on that value before anything is
# stopped, restored or moved, whatever dump it is given, an external one
# included. An absent pre-update-SHA is not this case (see step 1).
if [ "$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null)" = crossed-merge ]; then
    echo "✗ The last update was the first install after this unit crossed to the"
    echo "  merged layout ($SHA_FILE says crossed-merge). The version before it is"
    echo "  in the layout before the merge, and this script does not go back across"
    echo "  the merge. The previous checkout is kept at:"
    echo "      $(cd "$PROJECT_ROOT" 2>/dev/null && pwd -P).pre-merge"
    echo "  Going back across the merge starts from it, with:"
    echo "      sudo $(cd "$PROJECT_ROOT" 2>/dev/null && pwd -P)/scripts/rollback-across-merge.sh"
    echo "  Nothing has been changed — the database, the code and the service are"
    echo "  as they were."
    exit 1
fi

# A .partial file is a dump that update.sh has not verified (take_dump
# writes there and renames only a verified dump to its .sql.gz name). It is
# never restored, wherever it is and however it is named; and the stale ones
# update.sh left in backups/ are removed, durably, before a dump is selected.
# Either refusal changes nothing. An external dump with any other name is
# taken as before.
case "$DUMP_ARG" in
    *.partial)
        echo "✗ $DUMP_ARG is a partial backup: update.sh did not finish or verify it."
        echo "  It is never restored. Nothing has been changed. Name a verified"
        echo "  backup (pre-update-*.sql.gz in $BACKUP_DIR) or an external dump."
        exit 1 ;;
esac
if [ -d "$BACKUP_DIR" ] && [ ! -L "$BACKUP_DIR" ]; then
    for partial in "$BACKUP_DIR"/pre-update-*.sql.gz.partial; do
        { [ -e "$partial" ] || [ -L "$partial" ]; } || continue
        if ! state_remove "$partial" 2>/dev/null; then
            echo "✗ Could not remove the partial backup $partial, left by an update"
            echo "  that was cut off. Nothing has been changed. Move it aside, then"
            echo "  run this again."
            exit 1
        fi
        echo "  Removed a partial backup left by an earlier update: $partial"
    done
fi

