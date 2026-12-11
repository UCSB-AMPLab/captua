# shellcheck shell=bash
# Part of scripts/update.sh: the EXIT trap and its log, --resolve-forward,
# the hand-over to the new version's update.sh and its acceptance, the
# traps, the rename phase of a handed-over run, step 0a (what is running)
# and step 0b (the pull, which ends in the hand-over).
# update.sh loads it with `.` from beside itself, where these lines stand in
# the run, before the pull and the rename phase move anything. Not run on
# its own.
#
# Version: 0.5.0

# The restore's output goes to a log file first and is copied to the
# original output when it ends. A closed output (a `| tee` killed by the same
# hangup) then cannot interrupt it, and a write that failed cannot leave text
# in bash's output buffer to be flushed into the next file the trap writes,
# such as the record: both were seen when the output closed mid-restore.
TRAP_LOG=""
start_trap_log() {
    local log
    log="$BACKUP_DIR/update-failure-$(date +%Y%m%d-%H%M%S).log"
    exec 3>&1
    if [ -d "$BACKUP_DIR" ] && ( umask 077; : >> "$log" ) 2>/dev/null && exec >>"$log" 2>&1; then
        TRAP_LOG="$log"
        printf '%s\n' "→ The update failed; restoring. The output is kept in $log" >&3 2>/dev/null
        printf '%s\n' "  and shown here when the restore has finished." >&3 2>/dev/null
        # The newest few, as with the dumps.
        # shellcheck disable=SC2012
        ls -1t "$BACKUP_DIR"/update-failure-*.log 2>/dev/null | tail -n +$((KEEP_DUMPS + 1)) | while read -r old; do
            rm -f "$old"
        done
    fi
}
end_trap() {
    if [ -n "$TRAP_LOG" ]; then
        cat "$TRAP_LOG" >&3 2>/dev/null
    fi
    exit "$1"
}

# crossed_on_exit <status>: the end of a crossed install that did not
# succeed (see the rules above crossing_check). What it does is decided by
# the record's step and last-deployed-SHA as they are on disk now, never by
# what this run believes it reached. The code is never moved and the
# database never restored.
crossed_on_exit() {
    local rc="$1" step deployed svc_line flag_line="" disk_step=""
    set +e
    start_trap_log
    [ -z "$DUMP_FILE" ] || rm -f "$(partial_name "$DUMP_FILE")" 2>/dev/null
    [ -z "$RESTORE_DUMP" ] || rm -f "$(partial_name "$RESTORE_DUMP")" 2>/dev/null
    if crossing_absent "$CROSS_RECORD"; then
        step=absent
    else
        step="$(crossing_field step)"
    fi
    deployed="$(tr -d '[:space:]' < "$LAST_DEPLOYED_SHA_FILE" 2>/dev/null)"
    # A checkpointed record whose write did not return success is trusted
    # only once it is synced, with its directory; otherwise the run is
    # treated as starting.
    if [ "$step" = checkpointed ] && [ "$CHECKPOINT_WRITE_OK" -ne 1 ] && ! state_sync "$CROSS_RECORD"; then
        echo "  ⚠ The crossing record reads checkpointed, but it could not be made durable;"
        echo "    the run is treated as starting."
        disk_step="$step"
        step=starting
    fi
    if { [ "$step" = checkpointed ] || [ "$step" = absent ]; } && [ "$deployed" = "$CROSS_TARGET" ]; then
        echo ""
        echo "✗ The install ended after $CROSS_TARGET was started, answered /health and was"
        echo "  recorded in $LAST_DEPLOYED_SHA_FILE. It is left running."
        if [ "$step" = checkpointed ]; then
            echo "  The crossing record ($CROSS_RECORD) is kept at step checkpointed: the next"
            echo "  run of this script removes it:"
            echo "      sudo $SCRIPT_DIR/update.sh"
        fi
        echo "  The previous checkout, before the merge, is kept at $CROSS_PRE_DIR."
        echo ""
        end_trap "$rc"
    fi
    echo ""
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "  INSTALL OF THE CROSSED CHECKOUT FAILED (step: $step)"
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo ""
    systemctl stop captua 2>/dev/null
    if wait_backend_stopped; then
        $COMPOSE down --remove-orphans >/dev/null 2>&1
        svc_line="STOPPED, with no backend process left running"
    else
        svc_line="asked to stop, but the backend was still running after 60s (systemctl status captua)"
    fi
    # The flag again, once: a failure is reported, not retried.
    if crossing_absent "$UNRESOLVED_FLAG"; then
        if ( mkdir -p "$UNRESOLVED_FLAG_DIR" && chmod 0700 "$UNRESOLVED_FLAG_DIR" \
                && state_write 600 "$UNRESOLVED_FLAG" "" ) 2>/dev/null && ensure_unresolved_dropin 2>/dev/null; then
            flag_line="set again ($UNRESOLVED_FLAG)"
        else
            flag_line="⚠ Could not set the start flag $UNRESOLVED_FLAG again: captua is NOT kept from starting on a reboot"
        fi
    else
        flag_line="kept from starting by $UNRESOLVED_FLAG"
    fi
    echo "  State of the unit:"
    echo "    • code: $CROSS_TARGET, the crossing's target, not moved (there is no"
    echo "      earlier commit in this layout to return to)"
    echo "    • captua service: $svc_line; $flag_line"
    echo "    • crossing record: $CROSS_RECORD, at step ${disk_step:-$step}"
    case "$step" in
        crossed|installing)
            echo "    • database: not migrated by this run"
            echo ""
            echo "  The next run installs again, from the start, with new backups:"
            echo "      sudo $SCRIPT_DIR/update.sh" ;;
        *)
            echo "    • database: NOT restored. The migration had begun, and the new version"
            echo "      may have been started and saved data."
            echo "    • backup taken with the backend stopped, before the migration:"
            echo "      $(crossing_field dump | grep . || echo '(not recorded)')"
            echo ""
            echo "  The next run refuses until this is resolved: restore that backup by hand"
            echo "  (the database only), or roll back across the merge to the previous"
            echo "  checkout:"
            echo "      sudo $SCRIPT_DIR/rollback-across-merge.sh" ;;
    esac
    echo "  The previous checkout, before the merge, is kept at $CROSS_PRE_DIR."
    echo ""
    show_update_page_if_unresolved
    end_trap "$rc"
}

