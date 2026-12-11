#!/bin/bash
# Roll a unit back across the merge: from the merged layout, where frontend/
# and backend/ are folders of one repository, to the checkout the bridge
# release kept at <root>.pre-merge when it crossed the unit, with the
# database as it was before the crossed install's migration.
#
# Usage: sudo <root>/scripts/rollback-across-merge.sh [--yes] [--accept-lost-stems]
#        sudo <root>.post-merge/scripts/rollback-across-merge.sh --resume-after-restore
#   --yes        no confirmation prompt (for scripted use).
#   --accept-lost-stems
#                restore although volumes would be cut off from their files
#                (the check rollback-update.sh makes, below).
#   --resume-after-restore
#                after a run that stopped at restoring, exchanging,
#                reinstalling or starting: the database is checked to hold
#                the dump's data (the data of a fresh pg_dump against the
#                dump file's, the file checked against the digest recorded
#                before the load), and the run goes on from the phase the
#                record names. Nothing is restored by it. A database that is
#                not the dump's (a load that failed, or the old version having
#                saved data once started) is refused: restore the dump by
#                hand, then resume.
# It runs as root, from the merged checkout (at <root> until the exchange,
# at <root>.post-merge after it), under the update lock update.sh and
# rollback-update.sh take.
#
# When it may run: a crossing record (/etc/dtk/crossing) at crossed,
# installing, migrating or starting, the crossed install's states before its
# checkpoint (or no install yet). The record's identities and paths are the
# authority, validated as update.sh validates them: the root is the new
# checkout at the target, <root>.new is absent, <root>.pre-merge is the
# previous checkout at the old commit, the start flag the crossing set is
# there. At crossed and installing no migration has run: there is no dump to
# restore (`dump none`). At migrating and starting the dump is the record's
# `dump` line. Anything else is refused, naming what differs, with nothing
# changed. After a completed crossing (the crossing record at checkpointed,
# or gone) there is no rollback across the merge in this release: problems
# on the merged layout are fixed forward, with an update.
# Before anything is stopped:
#   • the old checkout is clean and on its pins (no modified or staged
#     tracked file, every submodule initialised and on the commit the
#     superproject pins, no assume-unchanged or skip-worktree entry: the
#     bridge's own checks), checked again at every resume before it goes on;
#   • every path the run creates, <root>.post-merge and the .env backup, is
#     absent;
#   • the old frontend image, named by the last-deployed-frontend record of
#     the old commit, is on this unit (a rebuild would run npm and may need
#     the network);
#   • the database is the standard one: the old checkout's backend, with
#     the merged .env (the one it runs with after reinstalling), resolves
#     DATABASE_HOST to localhost or 127.0.0.1 (unset, its default is db,
#     which is not that endpoint) and DATABASE_PORT to the port the old
#     checkout's Compose configuration publishes for the db container; the
#     four values are literal in every file the backend reads (no "$", which
#     python-dotenv would interpolate against an environment the probe does
#     not have); all of it is checked again on every entry to restoring and
#     starting. The restore and every digest run
#     inside that container (docker compose exec db); the backend connects
#     to localhost at that published port, which Compose forwards to the
#     same container, so both reach one server. Anything else is refused.
#
# The phases, kept in its own record, ACR_RECORD (/etc/dtk/rollback-across-
# merge), written durably before each phase begins and read with the
# crossing record's rules (no symlinks, root's, 0600 in a 0700 directory,
# the exact header and fields):
#   stopping      the start flag set, durably, then the service stopped.
#   restoring     the database loaded from the dump (none: nothing done),
#                 as rollback-update.sh loads one, under the merged
#                 checkout's tools, and checked to be the dump's.
#   exchanging    <root> and <root>.pre-merge exchanged in one rename
#                 (renameat2 RENAME_EXCHANGE), then the merged checkout,
#                 now at <root>.pre-merge, renamed <root>.post-merge.
#   reinstalling  from the old checkout: the merged .env copied over the old
#                 one (the database role's password may have been set from
#                 it after the crossing, and a dump carries no role
#                 passwords; the old one is kept in backups/ as
#                 env-before-rollback-<timestamp>, 0600), the system helper
#                 and its drop-in (install-system-helper.sh), the Wi-Fi rule
#                 (install-network-permissions.sh), the start guard's
#                 drop-in, and the old frontend image tagged again. Not run
#                 again: provision-chdk-usb, provision-rclone and
#                 provision-hostname, the same in both layouts and able to
#                 use the network; the rename to captua is not undone (no
#                 update or rollback undoes it, and the old code runs under
#                 it). The pixi environment is the old checkout's own, which
#                 the crossing copied and never changed.
#   starting      the flag removed, durably, the service started, /health;
#                 then last-deployed-frontend and the checkpoint, the
#                 durable write of last-deployed-SHA = the old commit,
#                 followed by the record at done.
#   done          the crossing record, the crossed-merge sentinel
#                 (pre-update-SHA, when it reads crossed-merge) and this
#                 record removed, in that order, each durably.
#                 <root>.post-merge is kept.
# The rule: every exit and resume decision reads the record from disk.
#   • A failure or a signal at stopping: the service is stopped and the
#     flag kept; the next run starts again from stopping.
#   • At restoring, exchanging, reinstalling or starting: no automatic
#     restore beyond phase 2. The service is stopped, the flag set again,
#     the record kept; the next run refuses, printing the phase, the dump
#     and the ways out (--resume-after-restore, or restoring the dump by
#     hand first). From the flag's removal to the record at done a reboot
#     can start the old version; that is the accepted limit, and the next
#     run refuses at starting.
#   • At done: the unit is left running. A later run of this script
#     finishes it when the old checkout is at the root at its commit,
#     deployed and healthy (removing what of the crossing record and the
#     sentinel is left); a record at done is otherwise finished business,
#     removed by any of the three scripts in the states across_done_settle
#     names.
#
# Test only: CAPTUA_ACROSS_FAIL_AT=<phase> (DTK_ too) fails right after the
# durable write of <phase> (stopping restoring exchanging reinstalling
# starting done), =exchanged after the exchange and before the rename,
# =uncrossed after the crossing record is removed at done, before the
# sentinel; =cleared after the sentinel, before the record.
# CAPTUA_ACROSS_KILL_AT=term:<phase> sends this script SIGTERM right after
# the durable write of <phase>. Never set either on an appliance in
# service.
#
# This file holds the options, the paths, the update locks, who runs what
# (set_project_root) and the main run. The rest is in three files beside it,
# loaded with `.` at the places their lines hold in the run and never run on
# their own:
#   rollback-across-merge-checks.sh   durable state, health, the crossing's
#                                     identities and exchange, the checks on
#                                     the old checkout and the database
#   rollback-across-merge-record.sh   this script's record, the digests,
#                                     where the checkouts are, the exit
#                                     handler and the done phase
#   rollback-across-merge-phases.sh   the stem guard, carry_env, the phases
# All three are loaded once the update locks are held and before the first
# phase: the exchange moves this checkout after everything is loaded.
#
# Version: 0.5.0

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SELF_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=captua-env.sh
. "$SCRIPT_DIR/captua-env.sh"

