# shellcheck shell=bash
# Part of scripts/update.sh: the state of the run, and the restore after a
# failure: the code, the frontend image, the pixi environment, the
# database, the kept rollback copy, the update page, the
# unresolved-deployment record and the checks of the teardown.
# update.sh loads it with `.` from beside itself, where these lines stand in
# the run, before the pull and the rename phase move anything. Not run on
# its own.
#
# Version: 0.5.0

#    checkout, frontend image and pixi environment are put back under the
#    version still running. After, the stopped unit also gets its database
#    back from this run's dump if a migration began, and is started on the
#    previous version and checked against /health. The restarted NEW version
#    is never what the trap brings up: after a failed migration it refuses an
#    unmigrated schema and loops under Restart=on-failure.
# ---------------------------------------------------------------------------
SERVICE_STOPPED=0
UPDATE_OK=0
DB_STARTED_BY_US=0
# Set when step 0b discarded local modifications after saving them. The abort
# message must not then say "nothing changed" — same standard as NEH-215.
TREE_TOUCHED=0
MODS_DIR=""
# Set the moment anything changes container state before the service stop —
# the abort message must never claim "nothing changed" after that (NEH-215).
STACK_TOUCHED=0
DUMP_FILE=""
BACKUP_VERIFIED=0

# What this run has changed, so a failure undoes exactly that (see 0a).
# RESTORE_ARMED: the checkout may no longer be the version that is running —
# set just before the fast-forward, and before the build on --no-pull.
RESTORE_ARMED=0
BUILD_STARTED=0
PIXI_INSTALL_STARTED=0
MIGRATION_STARTED=0
# The dump a failed update restores (step 7, backend stopped), and whether the
# new version has served since step 8 started it.
RESTORE_DUMP=""
RESTORE_DUMP_VERIFIED=0
RESTORE_DB_NOT_DROPPED_WHY=""
NEW_STARTED_AT=""
NEW_SERVED=0
MIGRATED_REVISION=""
# Filled in by step 0a.
RESTORE_SHA=""
RESTORE_SHA_SOURCE=""
SAVED_FRONTEND_IMAGE=""
SAVED_FRONTEND_TAG=""
FRONTEND_IMAGE=""
NEW_LOCK_DIGEST=""
# What the restore did and did not do, printed together at the end.
RESTORED_LINES=""
NOT_RESTORED_LINES=""
CODE_RESTORED=0
ROLLBACK_CMD="sudo $SCRIPT_DIR/rollback-update.sh"

note_restored()    { RESTORED_LINES="${RESTORED_LINES}    • $1"$'\n'; }
note_not_restored() { NOT_RESTORED_LINES="${NOT_RESTORED_LINES}    • $1"$'\n'; }

# Test only (see the header): fail here when CAPTUA_UPDATE_FAIL_AT names this point.
fail_point() {
    if [ "$FAIL_AT" = "$1" ]; then
        echo "✗ CAPTUA_UPDATE_FAIL_AT=$1: failing here on purpose (test only)."
        exit 1
    fi
}

file_digest() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" 2>/dev/null | cut -d' ' -f1
    else
        shasum -a 256 "$1" 2>/dev/null | cut -d' ' -f1
    fi
}

# lock_digest_at <commit>: digest of backend/pixi.lock in that commit's tree;
# empty when the commit or the file cannot be read.
lock_digest_at() {
    [ -n "$1" ] || return 1
    run_as_repo_owner git -C "$PROJECT_ROOT" cat-file -e "$1:backend/pixi.lock" 2>/dev/null || return 1
    if command -v sha256sum >/dev/null 2>&1; then
        run_as_repo_owner git -C "$PROJECT_ROOT" show "$1:backend/pixi.lock" 2>/dev/null | sha256sum | cut -d' ' -f1
    else
        run_as_repo_owner git -C "$PROJECT_ROOT" show "$1:backend/pixi.lock" 2>/dev/null | shasum -a 256 | cut -d' ' -f1
    fi
}

# The name Compose tags the frontend build with. The frontend service has no
# image: key, so the name is implicit (<project>-frontend), and not every
# Compose version reports an implicit name from `config --images`: the bench
# unit's v5.3.1 does. Asked three ways, in order: `config --images frontend`;
# the image reference the running frontend container was created from
# (.Config.Image, which Compose sets to that same name); and <project>-frontend
# from the project name Compose itself resolved (`config`'s name: line, already
# normalised from COMPOSE_PROJECT_NAME or the directory). Empty if none answers.
frontend_image_name() {
    local name cid project
    name="$($COMPOSE config --images frontend 2>/dev/null | head -n 1)"
    if [ -z "$name" ]; then
        cid="$($COMPOSE ps -q frontend 2>/dev/null | head -n 1)"
        [ -n "$cid" ] && name="$(docker container inspect --format '{{.Config.Image}}' "$cid" 2>/dev/null)"
    fi
    case "$name" in sha256:*) name="" ;; esac
    if [ -z "$name" ]; then
        project="$($COMPOSE config 2>/dev/null | sed -n 's/^name: *//p' | head -n 1)"
        [ -n "$project" ] && name="$project-frontend"
    fi
    printf '%s' "$name"
}


