# shellcheck shell=bash
# Part of scripts/update.sh: the checks of the arguments and of the test
# settings, the update locks with the hand-over's and the rename re-exec's
# checks of them, the unit's paths and settings, and the backup directory
# with the dump writer.
# update.sh loads it with `.` from beside itself, where these lines stand in
# the run, before the pull and the rename phase move anything. Not run on
# its own.
#
# Version: 0.5.0

if [ "$RESOLVE_NO_START" -eq 1 ] && [ "$RESOLVE_FORWARD" -ne 1 ]; then
    echo "✗ --no-start goes with --resolve-forward only."
    exit 2
fi
# Without --no-pull the update fetches, which an offline unit cannot do.
if [ "$OFFLINE" -eq 1 ] && { [ "$DO_PULL" -eq 1 ] || [ "$RESOLVE_FORWARD" -eq 1 ]; }; then
    echo "✗ --offline goes with --no-pull only."
    exit 2
fi

FAIL_AT="$(captua_env UPDATE_FAIL_AT)"
case "$FAIL_AT" in
    ""|fetched|build|pixi|stopped|dumped|migrate|started|served) ;;
    *) echo "✗ CAPTUA_UPDATE_FAIL_AT='$FAIL_AT' is not a failure point this script knows."
       echo "  Known: fetched build pixi stopped dumped migrate started served (test only)."
       exit 2 ;;
esac
KILL_AT="$(captua_env UPDATE_KILL_AT)"
case "$KILL_AT" in
    ""|term:checkpointed) ;;
    *) echo "✗ CAPTUA_UPDATE_KILL_AT='$KILL_AT' is not a point this script knows."
       echo "  Known: term:checkpointed (test only)."
       exit 2 ;;
esac
# Test only: CAPTUA_RENAME_KILL_AT=<point> makes the rename phase send this
# script SIGKILL, a power cut, at one point: rename:<row> right after the
# row's work and before the record says it is done; role:created and
# role:renamed inside the database row, after the temporary superuser is
# created and after the role is renamed. Never set it on an appliance in
# service. state:first comes after the state row's first rename,
# finish:between between the finish row's two boot guards, and
# environment:removed between the removal of the pixi environment and its
# install, environment:installed between the install and what the backend
# needs beyond the lockfile, and safe:between between the two halves of a
# safe.directory replacement, paths:before between the paths row's record of
# its counts and its transaction. CAPTUA_TEST_DF_AVAIL_KB stands in for the free
# space df reports.
RENAME_KILL_AT="${CAPTUA_RENAME_KILL_AT:-}"
case "$RENAME_KILL_AT" in
    ""|rename:service|rename:docker|rename:state|rename:volatile|rename:settings|rename:database|rename:systemd|rename:files|rename:kiosk|rename:boot|rename:origin|rename:finish|rename:checkout|rename:environment|rename:paths|paths:before|environment:removed|environment:installed|safe:between|role:created|role:renamed|state:first|finish:between) ;;
    *) echo "✗ CAPTUA_RENAME_KILL_AT='$RENAME_KILL_AT' is not a point this script knows (test only)."
       exit 2 ;;
esac
HEALTH_TIMEOUT="$(captua_env UPDATE_HEALTH_TIMEOUT 300)"
HEALTH_POLL="$(captua_env UPDATE_HEALTH_POLL 5)"