ASSUME_YES=0
ACCEPT_LOST_STEMS=0
RESUME=0
USAGE="Usage: sudo ./scripts/rollback-across-merge.sh [--yes] [--accept-lost-stems] [--resume-after-restore]"
for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        --accept-lost-stems) ACCEPT_LOST_STEMS=1 ;;
        --resume-after-restore) RESUME=1 ;;
        *) echo "Unknown argument: $arg"; echo "$USAGE"; exit 2 ;;
    esac
done

FAIL_AT="$(captua_env ACROSS_FAIL_AT)"
case "$FAIL_AT" in
    ""|stopping|restoring|exchanging|exchanged|reinstalling|starting|done|uncrossed|cleared) ;;
    *) echo "✗ DTK_ACROSS_FAIL_AT='$FAIL_AT' is not a point this script knows (test only)."; exit 2 ;;
esac
KILL_AT="$(captua_env ACROSS_KILL_AT)"
case "$KILL_AT" in
    ""|term:stopping|term:restoring|term:exchanging|term:reinstalling|term:starting|term:done) ;;
    *) echo "✗ DTK_ACROSS_KILL_AT='$KILL_AT' is not a point this script knows (test only)."; exit 2 ;;
esac
HEALTH_TIMEOUT="$(captua_env UPDATE_HEALTH_TIMEOUT 300)"
HEALTH_POLL="$(captua_env UPDATE_HEALTH_POLL 5)"