# wait_for_health [timeout-seconds]: poll backend_healthy until it holds or
# the timeout passes.
wait_for_health() {
    local timeout="${1:-$HEALTH_TIMEOUT}" start now
    start="$(date +%s)"
    while :; do
        if backend_healthy; then
            return 0
        fi
        now="$(date +%s)"
        if [ $((now - start)) -ge "$timeout" ]; then
            return 1
        fi
        sleep "$HEALTH_POLL"
    done
}

# flagged_index_entries: print "<tag> <path>" for every index entry marked
# assume-unchanged (a lowercase tag in `git ls-files -v`) or skip-worktree
# (S). Exit 2 when the listing failed. git does not report changes to such an
# entry, so tracked_files_modified cannot see them; rollback-update.sh
# refuses the same flags in its own preflight.
flagged_index_entries() {
    local all
    # git's output is held first, so a failed listing is not read as empty.
    all="$(run_as_repo_owner git -C "$PROJECT_ROOT" ls-files -v 2>/dev/null)" || return 2
    printf '%s\n' "$all" | grep '^[a-zS] '
    return 0
}

# Tracked files modified in the checkout? 0 clean, 1 modified, anything else
# a read that failed (treated as modified). A modified file is someone's
# work, and the restore will not discard it. The same refusal
# rollback-update.sh makes.
tracked_files_modified() {
    local rc=0
    # Working tree against HEAD, then the index against HEAD: `diff HEAD`
    # alone misses a change that is staged and then undone in the file.
    run_as_repo_owner git -C "$PROJECT_ROOT" diff HEAD --quiet 2>/dev/null || rc=$?
    [ "$rc" -eq 0 ] || return "$rc"
    run_as_repo_owner git -C "$PROJECT_ROOT" diff --cached HEAD --quiet 2>/dev/null || rc=$?
    return "$rc"
}

# Return the checkout to RESTORE_SHA by the mechanism rollback-update.sh
# uses (step 3 there): git as the checkout's owner, `checkout
# --no-overwrite-ignore -B <branch>` so the branch moves and HEAD stays
# attached, then HEAD and the tracked files verified rather than inferred
# from exit statuses. That script's functions are written against its own globals
# and it runs from a copy of itself outside the checkout, so they are not
# sourced from here.
restore_code() {
    local now branch rc keep
    if [ -z "$RESTORE_SHA" ]; then
        note_not_restored "code: there is no record of the version that was running, so the checkout was left where it is"
        return 1
    fi
    now="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null)"
    if [ -z "$now" ]; then
        note_not_restored "code: git could not read the checkout at $PROJECT_ROOT"
        return 1
    fi
    rc=0
    tracked_files_modified || rc=$?
    if [ "$rc" -ne 0 ]; then
        note_not_restored "code: the checkout has modified tracked files (or could not be read), and this script does not discard them; it is still on $now"
        return 1
    fi
    if [ "$now" = "$RESTORE_SHA" ]; then
        CODE_RESTORED=1
        note_restored "code: still on $RESTORE_SHA; the update had not moved it"
        return 0
    fi
    if [ "$now" != "$RESTORE_SHA" ]; then
        # The commit being left must stay reachable by name. On the pull path
        # it is the remote's; on --no-pull it may exist only here.
        if [ -z "$(run_as_repo_owner git -C "$PROJECT_ROOT" branch -r --contains "$now" 2>/dev/null)" ]; then
            keep="failed-update/$(date +%Y%m%d-%H%M%S)"
            if run_as_repo_owner git -C "$PROJECT_ROOT" branch "$keep" "$now" 2>/dev/null; then
                echo "  The new version $now is kept as branch '$keep'."
            else
                echo "  ⚠ Could not keep $now as a branch; note it down."
            fi
        fi
        branch="$(run_as_repo_owner git -C "$PROJECT_ROOT" symbolic-ref --quiet --short HEAD 2>/dev/null || true)"
        if [ -n "$branch" ]; then
            run_as_repo_owner git -C "$PROJECT_ROOT" checkout --quiet --no-overwrite-ignore -B "$branch" "$RESTORE_SHA" || {
                note_not_restored "code: the checkout to $RESTORE_SHA failed (git says why above)"
                return 1
            }
        else
            run_as_repo_owner git -C "$PROJECT_ROOT" checkout --quiet --no-overwrite-ignore "$RESTORE_SHA" || {
                note_not_restored "code: the checkout to $RESTORE_SHA failed (git says why above)"
                return 1
            }
        fi
    fi
    now="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null)"
    if [ "$now" != "$RESTORE_SHA" ]; then
        note_not_restored "code: HEAD is at '${now:-unreadable}', not at $RESTORE_SHA"
        return 1
    fi
    rc=0
    tracked_files_modified || rc=$?
    if [ "$rc" -ne 0 ]; then
        note_not_restored "code: on $RESTORE_SHA, but the tracked files are not that commit's (or could not be read)"
        return 1
    fi
    CODE_RESTORED=1
    note_restored "code: $RESTORE_SHA ($RESTORE_SHA_SOURCE)"
    return 0
}