on_exit() {
    local rc=$?
    trap '' HUP INT TERM PIPE
    if [ "$UPDATE_OK" -eq 1 ]; then
        return 0
    fi
    if [ "$CROSSED" -eq 1 ]; then
        crossed_on_exit "$rc"
    fi
    # A refusal of the rename phase with its record past the service row
    # changes nothing and puts nothing back: the record says where the next
    # run starts.
    if [ "$RENAME_REFUSED" -eq 1 ] && rename_present "$RENAME_RECORD" && rename_past_service; then
        rename_refused_on_exit "$rc"
    fi
    # The service row done, nothing after it: the previous version is started
    # again as it ran, from its own code (rename_abandon_on_exit).
    if rename_present "$RENAME_RECORD" && ! rename_past_service && [ "$(rename_row_state service)" != pending ]; then
        rename_abandon_on_exit "$rc"
    fi
    if [ "$RENAME_CHANGED" -eq 1 ] || [ "$RENAME_BEGUN" -eq 1 ] || [ "$RENAMED" -eq 1 ]; then
        renamed_on_exit "$rc"
    fi
    # Every step below handles its own failures; one failing must not abort
    # the rest of the restore.
    set +e
    # A refusal before anything changed has nothing to restore, and is not
    # announced as a restore.
    if [ "$SERVICE_STOPPED" -eq 1 ] || [ "$RESTORE_ARMED" -eq 1 ] || [ "$STACK_TOUCHED" -eq 1 ]; then
        start_trap_log
    fi
    if [ "$SERVICE_STOPPED" -eq 1 ]; then
        restore_after_stop
        show_update_page_if_unresolved
        end_trap "$rc"
    fi
    if [ "$RESTORE_ARMED" -eq 1 ]; then
        restore_before_stop
    fi
    if [ "$STACK_TOUCHED" -eq 1 ]; then
        report_touched_abort
    else
        # Pre-stop failure with container state untouched: clean up only what
        # this script itself created.
        if [ -n "$DUMP_FILE" ] && [ "$BACKUP_VERIFIED" -eq 0 ]; then
            # An unverified dump never had a selectable name; its partial
            # file goes.
            rm -f "$(partial_name "$DUMP_FILE")"
        fi
        echo ""
        echo "✗ Update aborted before the running service was touched."
        if [ "$RESTORE_ARMED" -ne 1 ]; then
            echo "  The appliance is still serving the current version."
            if [ "$TREE_TOUCHED" -eq 1 ]; then
                echo ""
                echo "  One thing DID change: this unit's local modifications were set"
                echo "  aside before the failure. They are saved in:"
                echo "    $MODS_DIR"
            else
                echo "  Nothing changed."
            fi
            echo ""
        fi
    fi
    if [ "$RESTORE_ARMED" -eq 1 ]; then
        print_restore_summary
        echo ""
        if [ "$CODE_RESTORED" -ne 1 ]; then
            echo "  ✗ The checkout is NOT on the version that is running. The service"
            echo "    was not restarted, so it still serves what it loaded at its last"
            echo "    start, but its next restart would start the code checked out"
            echo "    now, against a database this update did not migrate."
            echo "    To move the code back by hand:"
            echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT checkout -B <branch> ${RESTORE_SHA:-<previous commit>}"
        elif backend_healthy; then
            echo "  ✓ The service was not restarted and is still serving the previous"
            echo "    version ($RESTORE_SHA): it is active and the backend answers /health."
        else
            echo "  ⚠ The checkout is back on the previous version ($RESTORE_SHA), but"
            echo "    the service is not answering /health. It was not stopped by this"
            echo "    update; it may already have been down. Check:"
            echo "      systemctl status $SERVING_UNIT;  journalctl -u $SERVING_UNIT -n 50"
        fi
        echo ""
    fi
    rename_journal_advice
    end_trap "$rc"
}
# The kiosk's Chromium runs in the tty1 login session, which restarting captua
# does not reach, and keeps the address start-kiosk.sh gave it at launch.
# Ending cage makes getty log in again and relaunch it from the start-kiosk.sh
# now on disk: from 0.1.0 that opens http://localhost through nginx, since
# the frontend container on :3000 has no /api. Only CAPTUA_USER's cage: on a
# unit as shipped that is pi, the user the tty1 autologin runs the kiosk as
# (install-kiosk-service.sh). A unit with no kiosk has no cage to end.
relaunch_kiosk() {  # relaunch_kiosk <which address, for the message>
    if pkill -u "$CAPTUA_USER" -x cage 2>/dev/null; then
        echo "→ Relaunched the kiosk on $1."
    fi
}