# One update or rollback at a time. update.sh and rollback-update.sh (and
# its kept copy under /var/lib/captua) take the same lock, held until they exit,
# so two runs cannot interleave a stop, a backup, a migration and a restore.
# The file is opened without truncating it, so a refused run can read the
# holder's pid; the holder writes its own once it has the lock.
# Two locks are taken, in this order: the old one (its name in
# scripts/captua-names.sh), on descriptor 9, which 0.3.2's scripts take and
# hold across their hand-over, then CAPTUA_LOCK_FILE, on descriptor 8. A
# 0.3.2 script cannot then start beside this one, nor this one beside it.
CAPTUA_OLD_LOCK_FILE="$(captua_name_old /run/captua-update.lock)"
CAPTUA_LOCK_FILE="/run/captua-update.lock"
# held, or none when flock is not installed; passed on at the hand-over.
UPDATE_LOCK=none
# lock_busy <file>: the refusal when another run holds <file>.
lock_busy() {
    local holder
    holder="$(head -n 1 "$1" 2>/dev/null | tr -dc '0-9')"
    echo "✗ Another update or rollback is running (pid ${holder:-unknown}). This one"
    echo "  will not run alongside it; wait for it to finish, then run this again."
    exit 1
}
# take_new_lock: CAPTUA_LOCK_FILE on descriptor 8. A descriptor 8 already
# open on it is this process's (an earlier script of this run, before a
# hand-over) and is locked again, never opened anew: opening the file onto 8
# would close the old descriptor and release the lock.
take_new_lock() {
    # The two names on one file: descriptor 9 holds it already.
    if fd_is 9 "$CAPTUA_LOCK_FILE"; then
        return 0
    fi
    if ! fd_is 8 "$CAPTUA_LOCK_FILE"; then
        if ! exec 8<>"$CAPTUA_LOCK_FILE"; then
            echo "✗ Could not open $CAPTUA_LOCK_FILE."
            exit 1
        fi
    fi
    flock -n 8 || lock_busy "$CAPTUA_LOCK_FILE"
    printf '%s\n' "$$" > "$CAPTUA_LOCK_FILE" 2>/dev/null || true
}
# fd_is <descriptor> <file>: the descriptor is open on that file.
fd_is() {
    python3 -c 'import os, sys
try:
    a = os.fstat(int(sys.argv[1]))
    b = os.stat(sys.argv[2])
except OSError:
    sys.exit(1)
sys.exit(0 if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) else 1)' "$1" "$2" 2>/dev/null
}
take_update_lock() {
    if ! command -v flock >/dev/null 2>&1; then
        echo "⚠ flock is not installed: another update or rollback is not ruled out."
        return 0
    fi
    if ! exec 9<>"$CAPTUA_OLD_LOCK_FILE"; then
        echo "✗ Could not open $CAPTUA_OLD_LOCK_FILE."
        exit 1
    fi
    flock -n 9 || lock_busy "$CAPTUA_OLD_LOCK_FILE"
    printf '%s\n' "$$" > "$CAPTUA_OLD_LOCK_FILE" 2>/dev/null || true
    take_new_lock
    UPDATE_LOCK=held
}
# handover_lock_check: in a handed-over run the old lock is still the one the
# previous update.sh took, in this same process. exec keeps the pid, so the
# pid in the lock file stays right, and keeps descriptor 9 open, so the lock
# stays held with no moment between the two scripts when it is free. The
# descriptor is never opened again here: opening the file anew onto 9 would
# close the old descriptor and release the lock. Checked: the marker's pid is
# this process, descriptor 9 is open on the old lock file, and flock on it
# succeeds (it does on the descriptor that holds the lock, and fails while
# another descriptor holds it). Then CAPTUA_LOCK_FILE is taken, or taken
# again on descriptor 8 when the previous script held it there. A run that
# does not pass is refused before anything else and restores nothing:
# another update or rollback may hold a lock.
handover_lock_check() {
    local why=""
    if [ "${CAPTUA_UPDATE_HANDOVER_PID:-}" != "$$" ]; then
        why="the marker names process ${CAPTUA_UPDATE_HANDOVER_PID:-(none)}, and this is $$"
    elif [ "${CAPTUA_UPDATE_HANDOVER_LOCK:-}" = held ]; then
        if ! fd_is 9 "$CAPTUA_OLD_LOCK_FILE"; then
            why="descriptor 9 is not open on $CAPTUA_OLD_LOCK_FILE"
        elif ! flock -n 9; then
            why="the lock on $CAPTUA_OLD_LOCK_FILE is held, and not through descriptor 9"
        fi
    elif [ "${CAPTUA_UPDATE_HANDOVER_LOCK:-}" = none ]; then
        if command -v flock >/dev/null 2>&1; then
            why="the marker says no lock was taken, and flock is installed"
        fi
    else
        why="the marker does not say whether the update lock is held"
    fi
    if [ -n "$why" ]; then
        echo "✗ This run is marked as a hand-over (CAPTUA_UPDATE_HANDOVER), but it is not a"
        echo "  hand-over from update.sh in this process: $why."
        echo "  Nothing has been changed or put back: another update or rollback may"
        echo "  hold the lock. Run update.sh without the marker."
        exit 1
    fi
    [ "$CAPTUA_UPDATE_HANDOVER_LOCK" != held ] || take_new_lock
    UPDATE_LOCK="$CAPTUA_UPDATE_HANDOVER_LOCK"
}
# The rename phase's re-exec (rename_reexec): after the checkout moves, the
# run goes on in the update.sh at the new path, in this same process, with
# the hand-over's marker and fields and CAPTUA_RENAME_REEXEC=<new checkout>,
# CAPTUA_RENAME_REEXEC_PID=<this process>. Refused here, before anything,
# unless the marker names this process and this checkout and goes with a
# hand-over marker; rename_reexec_accept checks the rest once the record is
# read.
RENAME_REEXEC_IN=0
if [ -n "${CAPTUA_RENAME_REEXEC+x}" ]; then
    reexec_why=""
    if [ "${CAPTUA_RENAME_REEXEC_PID:-}" != "$$" ]; then
        reexec_why="the marker names process ${CAPTUA_RENAME_REEXEC_PID:-(none)}, and this is $$"
    elif [ "$CAPTUA_RENAME_REEXEC" != "$PROJECT_ROOT" ]; then
        reexec_why="the marker names the checkout $CAPTUA_RENAME_REEXEC, and this one is $PROJECT_ROOT"
    elif [ "$HANDOVER_IN" -ne 1 ]; then
        reexec_why="it carries no hand-over marker"
    fi
    if [ -n "$reexec_why" ]; then
        echo "✗ This run carries the rename phase's re-exec marker (CAPTUA_RENAME_REEXEC), but"
        echo "  it is not a re-exec of this update: $reexec_why."
        echo "  Nothing has been changed. Run update.sh without the marker."
        exit 1
    fi
    RENAME_REEXEC_IN=1