# Point the compose image name back at the image saved in 0a.
restore_frontend_image() {
    [ "$BUILD_STARTED" -eq 1 ] || return 0
    if [ -z "$SAVED_FRONTEND_IMAGE" ] || [ -z "$FRONTEND_IMAGE" ]; then
        note_not_restored "frontend image: no image was recorded before the rebuild, so '${FRONTEND_IMAGE:-the frontend image}' may be the new build. To rebuild it for the restored code: $COMPOSE build frontend (needs the npm registry)"
        return 1
    fi
    if docker tag "$SAVED_FRONTEND_IMAGE" "$FRONTEND_IMAGE" >/dev/null 2>&1; then
        note_restored "frontend image: $FRONTEND_IMAGE is $SAVED_FRONTEND_IMAGE again (also tagged $SAVED_FRONTEND_TAG)"
        return 0
    fi
    note_not_restored "frontend image: could not retag $SAVED_FRONTEND_IMAGE as $FRONTEND_IMAGE. By hand: docker tag ${SAVED_FRONTEND_TAG:-$SAVED_FRONTEND_IMAGE} $FRONTEND_IMAGE"
    return 1
}

# Reinstall the pixi environment for the restored lock, if this run
# reinstalled it for a different one.
restore_pixi() {
    local now_lock
    [ "$PIXI_INSTALL_STARTED" -eq 1 ] || return 0
    if [ "$CODE_RESTORED" -ne 1 ]; then
        note_not_restored "pixi environment: left as this update installed it, because the code was not restored"
        return 1
    fi
    now_lock="$(file_digest "$PROJECT_ROOT/backend/pixi.lock" || true)"
    if [ -n "$now_lock" ] && [ "$now_lock" = "$NEW_LOCK_DIGEST" ]; then
        note_restored "pixi environment: backend/pixi.lock is the same in both versions, so the environment already matches"
        return 0
    fi
    echo "→ Reinstalling the pixi environment for the restored backend/pixi.lock..."
    if ( cd "$PROJECT_ROOT/backend" && run_as_user "$PIXI_BIN" install --locked ); then
        note_restored "pixi environment: reinstalled for the restored backend/pixi.lock"
        return 0
    fi
    echo ""
    echo "  ⚠⚠ THE PIXI ENVIRONMENT COULD NOT BE REINSTALLED FOR THE RESTORED LOCK."
    echo "     backend/pixi.lock changed in this update, and putting the old"
    echo "     environment back needs the conda registry unless every package is"
    echo "     still in pixi's cache. If this unit is offline, that is why. Until it"
    echo "     is reinstalled the backend may not start."
    echo ""
    note_not_restored "pixi environment: reinstall for the restored lock FAILED (offline?). With internet: cd $PROJECT_ROOT/backend && sudo -u $CAPTUA_USER $PIXI_BIN install --locked"
    return 1
}