# ---------------------------------------------------------------------------
# --resolve-forward: accept the version a started-then-failed update left in
# place, instead of rolling back. Nothing is changed until everything checks:
#   • HEAD is exactly the record's failed commit and no tracked file is
#     modified (a different commit would need its
#     own update, with its own backup and migration);
#   • the database's alembic_version equals the migration head of the backend
#     checked out, read with only the db container running, as in step 7.
# Then last-deployed-SHA names that commit, so the next update restores to it
# and not to the version before, the record is removed, and the unit is
# started and checked against /health: it was left stopped, and resolving
# forward is the decision to run this version. The kiosk is relaunched, as
# after an update.
# ---------------------------------------------------------------------------
resolve_forward() {
    local want now db_rev heads i
    want="$(record_field failed-commit)"
    now="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null)"
    echo "→ Resolving forward to the failed update's version: ${want:-(not recorded)}"
    if [ -z "$want" ] || [ "$now" != "$want" ]; then
        echo "✗ The checkout is on ${now:-(unreadable)}, not on the recorded version"
        echo "  ${want:-(none recorded)}. Check that version out, then run this again."
        return 1
    fi
    if ! tracked_files_modified; then
        echo "✗ The checkout has modified tracked files. Resolve them first:"
        echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT status"
        return 1
    fi
    if ! backend_fully_stopped; then
        echo "✗ captua or a backend process is running. Stop it first: sudo systemctl stop captua"
        return 1
    fi
    heads="$(cd "$PROJECT_ROOT/backend" && run_as_user "$PIXI_BIN" run alembic heads 2>/dev/null \
        | awk '/\(head\)/ {print $1}' | sort | tr '\n' ' ' | sed 's/ *$//')"
    if [ -z "$heads" ]; then
        echo "✗ Could not read the backend's migration head (pixi run alembic heads)."
        return 1
    fi
    $COMPOSE up -d db >/dev/null 2>&1 || { echo "✗ Could not start the db container."; return 1; }
    for i in $(seq 1 30); do
        $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d "$DATABASE_NAME" >/dev/null 2>&1 && break
        [ "$i" -lt 30 ] || { echo "✗ The database did not become ready."; $COMPOSE down --remove-orphans >/dev/null 2>&1; return 1; }
        sleep 2
    done
    db_rev="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -Atc 'SELECT version_num FROM alembic_version' 2>/dev/null \
        | sort | tr '\n' ' ' | sed 's/ *$//')"
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
    echo "  Database revision: ${db_rev:-(unreadable)}; backend head: $heads"
    if [ -z "$db_rev" ] || [ "$db_rev" != "$heads" ]; then
        echo "✗ The database is not at the migration head of the checked-out backend,"
        echo "  so this version cannot be accepted as deployed. Nothing was changed."
        echo "  The record stays; the rollback is: $(record_field rollback-command)"
        return 1
    fi
    if ! state_write 644 "$LAST_DEPLOYED_SHA_FILE" "$want"$'\n'; then
        echo "✗ Could not write $LAST_DEPLOYED_SHA_FILE. Nothing else was changed."
        return 1
    fi
    clear_unresolved_marker
    if [ -e "$UNRESOLVED_FLAG" ]; then
        echo "✗ $UNRESOLVED_FLAG could not be removed; captua cannot start while it exists."
        return 1
    fi
    echo "  ✓ Recorded $want as the deployed version; $UNRESOLVED_FILE removed."
    if [ "$RESOLVE_NO_START" -eq 1 ]; then
        # No container serves this version's frontend yet, so there is no
        # image to record against it.
        rm -f "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null || true
        echo "  --no-start: the unit is left stopped. Deploy the fixed version with an"
        echo "  ordinary update now:"
        echo "      sudo $SCRIPT_DIR/update.sh"
        end_update_page
        return 0
    fi
    echo "→ Starting the service..."
    end_update_page
    systemctl start captua 2>/dev/null || true
    echo "  Waiting up to ${HEALTH_TIMEOUT}s for the backend to answer /health..."
    local healthy=0 img
    wait_for_health "$HEALTH_TIMEOUT" && healthy=1
    # Healthy or not: the kiosk waits for nginx itself, and the one running
    # still has the address of the version before the failed update.
    relaunch_kiosk "this version's address"
    # As the success path does: the image serving now, recorded against this
    # commit, so a later rollback to it can put that image back. No record
    # rather than a wrong one when it cannot be read.
    img="$(frontend_image_id || true)"
    if [ -n "$img" ] && state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $want"$'\n'"image: $img"$'\n' 2>/dev/null; then
        echo "  Frontend image recorded for $want: $img"
    else
        state_remove "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null || rm -f "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null || true
        echo "  ⚠ The running frontend image could not be read; no frontend record kept."
    fi
    if [ "$healthy" -eq 1 ]; then
        echo "  ✓ The appliance is online on $want: the backend answers /health."
        return 0
    fi
    echo "  ✗ The service did not answer /health within ${HEALTH_TIMEOUT}s. The code"
    echo "    and the database agree and are recorded as deployed, so update.sh"
    echo "    can be run again once the cause is found: journalctl -u captua -n 50"
    return 1
}
if [ "$RESOLVE_FORWARD" -eq 1 ] && [ "$HANDOVER_IN" -ne 1 ]; then
    if resolve_forward; then exit 0; else exit 1; fi
fi