fi
if [ "$HANDOVER_IN" -eq 1 ]; then
    handover_lock_check
else
    take_update_lock
fi

# Load DB credentials the same way docker compose does: from the project .env.
# The bare ${VAR:-default} fallbacks below only apply if .env is absent, so the
# pg_dump and pg_isready calls talk to the DB with the SAME user the container
# was created with.
if [ -f "$PROJECT_ROOT/.env" ]; then
    set -a
    # shellcheck disable=SC1091
    . "$PROJECT_ROOT/.env"
    set +a
fi
DATABASE_USER="${DATABASE_USER:-user}"
DATABASE_NAME="${DATABASE_NAME:-digitization_toolkit}"

# Resolve real user. The fallback is the CHECKOUT'S OWNER, not whoami: with no
# SUDO_USER -- a systemd unit, NEH-186's admin-triggered path -- whoami is root,
# and then PIXI_BIN below would be /root/.pixi/bin/pixi, which does not exist on
# a unit where pixi was installed for the appliance user: the deploy would stop
# at `pixi install` with "env: '/root/.pixi/bin/pixi': No such file or
# directory". The pixi and migration calls run as CAPTUA_USER; git runs as the
# checkout's owner (REPO_USER below).
if [ -n "$SUDO_USER" ]; then
    CAPTUA_USER="$SUDO_USER"
else
    CAPTUA_USER="$(stat -c %U "$PROJECT_ROOT" 2>/dev/null || whoami)"
fi
CAPTUA_USER_HOME=$(eval echo "~$CAPTUA_USER")
PIXI_BIN="$CAPTUA_USER_HOME/.pixi/bin/pixi"

run_as_user() {
    sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" PATH="$CAPTUA_USER_HOME/.pixi/bin:$PATH" "$@"
}

# Who git must run as: the repository's actual owner, asked of the filesystem
# rather than inferred. In a service context with no SUDO_USER, git run as
# root hits the dubious-ownership failure (NEH-271), because root's global
# config carries no safe.directory. CAPTUA_USER can still be root when `stat`
# fails and the fallback is whoami, so git does not use it. The owner's HOME
# also matters: an insteadOf rewrite for the remote's URL (NEH-217) lives in
# that user's global config, not root's.
REPO_USER="$(stat -c %U "$PROJECT_ROOT" 2>/dev/null || true)"
[ -n "$REPO_USER" ] || REPO_USER="$CAPTUA_USER"
REPO_USER_HOME=$(eval echo "~$REPO_USER")
run_as_repo_owner() {
    sudo -u "$REPO_USER" env HOME="$REPO_USER_HOME" "$@"
}

COMPOSE="docker compose -f $PROJECT_ROOT/docker-compose.yml -f $PROJECT_ROOT/docker-compose.pi.yml"