# Restore the dump taken in step 7 with the backend stopped (RESTORE_DUMP),
# never step 5's trial dump, as rollback-update.sh step 4 does: db container up,
# other sessions ended, the database dropped and recreated, the dump loaded
# with ON_ERROR_STOP, the container stopped again.
restore_database() {
    local i
    [ -n "$RESTORE_DUMP" ] && [ "$RESTORE_DUMP_VERIFIED" -eq 1 ] || return 1
    echo "→ Restoring the database from $RESTORE_DUMP ..."
    $COMPOSE up -d db || return 1
    for i in $(seq 1 30); do
        if $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d "$DATABASE_NAME" >/dev/null 2>&1; then
            break
        fi
        [ "$i" -lt 30 ] || return 1
        sleep 2
    done
    # Nothing may write between here and the end of the load: a backend found
    # now is refused, with nothing dropped.
    if ! backend_fully_stopped; then
        echo "  ✗ A backend is running; the database was NOT dropped."
        RESTORE_DB_NOT_DROPPED_WHY="a backend was running"
        return 1
    fi
    # The record goes down before the irreversible step, so that a run killed
    # in the middle of it (a signal, a power cut) still leaves one.
    write_unresolved_marker restore-failed || {
        echo "  ✗ Could not write $UNRESOLVED_FILE with its start flag and drop-in;"
        echo "    the database was NOT dropped."
        RESTORE_DB_NOT_DROPPED_WHY="the start guard (flag or drop-in) could not be put in place"
        return 1
    }
    $COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -v ON_ERROR_STOP=1 \
        -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DATABASE_NAME' AND pid <> pg_backend_pid();" \
        >/dev/null || return 1
    $COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -v ON_ERROR_STOP=1 \
        -c "DROP DATABASE IF EXISTS \"$DATABASE_NAME\";" \
        -c "CREATE DATABASE \"$DATABASE_NAME\" OWNER \"$DATABASE_USER\";" \
        >/dev/null || return 1
    ( set -o pipefail
      gunzip -c "$RESTORE_DUMP" | $COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -v ON_ERROR_STOP=1 >/dev/null ) || return 1
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
    # Verified loaded, with the code already back (restore_code ran first):
    # code and database agree again.
    clear_unresolved_marker
    return 0
}

# kept_copy_write <entry>: <entry> to ROLLBACK_SCRIPT_COPY, with the scripts
# it sources beside it, from SCRIPT_DIR. Every file is copied to <name>.tmp
# beside its destination first (a .tmp left by an earlier run is replaced);
# only when all of them are there are they renamed into place, each file
# before the one that loads it and the entry last. A copy that fails, a
# directory in the way of a .tmp, or a failed chmod removes the .tmp files
# and leaves the scripts already there as they were. Non-zero on any failure.
kept_copy_write() {
    local dir f i ok=1
    local -a src=() dst=()
    dir="$(dirname "$ROLLBACK_SCRIPT_COPY")"
    for f in captua-names.sh captua-rename-rows.sh captua-rename.sh \
            rollback-update-setup.sh rollback-update-checks.sh rollback-update-move.sh; do
        src+=("$SCRIPT_DIR/$f"); dst+=("$dir/$f")
    done
    src+=("$1"); dst+=("$ROLLBACK_SCRIPT_COPY")
    for i in "${!src[@]}"; do
        rm -f "${dst[$i]}.tmp" 2>/dev/null || true
        if [ -d "${dst[$i]}.tmp" ] || ! cp "${src[$i]}" "${dst[$i]}.tmp" 2>/dev/null; then
            ok=0; break
        fi
    done
    [ "$ok" -eq 0 ] || chmod 755 "$ROLLBACK_SCRIPT_COPY.tmp" 2>/dev/null || ok=0
    if [ "$ok" -eq 1 ]; then
        for i in "${!src[@]}"; do
            mv -f "${dst[$i]}.tmp" "${dst[$i]}" 2>/dev/null || { ok=0; break; }
        done
    fi
    [ "$ok" -eq 1 ] && return 0
    for i in "${!dst[@]}"; do
        [ -d "${dst[$i]}.tmp" ] || rm -f "${dst[$i]}.tmp" 2>/dev/null || true
    done
    return 1
}

# A copy of rollback-update.sh outside the checkout, taken while scripts/ is
# still the new version's: the manual command printed on a failed restore has
# to name a script the restore cannot have replaced. Same path, and written
# the same way (kept_copy_write), as rollback-update.sh's own copy.
keep_rollback_copy() {
    if kept_copy_write "$SCRIPT_DIR/rollback-update.sh"; then
        ROLLBACK_CMD="sudo $ROLLBACK_SCRIPT_COPY --project-root=$PROJECT_ROOT --yes $RESTORE_DUMP"
    else
        ROLLBACK_CMD="sudo $SCRIPT_DIR/rollback-update.sh --yes $RESTORE_DUMP"
    fi
}

print_restore_summary() {
    echo ""
    if [ -n "$RESTORED_LINES" ]; then
        echo "  Restored to the previous version:"
        printf '%s' "$RESTORED_LINES"
    fi
    if [ -n "$NOT_RESTORED_LINES" ]; then
        echo "  NOT restored:"
        printf '%s' "$NOT_RESTORED_LINES"
    fi
    if [ "$PIXI_INSTALL_STARTED" -eq 1 ] || [ "$BUILD_STARTED" -eq 1 ]; then
        echo "  Not undone: the CHDK USB rule and the rclone install (steps 4b and 4c)"
        echo "  if they ran; both leave the running service alone."
    fi
    if [ -n "$MODS_DIR" ]; then
        echo "  Not put back: the local modifications set aside before the update,"
        echo "  saved in $MODS_DIR"
    fi
}