# ---------------------------------------------------------------------------
# The hand-over (NEH-337). Right after the fast-forward (step 0b), before any
# build, backup or migration, hand_over replaces this process with the new
# checkout's scripts/update.sh (exec), given the operator's arguments and,
# in the environment, the marker CAPTUA_UPDATE_HANDOVER=<HANDOVER_VERSION>
# with the fields below: what only this run knows.
#   _PID       this process; exec keeps it
#   _ROOT      the checkout
#   _FROM      the commit checked out before the pull
#   _TO        the commit the pull fast-forwarded to
#   _RESTORE_SHA, _RESTORE_SOURCE
#              the version a failure puts back, and where it came from (0a)
#   _PREV_STATE, _PREV_SHA
#              the last-deployed-SHA record as 0a read it
#   _LOCK      held, or none when flock is not installed
#   _FRONTEND_IMAGE, _FRONTEND_SAVED, _FRONTEND_TAG
#              the frontend image's name, the image running, and the
#              pre-update tag 0a kept it under
#   _TREE_TOUCHED, _MODS_DIR
#              whether 0b set local modifications aside, and where
# The update lock is held through descriptor 9, which exec keeps open (see
# handover_lock_check). The EXIT trap does not run on exec: this script's
# trap is responsible up to the exec, and the new script's from its own
# `trap on_exit EXIT`, after which handover_accept arms the restore before
# it checks anything. A failure in the new script then restores as a failure
# after the pull does here. An exec that fails returns (execfail), and the
# run ends through this script's trap.
# Between the exec and the new script's `trap on_exit EXIT` no trap is set.
# That window holds only the new script's argument parse, the lock check
# (handover_lock_check), the .env read, function definitions and the skipped
# checks; nothing in it changes the unit. A signal there, or a new file bash
# cannot read, ends the run with no restore and leaves: the checkout on the
# new commit, the previous version serving what it loaded at its last start,
# nothing built, installed, stopped or migrated, and last-deployed-SHA,
# pre-update-SHA and the dumps as they were before the run. The lock goes
# with the process. The next run's checks are the recovery: an ordinary
# update takes its restore target from last-deployed-SHA (0a), not from
# HEAD, so it records the previous version as the one to put back,
# fast-forwards from where the checkout is, hands over again and installs
# the new commit as any update does; a failure in it restores the previous
# version.
# The new script is handed the run only when it carries this script's
# support line (see the header); otherwise this script carries on.
# ---------------------------------------------------------------------------
hand_over() {
    local new="$SCRIPT_DIR/update.sh" to
    if [ ! -f "$new" ] || [ ! -r "$new" ] \
            || ! grep -qxF "# captua-update-handover: $HANDOVER_VERSION" "$new" 2>/dev/null; then
        echo "  The new version's update.sh does not take over a run (it is from before"
        echo "  the hand-over), so this one carries on."
        echo ""
        return 0
    fi
    to="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"
    export CAPTUA_UPDATE_HANDOVER="$HANDOVER_VERSION" \
        CAPTUA_UPDATE_HANDOVER_PID="$$" \
        CAPTUA_UPDATE_HANDOVER_ROOT="$PROJECT_ROOT" \
        CAPTUA_UPDATE_HANDOVER_FROM="$PRE_HEAD" \
        CAPTUA_UPDATE_HANDOVER_TO="$to" \
        CAPTUA_UPDATE_HANDOVER_RESTORE_SHA="$RESTORE_SHA" \
        CAPTUA_UPDATE_HANDOVER_RESTORE_SOURCE="$RESTORE_SHA_SOURCE" \
        CAPTUA_UPDATE_HANDOVER_PREV_STATE="$PREV_RECORD_STATE" \
        CAPTUA_UPDATE_HANDOVER_PREV_SHA="$PREV_DEPLOYED_SHA" \
        CAPTUA_UPDATE_HANDOVER_LOCK="$UPDATE_LOCK" \
        CAPTUA_UPDATE_HANDOVER_FRONTEND_IMAGE="$FRONTEND_IMAGE" \
        CAPTUA_UPDATE_HANDOVER_FRONTEND_SAVED="$SAVED_FRONTEND_IMAGE" \
        CAPTUA_UPDATE_HANDOVER_FRONTEND_TAG="$SAVED_FRONTEND_TAG" \
        CAPTUA_UPDATE_HANDOVER_TREE_TOUCHED="$TREE_TOUCHED" \
        CAPTUA_UPDATE_HANDOVER_MODS_DIR="$MODS_DIR"
    echo "→ Handing over to the new version's update.sh, which runs the rest of this"
    echo "  update. The checkout is now at ${to:-(unknown)}."
    echo ""
    shopt -s execfail
    exec "$BASH" "$new" "${ORIG_ARGS[@]}"
    echo "✗ Could not start the new version's update.sh ($new)."
    exit 1   # EXIT trap: puts the code back
}

# full_sha <value>: <value> is a full commit id.
full_sha() {
    printf '%s\n' "$1" | grep -Eqx '[0-9a-f]{40}|[0-9a-f]{64}'
}

# handover_accept: in a handed-over run, take over what the previous
# update.sh knew (hand_over), or refuse a hand-over this script does not
# understand. The restore is armed first, from the restore target alone, so
# that a refusal puts the code back as a failure after the pull does: the
# code has moved, and nothing has been built yet.
handover_accept() {
    local why="" head
    RESTORE_ARMED=1
    RESTORE_SHA=""
    if full_sha "${CAPTUA_UPDATE_HANDOVER_RESTORE_SHA:-}"; then
        RESTORE_SHA="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse --verify --quiet "$CAPTUA_UPDATE_HANDOVER_RESTORE_SHA^{commit}" 2>/dev/null || true)"
    fi
    RESTORE_SHA_SOURCE="${CAPTUA_UPDATE_HANDOVER_RESTORE_SOURCE:-}"
    PRE_HEAD="${CAPTUA_UPDATE_HANDOVER_FROM:-}"
    PREV_RECORD_STATE="${CAPTUA_UPDATE_HANDOVER_PREV_STATE:-}"
    PREV_DEPLOYED_SHA="${CAPTUA_UPDATE_HANDOVER_PREV_SHA:-}"
    FRONTEND_IMAGE="${CAPTUA_UPDATE_HANDOVER_FRONTEND_IMAGE:-}"
    SAVED_FRONTEND_IMAGE="${CAPTUA_UPDATE_HANDOVER_FRONTEND_SAVED:-}"
    SAVED_FRONTEND_TAG="${CAPTUA_UPDATE_HANDOVER_FRONTEND_TAG:-}"
    MODS_DIR="${CAPTUA_UPDATE_HANDOVER_MODS_DIR:-}"
    case "${CAPTUA_UPDATE_HANDOVER_TREE_TOUCHED:-}" in
        0) TREE_TOUCHED=0 ;;
        *) TREE_TOUCHED=1 ;;
    esac
    head="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"
    if [ "$CAPTUA_UPDATE_HANDOVER" != "$HANDOVER_VERSION" ]; then
        why="its marker version is '$CAPTUA_UPDATE_HANDOVER', and this one understands $HANDOVER_VERSION"
    elif [ "${CAPTUA_UPDATE_HANDOVER_ROOT:-}" != "$PROJECT_ROOT" ]; then
        why="it was for ${CAPTUA_UPDATE_HANDOVER_ROOT:-(no checkout)}, and this checkout is $PROJECT_ROOT"
    elif [ -z "$RESTORE_SHA" ]; then
        why="its restore target '${CAPTUA_UPDATE_HANDOVER_RESTORE_SHA:-}' is not a commit in this checkout"
    elif ! full_sha "$PRE_HEAD" || ! full_sha "${CAPTUA_UPDATE_HANDOVER_TO:-}"; then
        why="the commits before and after the pull ('$PRE_HEAD', '${CAPTUA_UPDATE_HANDOVER_TO:-}') are not commit ids"
    elif [ "$head" != "$CAPTUA_UPDATE_HANDOVER_TO" ]; then
        why="the checkout is at ${head:-(unreadable)}, and the pull left it at $CAPTUA_UPDATE_HANDOVER_TO"
    elif { [ "$DO_PULL" -ne 1 ] && [ "$RENAME_REEXEC_IN" -ne 1 ]; } || [ "$RESOLVE_FORWARD" -eq 1 ]; then
        why="its arguments (${ORIG_ARGS[*]}) are not those of an update that pulls"
    else
        case "$PREV_RECORD_STATE" in
            absent|unreadable|empty|present) ;;
            *) why="it does not say what the last-deployed-SHA record held" ;;
        esac
    fi
    # Not passed on to what this script runs.
    unset "${!CAPTUA_UPDATE_HANDOVER@}"
    if [ -n "$why" ]; then
        echo "✗ The hand-over from the previous version's update.sh is not one this"
        echo "  update.sh understands: $why."
        echo "  Putting the code back..."
        exit 1   # EXIT trap: restores, as after the pull
    fi
    if [ "$RENAME_REEXEC_IN" -eq 1 ]; then
        echo "→ The update goes on from $PROJECT_ROOT."
    else
        echo "→ The new version's update.sh has taken over this update. The previous"
        echo "  version, $RESTORE_SHA, is still running."
    fi
    echo ""
}