# Backup location (also used by rollback-update.sh — keep these in sync).
BACKUP_DIR="/var/lib/captua/backups"
SHA_FILE="$BACKUP_DIR/pre-update-SHA"
REF_FILE="$BACKUP_DIR/pre-update-ref"
# Written when an update fails after the new version was started: the code is
# the new version's and the database is migrated for it, while
# last-deployed-SHA still names the previous version. Until it is resolved
# (rollback-update.sh removes it after a successful rollback), this script
# refuses to run: a retry would take the previous version as its restore
# target and restore or start it over a database migrated for the new one.
# rollback-update.sh reads the same path; keep the two in sync.
UNRESOLVED_FILE="$BACKUP_DIR/unresolved-deployment"
# While a record exists the unit must not start, on a reboot or a restart, so
# the record is mirrored by a flag that a systemd drop-in turns into a start
# condition for captua.service. Kept outside /var/lib/captua, in a root-only
# directory. rollback-update.sh and --resolve-forward remove it on success;
# keep these paths in sync with rollback-update.sh.
UNRESOLVED_FLAG_DIR="/etc/captua"
UNRESOLVED_FLAG="$UNRESOLVED_FLAG_DIR/unresolved-deployment"
UNRESOLVED_DROPIN="/etc/systemd/system/captua.service.d/unresolved.conf"
SYSTEM_HELPER="/usr/local/bin/captua-system-helper"
UPDATE_PAGE_MARKER="/run/captua-update-page.wanted"
# nginx's copy of the update page, and the installed page it is copied from.
NGINX_PAGE_DIR="/run/captua-nginx-page"
UPDATE_PAGE_SRC="/usr/local/share/captua-update-page"
# Frontend image that was serving when LAST_DEPLOYED_SHA_FILE's commit was
# successfully deployed ("sha:" and "image:" lines; written only on success).
LAST_DEPLOYED_FRONTEND_FILE="$BACKUP_DIR/last-deployed-frontend"
LAST_DEPLOYED_SHA_FILE="$BACKUP_DIR/last-deployed-SHA"
KEEP_DUMPS=5
# State kept outside the checkout. rollback-update.sh keeps its copy of itself
# here; update.sh puts one there before a restore moves scripts/ (below).
STATE_DIR="/var/lib/captua"
ROLLBACK_SCRIPT_COPY="$STATE_DIR/rollback-update.sh"

# The dumps hold every account's password hash (users.hashed_password), so
# the directory and the dumps in it are root's alone. Under root's default
# umask a dump would be 0644 in a 0755 directory, readable by any local
# user. Nothing that runs as
# another user reads this directory: update.sh and rollback-update.sh both run
# as root, setup.sh writes last-deployed-SHA as root, and the backend writes
# its own catalogue dumps to /var/lib/captua/tmp (backend
# app/core/catalogue_backup.py, _dump_dir), not here. So the state files
# beside the dumps (pre-update-SHA, pre-update-ref, pre-update-state-*,
# last-deployed-*) keep their 0644 and are private through the directory.
#
# secure_backup_dir: create the directory, or find it, and make it root:root
# 0700. A symlink or a non-directory at the path is refused: chown and chmod
# follow a symlink and would act on whatever it names.
secure_backup_dir() {
    if [ -L "$BACKUP_DIR" ]; then
        echo "✗ $BACKUP_DIR is a symbolic link. The pre-update backups hold"
        echo "  password hashes and must be in a directory of their own. Move the"
        echo "  link aside and run this again."
        return 1
    fi
    if [ -e "$BACKUP_DIR" ] && [ ! -d "$BACKUP_DIR" ]; then
        echo "✗ $BACKUP_DIR exists and is not a directory. Move it aside and run"
        echo "  this again."
        return 1
    fi
    local was_open=0
    if [ -d "$BACKUP_DIR" ] && [ -z "$(find "$BACKUP_DIR" -maxdepth 0 -perm 0700 2>/dev/null)" ]; then
        was_open=1
    fi
    if ! { mkdir -p "$BACKUP_DIR" && chown root:root "$BACKUP_DIR" && chmod 0700 "$BACKUP_DIR"; }; then
        echo "✗ Could not make $BACKUP_DIR private (root:root, mode 0700)."
        echo "  Aborting before a new backup is written into it."
        return 1
    fi
    if [ "$was_open" -eq 1 ]; then
        echo "  Backup directory $BACKUP_DIR set to owner root, mode 0700:"
        echo "  it was readable by other local users."
    fi
}

# tighten_existing_dumps: set every dump already in the directory to 0600.
# Dumps written before the directory was made private can be 0644. Symlinks
# are skipped (find does not follow them), so nothing outside the directory
# is changed.
tighten_existing_dumps() {
    local open count=0 f
    open="$(find "$BACKUP_DIR" -maxdepth 1 -type f -name 'pre-update-*.sql.gz' ! -perm 0600 2>/dev/null)"
    [ -n "$open" ] || return 0
    while IFS= read -r f; do
        if chmod 0600 "$f"; then
            count=$((count + 1))
        else
            echo "  ⚠ Could not set $f to mode 0600."
        fi
    done <<< "$open"
    if [ "$count" -gt 0 ]; then
        echo "  Tightened $count earlier pre-update backups to mode 0600: they hold"
        echo "  every account's password hash and were readable by other local users."
    fi
}

# write_dump <file> <command...>: run the command and write its output,
# gzipped, to <file>, created 0600 from the start. The umask is set in a
# subshell for this pipeline only, so the file is never readable by others,
# not even while it is being written; chmod after the write would leave that
# window. pipefail so a failing command fails the call although gzip exits 0.
write_dump() {
    local file="$1"
    shift
    ( umask 077; set -o pipefail; "$@" | gzip > "$file" )
}