# Is the new backend fully stopped? The unit inactive or failed with no main
# process, and no uvicorn left for it (stop.sh, the unit's ExecStop, finds the
# backend by "uvicorn app.main:app" and SIGTERMs it, then SIGKILLs it after
# 2s). The bracket keeps pgrep from matching a command line that merely
# contains the pattern.
backend_fully_stopped() {
    local state pid
    state="$(systemctl show captua -p ActiveState --value 2>/dev/null)"
    case "$state" in inactive|failed) ;; *) return 1 ;; esac
    pid="$(systemctl show captua -p MainPID --value 2>/dev/null)"
    [ -z "$pid" ] || [ "$pid" = 0 ] || return 1
    ! pgrep -f '[u]vicorn app[.]main:app' >/dev/null 2>&1
}

wait_backend_stopped() {
    local i
    for i in $(seq 1 30); do
        backend_fully_stopped && return 0
        sleep 2
    done
    return 1
}

# The drop-in that keeps captua from starting while the flag exists. Written
# idempotently, root's, with a daemon-reload only when it changed.
ensure_unresolved_dropin() {
    local want
    want="$(printf '%s\n' \
        "# Written by scripts/update.sh. While $UNRESOLVED_FLAG exists an update" \
        "# was left unresolved (see $UNRESOLVED_FILE) and captua must not start." \
        "[Unit]" \
        "ConditionPathExists=!$UNRESOLVED_FLAG")"
    if [ "$(cat "$UNRESOLVED_DROPIN" 2>/dev/null)" != "$want" ]; then
        mkdir -p "$(dirname "$UNRESOLVED_DROPIN")" \
            && printf '%s\n' "$want" > "$UNRESOLVED_DROPIN.tmp" \
            && mv -f "$UNRESOLVED_DROPIN.tmp" "$UNRESOLVED_DROPIN" || return 1
    fi
    # Always: a drop-in already on disk but never loaded does nothing.
    systemctl daemon-reload
}

clear_unresolved_marker() {
    rm -f "$UNRESOLVED_FILE" "$UNRESOLVED_FLAG" 2>/dev/null || true
}

# The update page (scripts/update-page), served on port 80 by
# captua-system-helper while update.sh has the stack down. This script owns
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

# write_unresolved_marker [started-failed|restore-failed|restore-refused|migrated-not-restored]
# Record the unresolved state (see UNRESOLVED_FILE): root's alone, 0600 from
# the start, written durably (state_write).
# The record, the flag and the drop-in, in that order of importance: the
# record is what update.sh refuses on, the flag what keeps captua from starting.
# Returns non-zero unless all three are in place, so a caller about to
# migrate or DROP refuses to without the start guard. The record is written
# even when the flag or the drop-in fails: it is what update.sh refuses on.
write_unresolved_marker() {
    local kind="${1:-started-failed}" head guard_ok=1 body
    head="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
    if ! ( mkdir -p "$UNRESOLVED_FLAG_DIR" && chmod 0700 "$UNRESOLVED_FLAG_DIR" \
            && state_write 600 "$UNRESOLVED_FLAG" "" ) 2>/dev/null; then
        echo "  ⚠ Could not create $UNRESOLVED_FLAG: captua is NOT kept from starting."
        guard_ok=0
    fi
    if ! ensure_unresolved_dropin 2>/dev/null; then
        echo "  ⚠ Could not install $UNRESOLVED_DROPIN: captua is NOT kept from starting."
        guard_ok=0
    fi
    body="$(
        echo "kind: $kind"
        echo "code-commit: $head"
        if [ "$kind" = restore-failed ] || [ "$kind" = restore-refused ]; then
            echo "dump-to-restore: $RESTORE_DUMP"
            [ -z "$RESTORE_DB_NOT_DROPPED_WHY" ] || echo "refused-because: $RESTORE_DB_NOT_DROPPED_WHY"
        else
            echo "failed-commit: $CURRENT_SHA"
            # The commit a failure restores to and pre-update-SHA names,
            # so the rollback accepts the record.
            echo "restore-target: $RESTORE_SHA"
            echo "migrated-revision: ${MIGRATED_REVISION:-(unknown)}"
        fi
        echo "dump: $RESTORE_DUMP"
        echo "rollback-command: $ROLLBACK_CMD"
        echo "recorded-at: $(date +%Y-%m-%dT%H:%M:%S%z)"
    )"
    if state_write 600 "$UNRESOLVED_FILE" "$body"$'\n' 2>/dev/null; then
        # An explicit status: this runs inside the EXIT trap, where bash 5 gives a
        # `return` with no argument the status from before the trap (the failed
        # update's), not the status of the line above it.
        [ "$guard_ok" -eq 1 ] && return 0
        return 1
    fi
    return 1
}