trap on_exit EXIT
# A signal must end the run as a failure, never as a success: the EXIT trap
# then restores. on_exit itself ignores them, so a SIGHUP in the middle of a
# restore (a closed SSH session) cannot cut it short.
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
# A closed output (a `| tee` killed by the same hangup) must not kill the run
# by SIGPIPE: a write then fails instead, set -e ends the run, and on_exit
# restores, logging to a file.
trap '' PIPE

if [ "$HANDOVER_IN" -eq 1 ]; then
    handover_accept
fi

# record_frontend_image: the running frontend image, kept under a
# pre-update tag. A run that renames does it after the phase.
record_frontend_image() {
    FRONTEND_IMAGE="$(frontend_image_name || true)"
    SAVED_FRONTEND_IMAGE="$(frontend_image_id || true)"
    if [ -z "$SAVED_FRONTEND_IMAGE" ] && [ -n "$FRONTEND_IMAGE" ]; then
        SAVED_FRONTEND_IMAGE="$(docker image inspect --format '{{.Id}}' "$FRONTEND_IMAGE" 2>/dev/null || true)"
    fi
    if [ -n "$SAVED_FRONTEND_IMAGE" ] && [ -n "$FRONTEND_IMAGE" ]; then
        # The repository part of the name: no digest, and no tag after the last
        # slash (a registry host may carry a port).
        FRONTEND_REPO="${FRONTEND_IMAGE%%@*}"
        case "${FRONTEND_REPO##*/}" in
            *:*) FRONTEND_REPO="${FRONTEND_REPO%:*}" ;;
        esac
        SAVED_FRONTEND_TAG="$FRONTEND_REPO:pre-update-${RUN_TS:-$(date +%Y%m%d-%H%M%S)}"
        if docker tag "$SAVED_FRONTEND_IMAGE" "$SAVED_FRONTEND_TAG" >/dev/null 2>&1; then
            # The newest few, as with the dumps.
            docker image ls "$FRONTEND_REPO" --format '{{.Tag}}' 2>/dev/null \
                | grep '^pre-update-' | sort -r | tail -n +$((KEEP_DUMPS + 1)) \
                | while read -r old_tag; do
                    docker image rm "$FRONTEND_REPO:$old_tag" >/dev/null 2>&1 || true
                done
        else
            SAVED_FRONTEND_TAG=""
        fi
    fi

    echo "→ Recorded what is running, to put back if the update fails:"
    if [ "$CROSSED" -eq 1 ]; then
        echo "    code:     (a crossed install: a failure leaves the checkout on $PRE_HEAD)"
    else
        echo "    code:     ${RESTORE_SHA:-(unknown — a failure will leave the checkout where it is)}"
    fi
    if [ -n "$SAVED_FRONTEND_TAG" ]; then
        echo "    frontend: $SAVED_FRONTEND_IMAGE (kept as $SAVED_FRONTEND_TAG)"
    elif [ -n "$SAVED_FRONTEND_IMAGE" ]; then
        echo "    frontend: $SAVED_FRONTEND_IMAGE (could not be tagged; it may be pruned)"
    else
        echo "    frontend: (unknown)"
    fi
    if [ -z "$SAVED_FRONTEND_TAG" ]; then
        echo ""
        echo "  ⚠⚠ THE FRONTEND IMAGE COULD NOT BE KEPT: $( [ -z "$FRONTEND_IMAGE" ] && echo "Compose did not give its name" || echo "no image for $FRONTEND_IMAGE could be found or tagged")."
        echo "     If this update fails after the rebuild, the frontend will NOT be put"
        echo "     back, and the restored version will run with the new build's frontend."
    fi
    echo ""
}