# The paths update.sh and rollback-update.sh use; keep them in sync.
BACKUP_DIR="/var/lib/dtk/backups"
STATE_DIR="/var/lib/dtk"
SHA_FILE="$BACKUP_DIR/pre-update-SHA"
UNRESOLVED_FILE="$BACKUP_DIR/unresolved-deployment"
LAST_DEPLOYED_FRONTEND_FILE="$BACKUP_DIR/last-deployed-frontend"
LAST_DEPLOYED_SHA_FILE="$BACKUP_DIR/last-deployed-SHA"
UNRESOLVED_FLAG_DIR="/etc/dtk"
UNRESOLVED_FLAG="$UNRESOLVED_FLAG_DIR/unresolved-deployment"
UNRESOLVED_DROPIN="/etc/systemd/system/dtk.service.d/unresolved.conf"
CROSS_RECORD="$UNRESOLVED_FLAG_DIR/crossing"
ACR_RECORD="$UNRESOLVED_FLAG_DIR/rollback-across-merge"
DTK_LOCK_FILE="/run/dtk-update.lock"

# ---- verbatim from scripts/update.sh:141-158 (this release) ----
take_update_lock() {
    local holder
    if ! command -v flock >/dev/null 2>&1; then
        echo "⚠ flock is not installed: another update or rollback is not ruled out."
        return 0
    fi
    if ! exec 9<>"$DTK_LOCK_FILE"; then
        echo "✗ Could not open $DTK_LOCK_FILE."
        exit 1
    fi
    if ! flock -n 9; then
        holder="$(head -n 1 "$DTK_LOCK_FILE" 2>/dev/null | tr -dc '0-9')"
        echo "✗ Another update or rollback is running (pid ${holder:-unknown}). This one"
        echo "  will not run alongside it; wait for it to finish, then run this again."
        exit 1
    fi
    printf '%s\n' "$$" > "$DTK_LOCK_FILE" 2>/dev/null || true
}
# ---- end of the verbatim copy ----
take_update_lock
# And the lock of the scripts that carry the captua names, on descriptor 8,
# unless it is the file descriptor 9 holds.
CAPTUA_LOCK_FILE="/run/captua-update.lock"
if command -v flock >/dev/null 2>&1 \
        && ! python3 -c 'import os, sys
try:
    a, b = os.fstat(9), os.stat(sys.argv[1])
    sys.exit(0 if (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) else 1)
except OSError:
    sys.exit(1)' "$CAPTUA_LOCK_FILE" 2>/dev/null; then
    if ! exec 8<>"$CAPTUA_LOCK_FILE"; then
        echo "✗ Could not open $CAPTUA_LOCK_FILE."
        exit 1
    fi
    if ! flock -n 8; then
        echo "✗ Another update or rollback is running (pid $(head -n 1 "$CAPTUA_LOCK_FILE" 2>/dev/null | tr -dc '0-9')). This one"
        echo "  will not run alongside it; wait for it to finish, then run this again."
        exit 1
    fi
fi
# A unit that took 0.3.3's move to the captua names goes back through
# rollback-update.sh, which also reverses the move; this script knows only
# the old names.
if [ -e /var/lib/captua-rename ] || [ -L /var/lib/captua-rename ]; then
    echo "✗ This unit carries the captua names (/var/lib/captua-rename): roll 0.3.3 back first,"
    echo "  with rollback-update.sh, which also moves the unit back to the dtk names."
    echo "  Nothing has been changed."
    exit 1
fi