# The code was restored to the previous version, and with it that version's
# scripts/update.sh. One older than the record does not know it, so it would
# not refuse: say so, loudly, where the record is written.
warn_if_restored_update_ignores_record() {
    grep -q 'unresolved-deployment' "$PROJECT_ROOT/scripts/update.sh" 2>/dev/null && return 0
    echo ""
    echo "  ⚠⚠⚠ DO NOT RUN scripts/update.sh ON THIS UNIT UNTIL THE ROLLBACK HAS SUCCEEDED."
    echo "      The code is back on $(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || echo 'the previous version'),"
    echo "      whose update.sh predates the unresolved-deployment record: it will NOT"
    echo "      refuse, and would update over the broken database. The only way"
    echo "      forward is the rollback command above."
    echo ""
}

# The new version was started in step 8 and the update then failed. From its
# start it could take writes, and nothing on the unit can prove it did not: a
# handler commits before it responds, uvicorn logs the request only on the
# response, and stop.sh kills the backend 2s after asking it to stop. So the
# database is never restored automatically from here, and the code is not
# moved back either, because the old code cannot run over the migrated
# database. The caller stops the new version, fully, and leaves the unit
# stopped; this reports that state and writes the record.
report_started_failure() {
    echo ""
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "  UPDATE FAILED after the new version was started"
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo ""
    if [ "$NEW_SERVED" -eq 1 ]; then
        echo "  The new version ($CURRENT_SHA) answered /health, and the update"
        echo "  failed after that."
    else
        echo "  The new version ($CURRENT_SHA) did not become healthy: the backend"
        echo "  did not answer /health."
    fi
    echo ""
    echo "  State of the unit:"
    if [ "$1" = stopped ]; then
        echo "    • captua service: STOPPED, with no backend process left running"
    else
        echo "    • captua service: asked to stop, but the backend was still running after"
        echo "      60s. Check: systemctl status captua"
    fi
    echo "    • code: the new version, $CURRENT_SHA (not moved back: the previous"
    echo "      code cannot run over the migrated database)"
    echo "    • database: migrated for the new version, NOT restored. The new"
    echo "      version was running and may have saved data that a restore would"
    echo "      discard, so this script does not restore it on its own."
    echo ""
    echo "  To return to the previous version, code and database, run:"
    echo "      $ROLLBACK_CMD"
    echo "  ⚠ That restores $RESTORE_DUMP,"
    echo "    taken with the backend stopped before the migration, and DISCARDS"
    echo "    everything written since, which may include writes the new version"
    echo "    accepted before it failed."
    if write_unresolved_marker; then
        echo "  Until this is resolved, update.sh refuses to run; the record is"
        echo "  $UNRESOLVED_FILE, and the rollback removes it when it succeeds."
    else
        echo "  ⚠ Could not write $UNRESOLVED_FILE. Do NOT run update.sh again"
        echo "    before the rollback: it would treat the previous version as current."
    fi
    echo ""
}