# The rename phase starts only once the checkout is at the commit this run
# installs, with no tracked file modified; everything before it runs on the
# names the unit has. So: in a handed-over run, right after the hand-over (the
# previous update.sh saved and reset local modifications and fast-forwarded
# before it). In a direct pull run, after 0b's save-and-reset and its
# fast-forward: the hand-over there execs the fetched update.sh, which runs
# the phase as a handed-over run; only a fetched script that takes no
# hand-over leaves it to this one. In a --no-pull run, after 0a, which
# refuses a modified tracked file. A run that renames records the frontend
# image after the phase, under its new name (0a leaves it).
if [ "$RENAME_NEEDED" -eq 1 ] && [ "$HANDOVER_IN" -eq 1 ]; then
    rename_phase
    rename_handover_values
    [ -n "$SAVED_FRONTEND_IMAGE" ] || record_frontend_image
fi
rename_direct_phase() {
    [ "$RENAME_NEEDED" -eq 1 ] && [ "$HANDOVER_IN" -ne 1 ] || return 0
    rename_phase
    record_frontend_image
}

if [ -n "$FAIL_AT" ] && [ "$HANDOVER_IN" -ne 1 ]; then
    echo "⚠ CAPTUA_UPDATE_FAIL_AT=$FAIL_AT is set: this run will fail on purpose (test only)."
    echo ""
fi

# ---------------------------------------------------------------------------
# 0a. Record what is running, before anything changes, so that a failure
#     later can put it back (the EXIT trap above).
#
#     The version to return to is the last successfully deployed commit
#     (last-deployed-SHA, which only a successful update or a rollback
#     writes), not HEAD: with --no-pull, or after an earlier failed update,
#     HEAD can already be newer code than the processes running. The checkout's
#     own HEAD is the fallback when there is no usable record.
#
#     The frontend image is the running container's, or the tag's when no
#     container runs, kept under a pre-update-<timestamp> tag so that the
#     rebuild in step 3 cannot leave it untagged and prunable.
# ---------------------------------------------------------------------------
# A handed-over run took all of this over from the previous update.sh
# (handover_accept), which recorded it before the pull.
if [ "$HANDOVER_IN" -ne 1 ]; then
    RUN_TS="$(date +%Y%m%d-%H%M%S)"
    PRE_HEAD="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"

    # A file that cannot be read is not a file that is not there.
    # PREV_RECORD_STATE carries which it was, so that the messages here and in
    # step 2 can say which.
    # Before the rename phase the record is under its old name.
    PREV_RECORD_FILE="$LAST_DEPLOYED_SHA_FILE"
    if [ "$RENAME_NEEDED" -eq 1 ] && rename_absent "$PREV_RECORD_FILE" \
            && rename_present "$(rename_old_path "$PREV_RECORD_FILE")"; then
        PREV_RECORD_FILE="$(rename_old_path "$PREV_RECORD_FILE")"
    fi
    PREV_DEPLOYED_SHA=""
    if [ ! -e "$PREV_RECORD_FILE" ]; then
        PREV_RECORD_STATE=absent
    elif ! PREV_DEPLOYED_SHA="$(cat "$PREV_RECORD_FILE" 2>/dev/null)"; then
        PREV_RECORD_STATE=unreadable
        PREV_DEPLOYED_SHA=""
    elif [ -z "$PREV_DEPLOYED_SHA" ]; then
        PREV_RECORD_STATE=empty
    else
        PREV_RECORD_STATE=present
    fi

    if [ "$PREV_RECORD_STATE" = present ] \
            && RESOLVED="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse --verify --quiet "$PREV_DEPLOYED_SHA^{commit}" 2>/dev/null)" \
            && [ -n "$RESOLVED" ]; then
        RESTORE_SHA="$RESOLVED"
        RESTORE_SHA_SOURCE="the last deployed version"
    elif [ -n "$PRE_HEAD" ] && [ "$DO_PULL" -eq 1 ]; then
        # On the pull path HEAD is still what was checked out before this run. On
        # --no-pull it is already the new code, so it is never a restore target:
        # with no usable record there is none, and a failure leaves the checkout.
        RESTORE_SHA="$PRE_HEAD"
        RESTORE_SHA_SOURCE="the commit checked out before this update; there was no usable record of the last deployed version"
    fi

    # A crossed install has no version to return to in this layout: a failure
    # leaves the code where the crossing put it (see crossed_on_exit), and there
    # is no pull.
    if [ "$CROSSED" -eq 1 ]; then
        RESTORE_SHA=""
        RESTORE_SHA_SOURCE=""
        DO_PULL=0
    fi

    # Without a version to return to, a failure after the stop could be put back
    # by nothing, and the unit would be left in a state no script can resolve.
    # Refused here, before anything has changed.
    if [ -z "$RESTORE_SHA" ] && [ "$CROSSED" -ne 1 ]; then
        echo "✗ There is no record of which version this unit is running, so a failed"
        echo "  update could not be undone. Nothing has been changed."
        case "$PREV_RECORD_STATE" in
            present) echo "  $PREV_RECORD_FILE names '$PREV_DEPLOYED_SHA', which is not a commit in this checkout." ;;
            *) echo "  $PREV_RECORD_FILE is $PREV_RECORD_STATE." ;;
        esac
        if [ "$DO_PULL" -eq 0 ]; then
            echo "  With --no-pull the checkout is already the new code, so it cannot stand"
            echo "  in for that record. Write the commit this unit runs (the one checked"
            echo "  out before the new code was put in place) into the record, then run"
            echo "  this again:"
            echo "      echo <commit> | sudo tee $PREV_RECORD_FILE"
        fi
        exit 1
    fi

    # --no-pull installs whatever is checked out, which this script did not put
    # there: the pull path fast-forwards to the remote and sets local changes
    # aside (0b), but here nothing vouches for the checkout. So it is checked as
    # it is, before anything changes, and refused if it is not exactly a commit
    # that descends from the deployed one:
    #   • no tracked file is modified or staged (tracked_files_modified), and
    #     none is marked assume-unchanged or skip-worktree
    #     (flagged_index_entries), so the commit installed is the commit that
    #     will be recorded as deployed;
    #   • last-deployed-SHA is HEAD or an ancestor of it. Going back to an older
    #     version is a rollback: rollback-update.sh restores the database the
    #     older code expects, which an update cannot. Nothing here consults the
    #     remote: --no-pull is for units without a network.
    # An unresolved record (a failed update, kept or resolved by --resolve-forward)
    # is refused earlier, before this point; a commit kept as a failed-update/
    # branch can be checked out and installed again, since it descends from the
    # deployed one.
    if [ "$DO_PULL" -eq 0 ]; then
        NOPULL_RC=0
        NOPULL_FLAGGED="$(flagged_index_entries)" || NOPULL_RC=$?
        if [ "$NOPULL_RC" -ne 0 ] || [ -n "$NOPULL_FLAGGED" ]; then
            echo "✗ --no-pull: tracked files are marked assume-unchanged or skip-worktree"
            echo "  (or the index could not be read), so git does not report changes to"
            echo "  them, and installing the checkout could deploy modified code as the"
            echo "  commit recorded as deployed. Nothing has been changed."
            if [ -n "$NOPULL_FLAGGED" ]; then
                echo "  The files (a lowercase tag is assume-unchanged, S is skip-worktree):"
                printf '%s\n' "$NOPULL_FLAGGED" | sed 's/^/      /'
            fi
            echo "  Clear the flag on each file, look at what git then reports, and run"
            echo "  this again:"
            echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT update-index --no-assume-unchanged --no-skip-worktree <file>"
            echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT status --short"
            exit 1
        fi
        NOPULL_RC=0
        tracked_files_modified || NOPULL_RC=$?
        if [ "$NOPULL_RC" -ne 0 ]; then
            echo "✗ --no-pull: the checkout has modified tracked files (changed or staged),"
            echo "  or this could not be read."
            echo "  Installing them would deploy code that is not the commit recorded as"
            echo "  deployed. Nothing has been changed. To see them:"
            echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT status --short"
            echo "  Copy aside anything worth keeping, commit it, or discard it, then run"
            echo "  this again. To discard every local change to tracked files:"
            echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT reset --hard HEAD"
            exit 1
        fi
        # RESTORE_SHA is the deployed commit here: --no-pull takes no other target.
        # A crossed install has none; the crossing checked its HEAD.
        NOPULL_RC=0
        [ "$CROSSED" -eq 1 ] || run_as_repo_owner git -C "$PROJECT_ROOT" merge-base --is-ancestor "$RESTORE_SHA" "$PRE_HEAD" 2>/dev/null || NOPULL_RC=$?
        if [ "$NOPULL_RC" -ne 0 ]; then
            if [ "$NOPULL_RC" -eq 1 ]; then
                echo "✗ --no-pull: the code checked out ($PRE_HEAD) does not descend from the version"
                echo "  this unit last deployed ($RESTORE_SHA)."
            else
                echo "✗ --no-pull: could not check whether the code checked out ($PRE_HEAD)"
                echo "  descends from the version this unit last deployed ($RESTORE_SHA)."
            fi
            echo "  It would be an older or an unrelated version, installed over a database"
            echo "  migrated for $RESTORE_SHA. Nothing has been changed."
            echo "  Going back to an earlier version is rollback-update.sh's job: it returns"
            echo "  the code and restores the database that version expects:"
            echo "      sudo $SCRIPT_DIR/rollback-update.sh"
            echo "  To install a newer version instead, check out a commit that contains"
            echo "  $RESTORE_SHA and run this again."
            exit 1
        fi
    fi

    [ "$RENAME_NEEDED" -eq 1 ] || record_frontend_image