# Who runs what, as update.sh resolves it, for the checkout at
# PROJECT_ROOT (set_project_root).
run_as_user() {
    sudo -u "$DTK_USER" env HOME="$DTK_USER_HOME" PATH="$DTK_USER_HOME/.pixi/bin:$PATH" "$@"
}
run_as_repo_owner() {
    sudo -u "$REPO_USER" env HOME="$REPO_USER_HOME" "$@"
}
set_project_root() {
    PROJECT_ROOT="$1"
    if [ -n "${SUDO_USER:-}" ]; then
        DTK_USER="$SUDO_USER"
    else
        DTK_USER="$(stat -c %U "$PROJECT_ROOT" 2>/dev/null || whoami)"
    fi
    DTK_USER_HOME=$(eval echo "~$DTK_USER")
    REPO_USER="$(stat -c %U "$PROJECT_ROOT" 2>/dev/null || true)"
    [ -n "$REPO_USER" ] || REPO_USER="$DTK_USER"
    REPO_USER_HOME=$(eval echo "~$REPO_USER")
    COMPOSE="docker compose -f $PROJECT_ROOT/docker-compose.yml -f $PROJECT_ROOT/docker-compose.pi.yml"
}
set_project_root "$SELF_ROOT"

# shellcheck source=rollback-across-merge-checks.sh
. "$SCRIPT_DIR/rollback-across-merge-checks.sh"

# shellcheck source=rollback-across-merge-record.sh
. "$SCRIPT_DIR/rollback-across-merge-record.sh"

# shellcheck source=rollback-across-merge-phases.sh
. "$SCRIPT_DIR/rollback-across-merge-phases.sh"


# ---------------------------------------------------------------------------
# Main.
# ---------------------------------------------------------------------------
echo "=========================================="
echo " Captua — roll back across the merge"
echo "=========================================="
echo ""

# A record at done: what done left is finished by across_done_settle. In
# its state (a), the old checkout running, that is the end of this run; in
# (b), a new crossing kept the checkout it restored, and this run goes on as
# if there were no record.
if ! crossing_absent "$ACR_RECORD" && [ "$(acr_disk_step)" = done ]; then
    if ! acr_read; then
        refuse "✗ The rollback record $ACR_RECORD cannot be used: $ACR_ERR"
    fi
    set_project_root "$A_ROOT"
    if across_done_settle && [ "$ACROSS_DONE_STATE" = a ]; then
        echo "  ✓ Rolled back across the merge. The unit runs $A_OLD at $A_ROOT; the merged"
        echo "    checkout is kept at $A_POST."
        exit 0
    fi
    if [ "$ACROSS_DONE_STATE" != b ]; then
        refuse "✗ The rollback record $ACR_RECORD is at done, but the old checkout ($A_OLD)" \
            "  is neither running at $A_ROOT nor kept by a new crossing at $A_PRE:" \
            "  ${ACROSS_DONE_ERR:-the unit is in neither state that finishes it}." \
            "  See: sudo cat $ACR_RECORD"
    fi
    A_STEP=""; A_RULE=""; A_CROSSING=""; A_ROOT=""; A_ROOTID=""; A_PRE=""; A_POST=""
    A_PREID=""; A_OLD=""; A_MERGED=""; A_DUMP=""; A_DIGEST=""; A_IMAGE=""; A_FLAG=""
    A_DBNAME=""; A_DBUSER=""; A_DBHOST=""; A_DBPORT=""; A_ENVKEEP=""
    set_project_root "$SELF_ROOT"
fi