# The failure came after the service was stopped. Put the previous version
# back, component by component, and start it only when the code is back and,
# if a migration began, the database too: starting the new code after a failed
# migration is what left units looping on a backend that refuses an unmigrated
# schema while this script said they were online. Only for a failure before
# step 8 started the new version; after that, see report_started_failure.
restore_after_stop() {
    local db_ok=1
    if [ -n "$RESTORE_DUMP" ] && [ "$RESTORE_DUMP_VERIFIED" -eq 0 ]; then
        rm -f "$(partial_name "$RESTORE_DUMP")"
    fi
    if [ -n "$NEW_STARTED_AT" ]; then
        keep_rollback_copy
        systemctl stop captua 2>/dev/null || true
        if wait_backend_stopped; then
            $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
            report_started_failure stopped
        else
            report_started_failure running
        fi
        return 0
    fi
    echo ""
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "  UPDATE FAILED — restoring the previous version"
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo ""
    [ "$MIGRATION_STARTED" -eq 1 ] && keep_rollback_copy
    # Make sure nothing is up before anything moves under it. The unit is
    # stopped already; this also takes down any container still running.
    # --remove-orphans: containers from services dropped between releases must
    # go too, or they keep an endpoint on the project network and wedge the
    # restart (NEH-214).
    systemctl stop captua 2>/dev/null || true
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true

    if ! restore_code; then
        print_restore_summary
        echo ""
        echo "  ✗ The appliance has NOT been started: the code is not back on the"
        echo "    previous version, and starting what is checked out would run the"
        echo "    new version."
        if [ "$MIGRATION_STARTED" -eq 1 ]; then
            echo "    The database may be partly or fully migrated and has NOT been"
            echo "    restored. This run's backup is $RESTORE_DUMP. Once the reason the"
            echo "    code could not move is cleared, this restores code and database:"
            echo "      $ROLLBACK_CMD"
            if write_unresolved_marker migrated-not-restored; then
                echo "    Until then update.sh refuses to run; the record is"
                echo "    $UNRESOLVED_FILE."
            else
                echo "  ⚠ Could not write $UNRESOLVED_FILE. Do NOT run update.sh again"
                echo "    before the rollback."
            fi
            # The checkout may already be back on the previous commit, with
            # the failure after the move: then its update.sh is what is on
            # disk now.
            if [ "$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null)" != "$CURRENT_SHA" ]; then
                warn_if_restored_update_ignores_record
            fi
        else
            echo "    The database was not changed by this update. To move the code"
            echo "    back by hand, then start the unit:"
            echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT checkout -B <branch> ${RESTORE_SHA:-<previous commit>}"
            echo "      sudo systemctl start captua"
        fi
        echo ""
        return 0
    fi
    if ! restore_frontend_image; then
        # The previous version will start with whatever the tag holds now, not
        # with the image last-deployed-frontend names for it; that record must
        # not then claim to describe what is serving.
        rm -f "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null || true
        note_not_restored "frontend record: $LAST_DEPLOYED_FRONTEND_FILE removed, because the image that will serve is not the one it names"
    fi
    restore_pixi || true
    if [ "$MIGRATION_STARTED" -eq 1 ]; then
        if restore_database; then
            note_restored "database: restored from this run's backup $RESTORE_DUMP (taken with the backend stopped, before the migration)"
        else
            db_ok=0
            $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
            if [ -n "$RESTORE_DB_NOT_DROPPED_WHY" ]; then
                note_not_restored "database: NOT restored, because $RESTORE_DB_NOT_DROPPED_WHY; nothing was dropped, and the database is as the migration left it"
            else
                note_not_restored "database: the restore from $RESTORE_DUMP FAILED; the database may be partly migrated or partly restored"
            fi
        fi
    else
        note_restored "database: untouched (the failure came before any migration ran)"
    fi

    if [ "$db_ok" -ne 1 ]; then
        print_restore_summary
        echo ""
        echo "  ✗ The appliance has NOT been started: the database is not in a known"
        echo "    state. The backup is intact. To restore code and database by hand:"
        echo "      $ROLLBACK_CMD"
        if write_unresolved_marker "$( [ -n "$RESTORE_DB_NOT_DROPPED_WHY" ] && echo restore-refused || echo restore-failed )"; then
            echo "  Until that succeeds, update.sh refuses to run; the record is"
            echo "  $UNRESOLVED_FILE, and the rollback removes it."
        else
            echo "  ⚠ Could not write $UNRESOLVED_FILE. Do NOT run update.sh again"
            echo "    before the rollback."
        fi
        warn_if_restored_update_ignores_record
        echo ""
        return 0
    fi

    if [ -e "$UNRESOLVED_FLAG" ]; then
        print_restore_summary
        echo ""
        echo "  ✗ The previous version was NOT started: $UNRESOLVED_FLAG exists,"
        echo "    and while it does systemd does not start captua. ${UNRESOLVED_KIND:+(record: $UNRESOLVED_KIND)}"
        echo "    Check $UNRESOLVED_FILE before removing it."
        echo ""
        return 0
    fi
    echo "→ Starting the previous version..."
    end_update_page
    systemctl start captua 2>/dev/null || true
    echo "  Waiting up to ${HEALTH_TIMEOUT}s for the backend to answer /health..."
    if wait_for_health "$HEALTH_TIMEOUT"; then
        print_restore_summary
        echo ""
        echo "  ✓ The appliance is back online on the previous version"
        echo "    ($RESTORE_SHA): the service is active and the backend answers /health."
    else
        print_restore_summary
        echo ""
        echo "  ✗ The previous version did NOT come back up: the backend did not"
        echo "    answer /health within ${HEALTH_TIMEOUT}s."
        echo "    Check logs:  journalctl -u captua -n 50"
        if [ "$MIGRATION_STARTED" -eq 1 ]; then
            echo "    This run's backup is $RESTORE_DUMP. To restore code and database again:"
            echo "      $ROLLBACK_CMD"
        fi
    fi
    echo ""
}