fi

# ---------------------------------------------------------------------------
# 0b. Fetch the new code (NEH-270).
#
#     The script pulls, not the operator. On a unit that has been fixed by
#     hand in the field, a plain `git pull` aborts — "Your local changes to
#     the following files would be overwritten by merge" — then tells the
#     operator to "commit or stash", which is not an instruction an archive
#     can act on. Pulling here handles the dirty-tree case once, in the open,
#     and the same way whether a person or NEH-186's admin-triggered update
#     started this.
#
#     Local modifications are COPIED ASIDE, never discarded unseen: every
#     modified tracked file is saved under
#     /var/lib/captua/local-mods-<timestamp>/checkout/ with a patch that
#     reproduces the whole set. Untracked files are left where they are.
#     On an appliance an unknown file may be the only copy of something, so
#     this script never deletes one — a pull that an untracked file would
#     block is reported, not forced.
#
#     Runs before anything is built or stopped, so any failure here leaves
#     the unit serving the current version (the EXIT trap's "nothing
#     changed" branch).
# ---------------------------------------------------------------------------
# A handed-over run does not fetch or pull: the previous update.sh did.
if [ "$DO_PULL" -eq 1 ] && [ "$HANDOVER_IN" -ne 1 ]; then
    echo "→ Fetching the new code..."

    # A detached HEAD has no branch to pull into. A rollback-update.sh older
    # than NEH-273 leaves a rolled-back unit detached.
    PULL_BRANCH="$(run_as_repo_owner git -C "$PROJECT_ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
    if [ -z "$PULL_BRANCH" ]; then
        echo "✗ This repository is not on a branch, so there is nothing to pull into."
        echo "  A rollback on an older unit leaves it this way. To recover:"
        echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT checkout dev"
        echo "  then run this script again."
        exit 1
    fi
    PULL_UPSTREAM="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || true)"
    if [ -z "$PULL_UPSTREAM" ]; then
        echo "✗ Branch '$PULL_BRANCH' is not tracking a remote branch, so there is"
        echo "  nothing to pull from. Set one, e.g.:"
        echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT branch --set-upstream-to=origin/$PULL_BRANCH"
        echo "  or run with --no-pull to update to what is already checked out."
        exit 1
    fi
    echo "  Branch: $PULL_BRANCH → $PULL_UPSTREAM"

    # Network first, working tree afterwards. Everything up to the merge is
    # read-only, so an unreachable remote or a diverged history aborts with
    # the unit exactly as it was — local modifications included. Discarding
    # work and THEN discovering there is no network would be the wrong order.
    if run_as_repo_owner git -C "$PROJECT_ROOT" fetch origin; then
        RENAME_FETCHED=1
    else
        echo ""
        echo "✗ Could not reach the remote to fetch. If this unit is offline,"
        echo "  copy the new code into place and re-run with --no-pull."
        exit 1
    fi
    if ! run_as_repo_owner git -C "$PROJECT_ROOT" merge-base --is-ancestor HEAD "$PULL_UPSTREAM"; then
        echo ""
        echo "✗ '$PULL_BRANCH' cannot be fast-forwarded to $PULL_UPSTREAM: this unit"
        echo "  has commits of its own that the remote does not. Someone has to"
        echo "  decide what to keep — this script will not merge or discard"
        echo "  committed work. Nothing has been changed."
        exit 1
    fi

    # Modified tracked files.
    #
    # Captured by assignment, never inside `[ -n "$(...)" ]`. A git failure
    # there yields empty stdout, reads as "clean", and set -e does not fire on
    # a substitution inside a test — verified with a diff exiting 128. A
    # repository we cannot interrogate must abort, not be reset unsaved.
    LOCAL_DIRTY="$(run_as_repo_owner git -C "$PROJECT_ROOT" diff HEAD --name-only)"

    if [ -n "$LOCAL_DIRTY" ]; then
        # Under the state directory's name as it is now: the old one until
        # the rename phase moves it (rename_handover_values follows it).
        MODS_DIR="$STATE_DIR"
        if rename_absent "$MODS_DIR" && rename_present "$(rename_old_path "$MODS_DIR")"; then
            MODS_DIR="$(rename_old_path "$MODS_DIR")"
        fi
        MODS_DIR="$MODS_DIR/local-mods-$(date +%Y%m%d-%H%M%S)"
        echo ""
        echo "  ⚠ This unit has locally modified files. Saving them to:"
        echo "      $MODS_DIR"
        mkdir -p "$MODS_DIR"

        # save_local_mods <dest>: a copy of each modified file under its own
        # path, plus one patch that reproduces the set. Either alone recovers the work; together
        # they also show what it was applied to.
        #
        # Deliberately strict — no `|| true` anywhere in here. If a diff
        # cannot be read or a copy cannot be written, this fails while the
        # working tree is still intact, and the reset below never runs. A
        # failure to save must not be followed by a discard.
        save_local_mods() {
            local dir="$PROJECT_ROOT" dest="$1" f
            mkdir -p "$dest"
            # --binary so a changed binary file's bytes survive in the patch
            # as well as in the copy below.
            run_as_repo_owner git -C "$dir" diff HEAD --binary > "$dest/local.patch"
            # -z into a file, because a NUL-delimited list cannot be held in a
            # shell variable and `--name-only` alone returns non-ASCII paths
            # git-quoted ("caf\303\251.txt"), which no file test then matches
            # — the file would be silently skipped and then reset away.
            # Redirecting to a file keeps the git call's own exit status under
            # set -e, unlike a pipe.
            run_as_repo_owner git -C "$dir" diff HEAD --name-only -z > "$dest/.names"
            while IFS= read -r -d "" f; do
                [ -n "$f" ] || continue
                if [ -e "$dir/$f" ] && [ ! -f "$dir/$f" ]; then
                    # The tracked path has been replaced by a directory (or
                    # something else). `reset --hard` would delete whatever is
                    # inside it to restore the tracked file, and there is no
                    # copy to make — so refuse. Verified: a tracked file
                    # replaced by a directory holding an untracked file loses
                    # that file to the reset.
                    echo ""
                    echo "✗ '$f' is tracked as a file but is now something else"
                    echo "  on this unit. Restoring the tracked file would delete"
                    echo "  whatever is there, and this script does not delete what it"
                    echo "  cannot save. Move it aside by hand, then run this again."
                    rm -f "$dest/.names"
                    return 1
                fi
                # A locally DELETED tracked file has nothing to copy; the
                # patch above still records the deletion.
                [ -f "$dir/$f" ] || continue
                install -D "$dir/$f" "$dest/files/$f"
                echo "      $f"
            done < "$dest/.names"
            rm -f "$dest/.names"
        }

        save_local_mods "$MODS_DIR/checkout"

        # Now discard them, so the unit ends up running the commit it says it
        # is running. Only tracked files are touched: untracked files are left
        # alone, because on an appliance an unknown file may be the only copy
        # of something and this script will not delete one.
        # Set BEFORE the reset: a reset that fails part-way may already have
        # discarded modifications, and the trap must not then print "nothing
        # changed" (NEH-215).
        TREE_TOUCHED=1
        run_as_repo_owner git -C "$PROJECT_ROOT" reset --hard HEAD >/dev/null
        echo "  ✓ Saved and reset. To see what was set aside:"
        echo "      ls -R $MODS_DIR"
    fi

    echo ""
    # From here the checkout may stop matching what is running: a failure
    # anywhere below puts it back (0a, and the EXIT trap).
    RESTORE_ARMED=1
    if ! run_as_repo_owner git -C "$PROJECT_ROOT" merge --ff-only "$PULL_UPSTREAM"; then
        echo ""
        echo "✗ Fast-forward to $PULL_UPSTREAM failed. The usual cause left at this"
        echo "  point is an untracked file on the unit that the update would"
        echo "  overwrite — git names it above. Move it aside by hand; this"
        echo "  script will not delete a file it did not put there."
        exit 1
    fi
    echo ""
    fail_point fetched
    hand_over
fi