if ! crossing_absent "$ACR_RECORD"; then
    # A run before this one left its record: it is the authority.
    if ! acr_read; then
        refuse "✗ The rollback record $ACR_RECORD cannot be used: $ACR_ERR" \
            "  See: sudo cat $ACR_RECORD"
    fi
    set_project_root "$A_ROOT"
    use_recorded_db
    case "$A_STEP" in
        stopping)
            dirs_refuse_unless stopping
            crossing_absent "$A_ENVKEEP" || refuse "✗ $A_ENVKEEP exists; the rollback keeps the old .env there."
            refuse_unless_clean
            if [ "$A_DUMP" != none ]; then
                if ! digest="$(dump_digest "$A_DUMP")" || [ "$digest" != "$A_DIGEST" ]; then
                    refuse "✗ The dump the rollback record names is not as it was: $A_DUMP ($digest)."
                fi
            fi
            docker image inspect "$A_IMAGE" >/dev/null 2>&1 \
                || refuse "✗ The old frontend image $A_IMAGE is no longer on this unit."
            if [ "$A_DUMP" != none ]; then
                stem_settings "$A_PRE" "$A_ROOT/.env" \
                    || refuse "✗ The old checkout's settings (its projects root) cannot be read."
                DUMP_FILE="$A_DUMP"; RESUME_CMD="$(across_cmd)"
                run_stem_guard
            fi
            trap on_exit EXIT
            trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
            RECORD_WRITTEN=1
            echo "→ The rollback record is at stopping: starting again from there."
            run_from stopping ;;
    esac
    # restoring, exchanging, reinstalling, starting
    dirs_refuse_unless "$A_STEP"
    if [ "$RESUME" -eq 1 ]; then
        refuse_unless_clean
    fi
    if [ "$RESUME" -ne 1 ]; then
        echo "✗ A rollback across the merge stopped part-way, so this run will not start"
        echo "  another."
        ways_out "$A_STEP"
        echo "  Nothing has been changed."
        exit 1
    fi
    trap on_exit EXIT
    trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
    RECORD_WRITTEN=1
    echo "→ Resuming at phase $A_STEP. Checking the service is stopped and the start flag set..."
    if ! backend_fully_stopped; then
        systemctl stop dtk 2>/dev/null || true
        wait_backend_stopped || { echo "✗ The backend did not stop."; exit 1; }
    fi
    if crossing_absent "$UNRESOLVED_FLAG"; then
        state_write 600 "$UNRESOLVED_FLAG" "" || { echo "✗ Could not set the start flag."; exit 1; }
    fi
    ensure_unresolved_dropin || exit 1
    if [ "$A_DUMP" != none ]; then
        echo "→ Checking that the database is the dump's ($A_DUMP)..."
        db_ready || { echo "✗ The database did not become ready."; exit 1; }
        if ! now="$(db_restore_check "$A_DUMP" "$A_DIGEST")"; then
            $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
            # Nothing was changed by this run: the record stays as it was.
            RECORD_WRITTEN=0
            echo "✗ The database is not the dump's ($now), so the rollback"
            echo "  does not go on."
            ways_out "$A_STEP"
            echo "  Nothing has been changed."
            exit 1
        fi
        $COMPOSE down --remove-orphans
        echo "  ✓ It is."
    fi
    case "$A_STEP" in
        restoring) run_from exchanging ;;
        *) run_from "$A_STEP" ;;
    esac
fi

if [ "$RESUME" -eq 1 ]; then
    refuse "✗ There is no rollback record ($ACR_RECORD): nothing to resume."
fi

case "$SELF_ROOT" in
    *.post-merge)
        refuse "✗ This script runs from $SELF_ROOT, the merged checkout a rollback kept, and" \
            "  there is no rollback record to finish." ;;
esac

if [ -e "$UNRESOLVED_FILE" ] || [ -L "$UNRESOLVED_FILE" ]; then
    refuse "✗ $UNRESOLVED_FILE exists: an ordinary update or rollback was left" \
        "  unresolved. Resolve it first (sudo $SELF_ROOT/scripts/rollback-update.sh)."
fi
if crossing_absent "$CROSS_RECORD"; then
    refuse "✗ There is no crossing record: the crossed install has completed (or this unit" \
        "  never crossed to the merged layout)." \
        "  There is no rollback across the merge after a completed crossing in this release." \
        "  Problems on the merged layout are fixed forward, with an update."
fi
rule_crossing
set_project_root "$A_ROOT"
# The database the old version will run with: what the old checkout's
# backend resolves with the merged checkout's .env, which carry_env puts in
# place, read once, here.
DB_LITERAL="$(db_literal_check "$A_PRE" "$A_ROOT/.env" 2>&1)" \
    || refuse "✗ $DB_LITERAL."