# The failure came before the service was stopped, after the code moved. The
# previous version is still running from what it loaded at its last start;
# put the checkout, image and environment back under it, so that its next
# restart starts the same version against the same, unmigrated database.
restore_before_stop() {
    echo ""
    echo "→ Update failed before the service was stopped. Putting back what it"
    echo "  had changed, under the version that is still running..."
    if restore_code; then
        restore_frontend_image || true
        restore_pixi || true
    else
        if [ "$BUILD_STARTED" -eq 1 ]; then
            note_not_restored "frontend image: left as rebuilt, because the code was not restored (saved as ${SAVED_FRONTEND_TAG:-nothing})"
        fi
        if [ "$PIXI_INSTALL_STARTED" -eq 1 ]; then
            note_not_restored "pixi environment: left as this update installed it, because the code was not restored"
        fi
    fi
    note_restored "database: untouched (the service was never stopped and no migration ran)"
}

# Positive listen check on the db's published port (127.0.0.1:5432,
# docker-compose.yml). The container-internal healthcheck can pass while the
# port is dead on the host — the Rionegro 2026-08-03 failure mode. grep
# without -q reads to EOF, so the pipeline status is grep's own.
db_port_listening() {
    ss -ltn 2>/dev/null | grep -E '[:.]5432[[:space:]]' >/dev/null
}

# The abort happened after container state had already been changed (the db
# was started for the backup) but before the service was stopped. Undo what
# is safe to undo, then report the REAL state of the unit. Never print
# "nothing changed" from here: Rionegro got exactly that message on
# 2026-08-03 while its database sat stopped and detached from the network.
report_touched_abort() {
    if [ -n "$DUMP_FILE" ] && [ "$BACKUP_VERIFIED" -eq 0 ]; then
        rm -f "$(partial_name "$DUMP_FILE")"
    fi
    local svc_active=0
    if systemctl is-active --quiet captua 2>/dev/null; then
        svc_active=1
    fi
    if [ "$DB_STARTED_BY_US" -eq 1 ] && [ "$svc_active" -eq 0 ]; then
        # We started db and the service is down: stopping db returns the unit
        # to its pre-update state. When the service IS active, db stays up —
        # the backend needs it, and it can only have been down before because
        # the unit was already degraded.
        $COMPOSE stop db >/dev/null 2>&1 || true
    fi
    echo ""
    echo "✗ Update aborted AFTER container state had been touched."
    echo "  Actual state of this unit right now:"
    if [ "$svc_active" -eq 1 ]; then
        echo "    • captua service:  active"
    else
        echo "    • captua service:  NOT active"
    fi
    echo "    • containers:"
    $COMPOSE ps --format '        {{.Service}}: {{.State}}' 2>/dev/null \
        || echo "        (docker compose ps failed)"
    if ! command -v ss >/dev/null 2>&1; then
        echo "    • database:     (cannot check port 5432 — ss unavailable)"
    elif db_port_listening; then
        echo "    • database:     listening on 127.0.0.1:5432 ✓"
    else
        echo "    • database:     NOT listening on 127.0.0.1:5432 ✗"
        echo ""
        echo "  The database is not serving. To recover, run:"
        echo "    sudo $SCRIPT_DIR/stop.sh && sudo systemctl start captua"
    fi
    echo ""
}

# After a full teardown nothing from this compose project may survive: a
# leftover container from a service that no longer exists in the compose
# files keeps an endpoint on the project network, and the next start then
# brings up a db detached from its published port (NEH-214). Failing here
# (under set -e) trips the EXIT trap, which restores the previous stack.
assert_stack_gone() {
    local project leftovers
    project="$($COMPOSE config 2>/dev/null | sed -n 's/^name: *//p' | head -n 1)"
    if [ -z "$project" ]; then
        echo "  ⚠ Could not determine the compose project name — skipping the"
        echo "    teardown completeness check."
        return 0
    fi
    leftovers="$(docker ps -aq --filter "label=com.docker.compose.project=$project" 2>/dev/null || true)"
    if [ -n "$leftovers" ]; then
        echo "✗ Teardown incomplete — containers from project '$project' survive:"
        docker ps -a --filter "label=com.docker.compose.project=$project" \
            --format '    {{.Names}}  ({{.Status}})' 2>/dev/null || true
        return 1
    fi
    if docker network inspect "${project}_default" >/dev/null 2>&1; then
        echo "✗ Teardown incomplete — network ${project}_default still exists"
        echo "  (something outside this compose project is attached to it)."
        return 1
    fi
    return 0
}