DB_SETTINGS="$(db_resolve "$A_PRE" "$A_ROOT/.env" 2>&1)" \
    || refuse "✗ The database settings the old version would run with cannot be read: $DB_SETTINGS."
read -r A_DBNAME A_DBUSER A_DBHOST A_DBPORT <<< "$DB_SETTINGS"
# Only the standard database setup (see the top): the backend's endpoint is
# then the db container this script restores and checks.
STANDARD_DB="Only the standard database setup is rolled back: DATABASE_HOST localhost or 127.0.0.1, and DATABASE_PORT the port the old checkout's Compose configuration publishes for the db container."
case "$A_DBHOST" in
    localhost|127.0.0.1) ;;
    *) refuse "✗ With the merged .env the old version's backend connects to DATABASE_HOST=$A_DBHOST" \
           "  (unset, its default is db), not to the db container's published port." "  $STANDARD_DB" ;;
esac
DB_PUBLISHED="$(db_published_port "$A_PRE" "$A_ROOT/.env")"
[ -n "$DB_PUBLISHED" ] \
    || refuse "✗ The db container's published port in the old checkout's Compose configuration" \
        "  cannot be read (docker compose config)." "  $STANDARD_DB"
if [ "$A_DBPORT" != "$DB_PUBLISHED" ]; then
    refuse "✗ With the merged .env the old version's backend uses DATABASE_PORT=$A_DBPORT, and the old" \
        "  checkout's Compose configuration publishes the db container on $DB_PUBLISHED." "  $STANDARD_DB"
fi
use_recorded_db
A_ENVKEEP="$BACKUP_DIR/env-before-rollback-$(date +%Y%m%d-%H%M%S)"
# Every path the run creates is absent now.
crossing_absent "$A_POST" \
    || refuse "✗ $A_POST exists: the merged checkout would be kept there, and a rollback" \
        "  across the merge kept one there before. Move it aside, then run this again."
crossing_absent "$A_ENVKEEP" || refuse "✗ $A_ENVKEEP exists; the rollback keeps the old .env there."
refuse_unless_clean
if [ "$A_DUMP" = none ]; then
    A_DIGEST=none
else
    A_DIGEST="$(dump_digest "$A_DUMP")" \
        || refuse "✗ The backup to restore does not verify: $A_DIGEST"
fi
if [ "$(docker image inspect --format '{{.Id}}' "$A_IMAGE" 2>/dev/null)" != "$A_IMAGE" ]; then
    refuse "✗ The old frontend image $A_IMAGE is not on this unit. Building it again" \
        "  from the old checkout runs npm and may need the network, which this script" \
        "  does not do."
fi

if [ "$A_DUMP" != none ]; then
    stem_settings "$A_PRE" "$A_ROOT/.env" \
        || refuse "✗ The old checkout's settings (its projects root) cannot be read."
    DUMP_FILE="$A_DUMP"
    RESUME_CMD="$(across_cmd)"
    run_stem_guard
fi

echo "This will:"
echo "  • stop dtk;"
if [ "$A_DUMP" = none ]; then
    echo "  • leave the database as it is (the crossed install never migrated it);"
else
    echo "  • RESTORE the database from:"
    echo "      $A_DUMP"
    echo "    ⚠  This DISCARDS anything saved since the crossing."
fi
echo "  • put the checkout from before the merge ($A_OLD) back at $A_ROOT, and keep"
echo "    the merged one ($A_MERGED) at $A_POST;"
echo "  • put back its helper and its frontend image ($A_IMAGE), and start it."
echo ""
if [ "$ASSUME_YES" -ne 1 ]; then
    if [ ! -t 0 ]; then
        refuse "✗ No terminal to confirm on, and --yes was not given."
    fi
    printf "Type 'yes' to roll back across the merge: "
    read -r answer
    [ "$answer" = yes ] || refuse "✗ Not confirmed."
fi

trap on_exit EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM
run_from stopping
