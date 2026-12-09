#!/bin/bash
# Roll back a Digitization Toolkit update: restore the pre-update database
# snapshot and return the code to the commit it was on before the update.
#
# This is the companion to scripts/update.sh. update.sh writes, before it
# migrates:
#   • a gzipped SQL dump  →  /var/lib/captua/backups/pre-update-YYYYmmdd-HHMMSS.for-<commit>.sql.gz
#     (<commit>: the version whose database it holds; see step 1)
#   • the pre-update commit  →  /var/lib/captua/backups/pre-update-SHA
#
# Who runs this: the project's own operators, over SSH or at the unit. It is
# not written for venue staff, and its messages assume someone who can read
# `git status` and act on it.
#
# What it starts from: the state update.sh leaves behind on its pull path -- a
# clean tree, every submodule initialised and on its pin -- which step 1b
# checks rather than assumes, because a unit updated with --no-pull, or edited
# since, may not be in it. A tree outside that state is refused with the
# appliance still running. States 1b cannot see are unsupported rather than
# handled: an ignored file inside a submodule at a path the target tracks (the
# inner checkout `submodule update` runs overwrites it, and this script has no
# way to tell it not to); an index bit set by hand beyond the ones 1b lists;
# an interruption between two writes under /var/lib/captua. In those the script
# stops and says where things stand. It does not promise to put anything back.
#
# What this script does, loudly:
#   1. Checks what can be checked without doing anything: who git runs as,
#      that the checkout is readable as that user, that the pre-update commit
#      is present, and that the checkout is in a state the move can start
#      from -- no local changes, every submodule initialised and on its pin.
#      Any of those failing stops it here, with the appliance still running
#      and the database untouched. A copy of this script is kept under
#      /var/lib/captua, because step 3 replaces the one in the checkout.
#   2. Stops the appliance.
#   3. Checks out the pre-update superproject commit and syncs submodules to
#      the pins that commit records (no --remote — pins are respected), then
#      verifies all four repositories are where the target says. BEFORE the
#      database, so a failure here leaves the database as it was. The code is
#      not put back on failure: the unit is left stopped, with the state named
#      and one command that finishes the move, and the next run recognises an
#      interrupted move by the marker this one leaves.
#   4. Restores the newest (or a named) database dump into PostgreSQL,
#      REPLACING the current database contents. The irreversible step, and the
#      last one that can fail — by which point the code is already right, so a
#      failure here is retryable from the same backup.
#      Once the dump is loaded, every sign-in session is ended. A token
#      carries its account's token_version as it was at sign-in, and the
#      backend refuses a token whose value is not the account's current one
#      (users.token_version, from 0.3.1 on). The restored database holds the
#      backup's values, so a token issued before the rollback, by either
#      version, could be accepted again, and a page left open could send a
#      write that the restored version applies. Before the DROP, with the
#      backend stopped, the script reads the largest token_version in the
#      database (B) and keeps it in backups/rollback-token-version, for a
#      retry that finds the database dropped or partly loaded; after the
#      load it sets every account's token_version to GREATEST(its restored
#      value, B) + 1000000, in one statement. No token issued before the
#      rollback carries that value: the backend raises an account's value
#      by one at a time (a sign-out everywhere, a password change or reset,
#      a deactivation), so a token carries at most the account's value in
#      the backup or its value before the rollback. B is at least the
#      latter for every account that still exists. An account deleted since
#      the backup is not in B, and its last value cannot be read; the step
#      of a million is what keeps its tokens out: the restored account's
#      new value is a million above the largest surviving one. When B
#      cannot be read it is taken as 0: each account's value is then a
#      million above its value in the backup, and a session from before the
#      rollback stays valid only if it carries exactly that value, which an
#      earlier rollback can have given it (from this backup or another);
#      the script says so and gives the statement that ends every session.
#      A restored
#      database without the column (a version before 0.3.1) is left as it
#      is, with a warning. A failed update is reported with the statement to
#      run by hand, and the rollback goes on.
#   4a. Removes the files named by an id that the restored database gives
#      again: the restored id sequences go back to the dump's values, so the
#      next images and volumes take the ids given since. It empties the
#      directory of full-size files fetched from the offsite copy
#      (<projects root>/.captua-full-size/), and removes every reduced
#      preview (<stem>/thumbnails/img<N>_1600.jpg) whose N is above the
#      restored last image id, and every export zip (volume_<N>_*.zip, or
#      collection_<N>_*.zip as 0.4.x named it) whose N is above the restored
#      last volume id. Ids at or below keep
#      their rows and their files. The last ids are read from the restored
#      database before its container is stopped; one that cannot be read
#      removes nothing of its kind, with a warning. A projects root that
#      cannot be read at that moment (the drive of the storage override
#      disconnected) is named in a warning: the reduced previews in it are
#      not removed, and are to be removed by hand when the root can be read
#      again. A failure to remove a file is reported and the rollback goes on.
#      A database restored by hand, without this script, removes none of
#      these files: a new image or volume given such an id can then be shown
#      the earlier one's reduced preview or export (a full-size file is not
#      shown, since its name carries the SHA1 of the image's offsite object).
#   4b. Puts back the frontend image recorded for the restored version, when
#      update.sh's record names it unambiguously and it is still on the unit.
#      When it cannot, and the code was rolled back, the frontend image is
#      built from the restored code, as update.sh builds it (NEH-428); the
#      build needs the npm registry, and when it fails the image is left as
#      it is.
#   4c. Installs the pixi environment for the restored backend/pixi.lock,
#      as the update installs it (NEH-428), unless the record shows the lock
#      is the one the update installed; this needs the network for packages
#      missing from pixi's cache.
#   5. Restarts the service and reports what happened, component by component:
#      the database and the code are restored, and the summary says whether
#      the pixi environment and the frontend image correspond to the restored
#      version, using the pre-update-state-* record update.sh writes (NEH-218)
#      and what 4b and 4c did. A successful rollback also removes update.sh's
#      unresolved-deployment record.
#
# On a unit that its update to 0.3.3 moved to the captua names (the rename
# record, /var/lib/captua-rename), a rollback to the version from before the
# move also moves the unit back to the dtk names, through the record's
# reverse rows (scripts/captua-rename.sh): after the stop, the rows up to the
# checkout's; after step 3, the environment's, the units' and the installed
# files'; in step 4 the dump is restored with the bootstrap role it belongs
# to, and the role and the stored paths are then brought to the dtk names;
# before step 5, the old units are enabled. A run cut anywhere is resumed by
# running the kept copy again, which every stop names under the directory's
# name at that moment. The record is removed last. Only a unit whose update
# to 0.3.3 completed is moved back.
#
# Usage:
#   sudo ./scripts/rollback-update.sh                       # newest dump
#   sudo ./scripts/rollback-update.sh <dump-file.sql.gz>    # a specific dump
#   sudo ./scripts/rollback-update.sh --yes                 # skip confirmation
#   sudo ./scripts/rollback-update.sh --accept-lost-stems   # roll back although
#                                     # volumes may lose their files (1d)
#   sudo /var/lib/captua/rollback-update.sh --project-root=/home/pi/captua ...
#                                     # the kept copy, after the checkout moved
#
# WARNING: restoring a dump DISCARDS any data written since that dump was taken.
#
# Files are not restored: apart from those step 4a removes (reduced previews,
# fetched full-size files, export zips), the files on disk are left as they
# are. Work done after the backup (pictures, colour card shots, retakes) is
# no longer in the database, and its pictures and shots remain on disk. In a
# volume where a colour card set was photographed or retaken after the
# backup, a file in the calibration folder can have no row in the restored
# database, or a row made for an earlier shot, and a version before 0.5.0
# numbers the next set from the database and can replace a file already on
# disk. This script does not reconcile them; its closing output says so and
# tells the operator to look at that folder before the next set is
# photographed there, naming the version put back when its VERSION file
# gives a release before 0.5.0.
#
# This file holds the header, the settings read first, and the run from
# step 4's reading of the sessions' token versions to the end. Everything
# else is in parts beside it, each loaded with `.` where its lines stand in
# the run, before anything is stopped or moved:
#   rollback-update-setup.sh   paths, arguments, locks, the crossing checks
#   rollback-update-checks.sh  step 1 (the dump), step 1b (the kept copy)
#   rollback-update-move.sh    1c, 1d, the stop, the move back to the dtk
#                              names, step 3 (the code)
# They are copied beside the kept copy, with captua-names.sh,
# captua-rename.sh and captua-rename-rows.sh.
#
# Version: 0.5.0

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# BASH_SOURCE may be relative to a directory this script cds out of.
THIS_SCRIPT="$SCRIPT_DIR/$(basename "${BASH_SOURCE[0]}")"

# CAPTUA_<X> first, then DTK_<X>, as in captua-env.sh. Defined here rather
# than sourced from it: the kept copy of this script under the state
# directory carries only the scripts this one sources beside it, and
# tests/captua-env.test.sh checks that the two definitions stay identical.
# NOTE(R2): 0.3.2's update rewrites a unit's keys to CAPTUA_ before the new
# code starts. The fallback goes in the first release after every unit has
# taken 0.3.2.
captua_env() {
    local suffix="$1" default="${2:-}"
    local new="CAPTUA_$suffix" old="DTK_$suffix"
    local new_value="${!new:-}" old_value="${!old:-}"

    if [ -n "$new_value" ] && [ -n "$old_value" ] && [ "$new_value" != "$old_value" ]; then
        echo "⚠ Both $new and $old are set to different values; using $new." >&2
    fi
    if [ -n "$new_value" ]; then
        printf '%s' "$new_value"
    elif [ -n "$old_value" ]; then
        printf '%s' "$old_value"
    else
        printf '%s' "$default"
    fi
}

# Durable state (state_write, state_remove, state_sync, state_publish) is in
# scripts/captua-rename.sh, sourced below from beside this script, as
# update.sh sources it.

# The old and new names (scripts/captua-names.sh), and the rename record
# with the rows' work that update.sh shares (scripts/captua-rename.sh),
# sourced from beside this script: the checkout's scripts/, or the state
# directory, where the kept copy is kept with them.
# shellcheck source=captua-names.sh
. "$SCRIPT_DIR/captua-names.sh"
# shellcheck source=captua-rename.sh
. "$SCRIPT_DIR/captua-rename.sh"
RENAME_KILL_AT="${CAPTUA_RENAME_KILL_AT:-}"
# shellcheck source=rollback-update-setup.sh
. "$SCRIPT_DIR/rollback-update-setup.sh"
# shellcheck source=rollback-update-checks.sh
. "$SCRIPT_DIR/rollback-update-checks.sh"
# shellcheck source=rollback-update-move.sh
. "$SCRIPT_DIR/rollback-update-move.sh"
# The largest token_version of the database as it is (see the header, step
# 4), read now: the backend is stopped, so no token can be issued after the
# read. Combined with the value an earlier run kept, since a retry finds the
# database dropped or partly loaded. None of it can stop the rollback: a
# value that cannot be read leaves TOKEN_VERSION_BEFORE empty, and the
# sessions are ended from the restored values alone.
# token_version_number <text>: 0 when it is a plain decimal number the
# column can hold (no sign, no leading zero, at most 10 digits).
token_version_number() {
    case "$1" in ''|*[!0-9]*|0?*) return 1 ;; esac
    [ "${#1}" -le 10 ]
}
# token_version_column: 0 when the database has users.token_version; 2 when
# the query fails.
token_version_column() {
    local has
    has="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -v ON_ERROR_STOP=1 \
        -c "SELECT 1 AS users_token_version FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'users' AND column_name = 'token_version'" \
        2>/dev/null)" || return 2
    [ "$has" = 1 ]
}
# token_version_read: the largest token_version on stdout. A database
# without the column is one this run cannot read the value from (a database
# dropped or partly loaded by an interrupted restore).
token_version_read() {
    local value
    token_version_column || return 1
    value="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -v ON_ERROR_STOP=1 \
        -c "SELECT COALESCE(max(token_version), 0) AS token_version_max FROM public.users" \
        2>/dev/null)" || return 1
    token_version_number "$value" || return 1
    printf '%s' "$value"
}
TOKEN_VERSION_BEFORE=""
TV_LIVE="$(token_version_read)" || TV_LIVE=""
TV_KEPT="$(head -n 1 "$TOKEN_VERSION_FILE" 2>/dev/null | tr -d '[:space:]')" || TV_KEPT=""
token_version_number "$TV_KEPT" || TV_KEPT=""
for tv in "$TV_LIVE" "$TV_KEPT"; do
    [ -n "$tv" ] || continue
    if [ -z "$TOKEN_VERSION_BEFORE" ] || [ "$tv" -gt "$TOKEN_VERSION_BEFORE" ]; then
        TOKEN_VERSION_BEFORE="$tv"
    fi
done
if [ -n "$TOKEN_VERSION_BEFORE" ] && [ "$TOKEN_VERSION_BEFORE" != "$TV_KEPT" ] \
        && ! state_write 600 "$TOKEN_VERSION_FILE" "$TOKEN_VERSION_BEFORE"$'\n' >/dev/null 2>&1; then
    echo "  ⚠ Could not keep the largest token_version ($TOKEN_VERSION_BEFORE) in $TOKEN_VERSION_FILE;"
    echo "    if this restore fails, its retry may not end every sign-in session."
fi
# From here to the verified load the database may be empty or partial, so
# nothing may cut the run short (a closed SSH session, a closed pipe), and a
# record goes down first, as update.sh does before its own DROP: a run killed
# anyway (a power cut) leaves the record, and the flag keeps captua from
# starting until a later run completes the restore.
# A rollback of the rename restores into a cluster whose bootstrap role is
# the dump's owner (pre-update dumps of 0.3.3 belong to captua, older ones
# to dtkadmin): the role is renamed to it first, and back after the load.
if [ "$RB" -eq 1 ]; then
    RB_OWNER="$(gunzip -c "$DUMP_FILE" 2>/dev/null | sed -n 's/^ALTER .* OWNER TO "\{0,1\}\([A-Za-z0-9_]*\)"\{0,1\};$/\1/p' | head -n 1)"
    if [ -n "$RB_OWNER" ] && [ "$RB_OWNER" != "$DATABASE_USER" ] && ! rename_role_move "$DATABASE_USER" "$RB_OWNER"; then
        echo "✗ Could not give the database the bootstrap role $RB_OWNER the dump belongs to."
        echo "  Nothing has been restored. Run this again:"
        echo "      sudo $RESUME_CMD"
        $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
        exit 1
    fi
fi
trap '' HUP INT TERM PIPE
write_restore_record() {
    local head had_flag=0 body
    head="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || echo unknown)"
    [ -e "$UNRESOLVED_FLAG" ] && had_flag=1
    mkdir -p "$UNRESOLVED_FLAG_DIR" && chmod 0700 "$UNRESOLVED_FLAG_DIR" \
        && state_write 600 "$UNRESOLVED_FLAG" "" || return 1
    # Nothing has been dropped yet: a flag this call created goes again if
    # the rest cannot be written, or it would block a unit with nothing to
    # resolve.
    if ! ensure_unresolved_dropin; then
        [ "$had_flag" -eq 1 ] || rm -f "$UNRESOLVED_FLAG"
        return 1
    fi
    body="$(
        echo "kind: restore-failed"
        echo "code-commit: $head"
        echo "dump-to-restore: $DUMP_FILE"
        echo "dump: $DUMP_FILE"
        echo "rollback-command: sudo $RESUME_CMD"
        echo "recorded-by: rollback-update.sh"
        if [ "$ACCEPT_LOST_STEMS" -eq 1 ] && [ -n "$STEMS_AT_RISK" ]; then
            echo "lost-stems-accepted: $STEMS_AT_RISK_FILE"
        fi
        echo "recorded-at: $(date +%Y-%m-%dT%H:%M:%S%z)"
    )"
    if ! state_write 600 "$UNRESOLVED_FILE" "$body"$'\n'; then
        [ "$had_flag" -eq 1 ] || rm -f "$UNRESOLVED_FLAG"
        return 1
    fi
}
if ! write_restore_record; then
    rm -f "$UNRESOLVED_FILE.tmp" 2>/dev/null || true
    echo "✗ Could not write $UNRESOLVED_FILE and its start flag, so the database"
    echo "  was NOT dropped: without them a run cut off part-way would leave a"
    echo "  broken database that nothing refuses to start on."
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
    exit 1
fi
echo "→ Restoring the database (dropping and recreating '$DATABASE_NAME')..."
# Terminate other sessions, then drop/recreate via the maintenance 'postgres'
# database so we are not connected to the DB we are dropping.
$COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -v ON_ERROR_STOP=1 \
    -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DATABASE_NAME' AND pid <> pg_backend_pid();" \
    >/dev/null
$COMPOSE exec -T db psql -U "$DATABASE_USER" -d postgres -v ON_ERROR_STOP=1 \
    -c "DROP DATABASE IF EXISTS \"$DATABASE_NAME\";" \
    -c "CREATE DATABASE \"$DATABASE_NAME\" OWNER \"$DATABASE_USER\";" \
    >/dev/null

set -o pipefail
if ! gunzip -c "$DUMP_FILE" | $COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -v ON_ERROR_STOP=1 >/dev/null; then
    set +o pipefail
    echo "✗ Restore FAILED while loading the dump."
    echo "  The database may be in a partial state. The dump file itself is"
    echo "  intact at: $DUMP_FILE"
    if [ "$CODE_ROLLED_BACK" -eq 1 ]; then
        echo "  The code IS already on $TARGET_SHA, so running this again retries"
        echo "  the restore from the same backup:"
    else
        echo "  The code was not changed, so running this again retries the restore"
        echo "  from the same backup:"
    fi
    echo "      sudo $RESUME_CMD"
    echo "  Do NOT start the service until this is resolved. Get technical help."
    echo "  $UNRESOLVED_FILE records this: update.sh refuses to run and $UNIT will"
    echo "  not start until a rollback completes."
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
    exit 1
fi
set +o pipefail
echo "  ✓ Database restored from backup."
# The last ids the restored database has given (4a), read now: the database
# container is stopped below, and the rename that follows changes the role.
#
# restored_last_id <alias> <table>: the larger of the id sequence's value
# and the largest id in <table> (public.<table>, one of a fixed set). The
# sequence's value is its last_value, or start_value - 1 when it was never
# called (it has given no id). Each failure errs towards removing less:
#   - The larger of the two is taken because a sequence set below the
#     table's ids (setval) would otherwise take the files of rows that are
#     there. A value too high leaves files of ids not given yet; it never
#     removes a file of a row in the table.
#   - A sequence the role may not read has a NULL last_value, and is not
#     read as never called: the whole value is NULL, the read fails and
#     nothing of that kind is removed. max(id) alone is not used in its
#     place: ids above it may have been given before the dump and their rows
#     deleted, and only the sequence records how far the ids went.
#   - A query that fails, or answers anything but a plain number, removes
#     nothing of that kind.
restored_last_id() {
    local alias="$1" table="$2" value
    value="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -v ON_ERROR_STOP=1 \
        -c "SELECT CASE WHEN s.last_value IS NOT NULL THEN GREATEST(s.last_value, (SELECT COALESCE(max(id), 0) FROM public.$table)) WHEN has_sequence_privilege(format('%I.%I', s.schemaname, s.sequencename), 'SELECT') THEN GREATEST(s.start_value - 1, (SELECT COALESCE(max(id), 0) FROM public.$table)) END AS $alias FROM pg_sequences s WHERE format('%I.%I', s.schemaname, s.sequencename) = pg_get_serial_sequence('public.$table', 'id')" \
        2>/dev/null)" || return 1
    # A plain decimal number, no sign or leading zero, that bash can compare.
    case "$value" in ''|*[!0-9]*|0?*) return 1 ;; esac
    [ "${#value}" -le 18 ] || return 1
    printf '%s' "$value"
}
IMAGES_LAST_ID="$(restored_last_id record_images_last_id record_images)" || IMAGES_LAST_ID=""
# The volumes table is `collections` before its rename and `volumes` after.
# With both, which one holds the volumes cannot be told: no export is removed.
VOLUMES_LAST_ID=""
VOLUMES_TABLES_BOTH=0
VOLUMES_TABLES="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -v ON_ERROR_STOP=1 \
    -c "SELECT concat_ws(' ', CASE WHEN to_regclass('public.volumes') IS NOT NULL THEN 'volumes' END, CASE WHEN to_regclass('public.collections') IS NOT NULL THEN 'collections' END) AS volumes_tables" \
    2>/dev/null)" || VOLUMES_TABLES=""
case "$VOLUMES_TABLES" in
    volumes|collections)
        VOLUMES_LAST_ID="$(restored_last_id volumes_last_id "$VOLUMES_TABLES")" || VOLUMES_LAST_ID="" ;;
    "volumes collections")
        VOLUMES_TABLES_BOTH=1 ;;
esac
# Every sign-in session ended (see the header, step 4): every account's
# token_version raised above its restored value and above the largest value
# read before the DROP, in one statement. A failure warns, names the
# statement, and the rollback goes on. SIGN_OUT says what the summary
# reports: done, unread (done, from the restored values alone), nocolumn or
# failed.
SIGN_OUT=""
TOKEN_VERSION_SQL="UPDATE public.users SET token_version = GREATEST(token_version, ${TOKEN_VERSION_BEFORE:-0}) + 1000000"
end_sign_in_sessions() {
    local column=0
    token_version_column || column=$?
    if [ "$column" -eq 1 ]; then
        SIGN_OUT=nocolumn
        echo "  ⚠ The restored database has no users.token_version (a version before 0.3.1), so the sign-in sessions were not ended."
        return 0
    fi
    if ! $COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -At -v ON_ERROR_STOP=1 \
            -c "$TOKEN_VERSION_SQL" >/dev/null 2>&1; then
        SIGN_OUT=failed
        echo "  ⚠ Could not end the sign-in sessions: sign-in sessions from before the rollback may still be valid."
        echo "    A page left open in a browser can then send a change that the restored version applies."
        echo "    Restarting the backend does not end them. Have each person sign out, or run this SQL"
        echo "    in the database $DATABASE_NAME once the rollback has finished:"
        echo "      $TOKEN_VERSION_SQL;"
        return 0
    fi
    echo "  ✓ Every sign-in session from before the rollback is ended: everyone signs in again."
    if [ -n "$TOKEN_VERSION_BEFORE" ]; then
        SIGN_OUT=done
    else
        SIGN_OUT=unread
        echo "  ⚠ Could not read the sign-in generations (users.token_version) of the database before the restore."
        echo "    Each account's was raised by 1000000 above its value in the backup. A session from before the"
        echo "    rollback stays valid only if it carries exactly that new value, which an earlier rollback on"
        echo "    this unit can have given it. If this unit has been rolled back before, end every session once"
        echo "    the rollback has finished, with this SQL in the database $DATABASE_NAME:"
        echo "      UPDATE public.users SET token_version = token_version + 1;"
    fi
}
end_sign_in_sessions || true
rm -f "$TOKEN_VERSION_FILE" 2>/dev/null || true
# The role and the stored paths brought to the names on disk before the old
# version starts.
if [ "$RB" -eq 1 ]; then
    read -r RB_ROLE _ < <(rename_roles)
    if ! rename_role_move "$DATABASE_USER" "$RB_ROLE" || ! rename_paths_move back; then
        echo "✗ The restored database could not be brought to the dtk names. Run this again:"
        echo "      sudo $RESUME_CMD"
        $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
        exit 1
    fi
fi
echo ""

echo "→ Stopping the database container..."
$COMPOSE down --remove-orphans
echo ""

# ---------------------------------------------------------------------------
# 4a. Files named by ids the restored database gives again (see the header).
#     First the full-size files fetched for images of the database just
#     replaced (backend app/core/full_size_fetch.py, FULL_SIZE_TEMP_DIR). They are
#     copies of files kept in the offsite copy, fetched again on request, so
#     removing them loses nothing. Only regular files directly in the
#     directory are removed, under every projects root 1d looks under; a
#     directory that is a symbolic link is left alone.
# ---------------------------------------------------------------------------
FULL_SIZE_DIR_NAME=".captua-full-size"
clear_full_size_files() {
    local root dir
    while IFS= read -r root; do
        [ -n "$root" ] || continue
        dir="$root/$FULL_SIZE_DIR_NAME"
        if [ -L "$dir" ] || [ ! -d "$dir" ]; then
            continue
        fi
        if find "$dir" -mindepth 1 -maxdepth 1 -type f -exec rm -f {} + 2>/dev/null \
                && [ -z "$(find "$dir" -mindepth 1 -maxdepth 1 -type f -print -quit 2>/dev/null)" ]; then
            echo "  ✓ Removed the full-size files fetched before the restore from $dir."
        else
            echo "  ⚠ Could not remove every full-size file in $dir."
            echo "    Captua 0.5.0 and later show such a file only for the image whose offsite"
            echo "    object matches it, and remove it 24 hours after it was fetched; a version"
            echo "    from before 0.5.0 does not read this directory, and leaves the files there."
        fi
    done <<< "$(stem_roots)"
}
clear_full_size_files

# id_above <name> <regex> <last id>: 0 when the name matches and the id it
# carries (group 1) is above the last id.
id_above() {
    [[ "$1" =~ $2 ]] || return 1
    local n="${BASH_REMATCH[1]}"
    [ "${#n}" -le 18 ] || return 0
    [ "$n" -gt "$3" ]
}
# The reduced previews of image ids the restored database has not given:
# regular files directly in <root>/<stem>/thumbnails/; a stem directory, a
# thumbnails directory or a file that is a symbolic link is left alone.
remove_reduced_previews_above() {
    local root dir f removed=0 unread=""
    if [ -z "$IMAGES_LAST_ID" ]; then
        echo "  ⚠ Could not read the last image id of the restored database; no reduced preview was removed."
        echo "    A new image given an id used since the backup can be shown that earlier image's reduced preview."
        return 0
    fi
    while IFS= read -r root; do
        [ -n "$root" ] || continue
        # A root that is not a readable directory now (the drive of the
        # storage override disconnected) is named in the warning below, and
        # nothing in it is removed.
        if [ ! -d "$root" ] || [ ! -r "$root" ] || [ ! -x "$root" ]; then
            unread="${unread}      $root"$'\n'
            continue
        fi
        for dir in "$root"/*/thumbnails; do
            [ -d "$dir" ] && [ ! -L "$dir" ] && [ ! -L "${dir%/thumbnails}" ] || continue
            for f in "$dir"/img*_1600.jpg; do
                [ -f "$f" ] && [ ! -L "$f" ] || continue
                id_above "${f##*/}" '^img(0|[1-9][0-9]*)_1600\.jpg$' "$IMAGES_LAST_ID" || continue
                if rm -f -- "$f"; then removed=$((removed + 1)); else echo "  ⚠ Could not remove $f."; fi
            done
        done
    done <<< "$(stem_roots)"
    echo "  ✓ Removed $removed reduced preview(s) of images whose ids the restored database has not given yet (above $IMAGES_LAST_ID)."
    if [ -n "$unread" ]; then
        echo "  ⚠ Could not read these projects roots, so the reduced previews in them were not removed:"
        printf '%s' "$unread"
        echo "    A page captured later and given an id above $IMAGES_LAST_ID can be shown the reduced preview of the earlier"
        echo "    page that had that id, until the file is removed by hand. When the root can be read again, remove"
        echo "    <root>/<stem>/thumbnails/img<N>_1600.jpg, with N above $IMAGES_LAST_ID."
    fi
}
# The export zips of volume ids the restored database has not given: regular
# files directly in the exports directory (backend app/core/config.py,
# exports_dir: EXPORTS_DIR, or <CAPTUA_DATA_DIR>/exports), named
# volume_<id>_*.zip, or collection_<id>_*.zip as 0.4.x named them (backend
# app/core/export_service.py; the 0.4.x name is to be dropped in 0.6.0).
remove_exports_above() {
    local dir f removed=0
    if [ "$VOLUMES_TABLES_BOTH" -eq 1 ]; then
        echo "  ⚠ The restored database has both a volumes and a collections table; no export was removed."
        echo "    A new volume given an id used since the backup can be offered that earlier volume's export."
        return 0
    fi
    if [ -z "$VOLUMES_LAST_ID" ]; then
        echo "  ⚠ Could not read the last volume id of the restored database; no export was removed."
        echo "    A new volume given an id used since the backup can be offered that earlier volume's export."
        return 0
    fi
    dir="$(captua_env EXPORTS_DIR)"
    if [ -n "$dir" ]; then
        dir="$(backend_path "$dir")"
    else
        dir="$(backend_path "$(captua_env DATA_DIR /var/lib/captua)")/exports"
    fi
    if [ -d "$dir" ]; then
        for prefix in volume collection; do
            for f in "$dir"/"$prefix"_*.zip; do
                [ -f "$f" ] && [ ! -L "$f" ] || continue
                id_above "${f##*/}" "^${prefix}_(0|[1-9][0-9]*)_[^/]*\\.zip\$" "$VOLUMES_LAST_ID" || continue
                if rm -f -- "$f"; then removed=$((removed + 1)); else echo "  ⚠ Could not remove $f."; fi
            done
        done
    fi
    echo "  ✓ Removed $removed export(s) of volumes whose ids the restored database has not given yet (above $VOLUMES_LAST_ID)."
}
remove_reduced_previews_above
remove_exports_above
echo ""

# ---------------------------------------------------------------------------
# 4b. Put back the frontend image recorded for the restored version.
#     update.sh records, in the state file pre-update-ref names, the image that
#     was serving when the previous version was deployed
#     (previously-deployed-frontend-image), and keeps it under a
#     pre-update-<timestamp> tag so the rebuild cannot let it be pruned. The
#     record is used only when it is unambiguous (STATE_RECORD, below) and the
#     image is still on this unit; otherwise the image is left as it is and
#     the summary says it does not correspond.
# ---------------------------------------------------------------------------
file_digest() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" 2>/dev/null | cut -d' ' -f1
    else
        shasum -a 256 "$1" 2>/dev/null | cut -d' ' -f1
    fi
}
# Image of the RUNNING frontend container, exactly as update.sh records it. The
# tag is not the same question: update.sh rebuilds the tag before it stops
# anything, so a tag can point at an image no container is serving. With no
# container running - the service did not come back up - this returns empty
# and the summary says UNKNOWN rather than comparing against a tag.
frontend_image_id() {
    local cid
    cid="$($COMPOSE ps -q frontend 2>/dev/null | head -n 1)" || return 1
    [ -n "$cid" ] || return 1
    docker container inspect --format '{{.Image}}' "$cid" 2>/dev/null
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

# state_field <key> <file>: value of "key: value", empty if absent/unreadable.
state_field() {
    sed -n "s/^$1: //p" "$2" 2>/dev/null | head -n 1
}

# frontend_rebuilt_detail <installed-sha> <target-sha>: why the running
# frontend image is not the one recorded for <target-sha>. <installed-sha> is
# the commit the update recorded as installing (installing-superproject), which
# is the code its frontend build ran on. When an update re-installed the commit
# that was already deployed, the rollback returns to that same commit, and
# "the newer code" would be false.
frontend_rebuilt_detail() {
    if [ -z "$1" ] || [ "$1" = "unknown" ]; then
        echo "the running frontend image is not the one recorded when $2 was deployed"
    elif [ "$1" = "$2" ]; then
        echo "the frontend image was rebuilt from the same commit, $2, after it was deployed"
    else
        echo "the frontend image was rebuilt from the newer code ($1)"
    fi
}

# Which record describes the dump just restored? update.sh writes
# pre-update-ref (state file name + dump name) in the same step as the dump,
# so the record is identified by the attempt, not by the commit: several
# records can share one previously-deployed value (an update that aborts
# before the dump writes a record and advances nothing). Anything short of an
# unambiguous match leaves STATE_RECORD empty and the result UNKNOWN.
STATE_RECORD=""
ENV_NOTE=""
if [ "$CODE_ROLLED_BACK" -ne 1 ]; then
    ENV_NOTE="the code was not rolled back, so it is not known what this component corresponds to"
elif [ -h "$REF_FILE" ] || [ ! -r "$REF_FILE" ]; then
    ENV_NOTE="no pre-update-ref links a state record to this dump"
else
    REF_STATE="$(state_field state "$REF_FILE")"
    REF_DUMP="$(state_field dump "$REF_FILE")"
    CAND="$BACKUP_DIR/$REF_STATE"
    if [ -z "$REF_STATE" ] || [ -z "$REF_DUMP" ]; then
        ENV_NOTE="pre-update-ref is unreadable or incomplete"
    elif [ "$REF_DUMP" != "$(basename "$REF_DUMP")" ] || [ "$DUMP_FILE" != "$BACKUP_DIR/$REF_DUMP" ] \
         || [ -h "$DUMP_FILE" ] || [ ! -f "$DUMP_FILE" ]; then
        # Identity, not basename: a same-named dump from another directory
        # (a USB stick) has other contents.
        # Spelling is not identity: a symlink sitting at exactly the expected
        # name matches the comparison while gunzip reads something else
        # entirely. The restore itself is the operator's call; certifying what
        # the restored data corresponds to is not.
        ENV_NOTE="the dump restored is not the backup $REF_DUMP that pre-update-ref names in $BACKUP_DIR"
    elif [ "$REF_STATE" != "$(basename "$REF_STATE")" ] || [ -h "$CAND" ] || [ ! -f "$CAND" ] || [ ! -r "$CAND" ]; then
        ENV_NOTE="the state record named by pre-update-ref is missing, a symlink, unreadable or already pruned"
    elif [ "$(state_field previously-deployed "$CAND")" != "$TARGET_SHA" ]; then
        ENV_NOTE="the state record does not name $TARGET_SHA as the previous version"
    else
        STATE_RECORD="$CAND"
    fi
fi

FRONTEND_WHY=""
if [ -n "$STATE_RECORD" ]; then
    REC_IMG_PRE="$(state_field previously-deployed-frontend-image "$STATE_RECORD")"
    FRONTEND_NAME="$(frontend_image_name || true)"
    if [ -z "$REC_IMG_PRE" ]; then
        FRONTEND_WHY="no image was recorded when $TARGET_SHA was deployed"
    elif [ -z "$FRONTEND_NAME" ]; then
        FRONTEND_WHY="Compose did not give the frontend image's name"
    elif ! docker image inspect "$REC_IMG_PRE" >/dev/null 2>&1; then
        FRONTEND_WHY="the recorded image $REC_IMG_PRE is no longer on this unit"
    elif ! docker tag "$REC_IMG_PRE" "$FRONTEND_NAME" >/dev/null 2>&1; then
        FRONTEND_WHY="docker tag $REC_IMG_PRE $FRONTEND_NAME failed"
    fi
    if [ -z "$FRONTEND_WHY" ]; then
        echo "→ Frontend image put back: $FRONTEND_NAME is $REC_IMG_PRE, the image"
        echo "  recorded when $TARGET_SHA was deployed."
    else
        echo "⚠⚠ THE FRONTEND IMAGE WAS NOT PUT BACK: $FRONTEND_WHY."
        echo "   It is built from the restored code instead, which needs the npm"
        echo "   registry; the summary below says whether that worked."
    fi
    echo ""
fi

# The image built from the restored code (NEH-428), when the code was rolled
# back and the image that served it was not put back: no unambiguous record,
# no image recorded, or the recorded image gone or not tagged. The command is
# update.sh's. Offline the build fails, the image is left as it is, and the
# summary says so. FRONTEND_BUILT_IMG is the id the build tagged, empty when
# Compose gives no name to read it by.
FRONTEND_BUILD=""
FRONTEND_BUILT_IMG=""
if [ "$CODE_ROLLED_BACK" -eq 1 ] && { [ -z "$STATE_RECORD" ] || [ -n "$FRONTEND_WHY" ]; }; then
    echo "→ Building the frontend image from the restored code (needs the npm registry)..."
    if $COMPOSE build frontend; then
        FRONTEND_BUILD=done
        FRONTEND_NAME="$(frontend_image_name || true)"
        if [ -n "$FRONTEND_NAME" ]; then
            FRONTEND_BUILT_IMG="$(docker image inspect --format '{{.Id}}' "$FRONTEND_NAME" 2>/dev/null || true)"
        fi
    else
        FRONTEND_BUILD=failed
        echo "  ✗ The frontend build failed. It needs the npm registry."
    fi
    echo ""
fi

# last-deployed-frontend, for the version restored: the image just put back,
# or the one just built from the restored code, in the format update.sh
# writes, so that the next update records it as the image that served
# $TARGET_SHA. Left naming the version rolled back from, it would name an
# image that is not serving. When neither is known, no record is kept rather
# than a wrong one, and the summary's frontend line says so. With no commit
# recorded the code was not rolled back, and the record still describes what
# runs.
FRONTEND_RECORD_NOTE=""
if [ "$CODE_ROLLED_BACK" -eq 1 ]; then
    if [ -n "$STATE_RECORD" ] && [ -z "$FRONTEND_WHY" ] \
            && [[ "$REC_IMG_PRE" =~ ^sha256:[0-9a-f]{64}$ ]] \
            && state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $TARGET_SHA"$'\n'"image: $REC_IMG_PRE"$'\n'; then
        echo "→ Frontend record: $LAST_DEPLOYED_FRONTEND_FILE names $TARGET_SHA and $REC_IMG_PRE."
        echo ""
    elif [ "$FRONTEND_BUILD" = done ] \
            && [[ "$FRONTEND_BUILT_IMG" =~ ^sha256:[0-9a-f]{64}$ ]] \
            && state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $TARGET_SHA"$'\n'"image: $FRONTEND_BUILT_IMG"$'\n'; then
        echo "→ Frontend record: $LAST_DEPLOYED_FRONTEND_FILE names $TARGET_SHA and $FRONTEND_BUILT_IMG."
        echo ""
    elif state_remove "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null || rm -f "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null; then
        FRONTEND_RECORD_NOTE="$LAST_DEPLOYED_FRONTEND_FILE removed, since the image that serves $TARGET_SHA could not be confirmed"
    else
        FRONTEND_RECORD_NOTE="$LAST_DEPLOYED_FRONTEND_FILE could not be removed and may name the image of the version rolled back from"
    fi
fi

# Code and database are both back (with a record, on the commit and from the
# dump it names: checked before anything changed). The record and the flag
# go before the start, which the flag would otherwise block.
RECORD_NOTE=""
if [ "$HAD_RECORD" -eq 0 ]; then
    # Only the record this run wrote before its DROP: the load is verified,
    # so the database is whole again.
    rm -f "$UNRESOLVED_FILE" "$UNRESOLVED_FLAG" 2>/dev/null || true
elif [ "$CODE_ROLLED_BACK" -eq 1 ] || [ -z "$TARGET_SHA" ]; then
    if [ -e "$UNRESOLVED_FILE" ]; then
        if rm -f "$UNRESOLVED_FILE"; then
            RECORD_NOTE="$UNRESOLVED_FILE removed; update.sh will run again"
        else
            RECORD_NOTE="⚠ could not remove $UNRESOLVED_FILE; update.sh still refuses"
        fi
    fi
    rm -f "$UNRESOLVED_FLAG" 2>/dev/null || true
elif [ -e "$UNRESOLVED_FILE" ]; then
    RECORD_NOTE="$UNRESOLVED_FILE kept: the code was not rolled back"
fi
if [ -e "$UNRESOLVED_FILE" ] || [ -e "$UNRESOLVED_FLAG" ]; then
    echo "✗ An unresolved-deployment record or flag remains, so the appliance is"
    echo "  NOT started. ${RECORD_NOTE}"
    exit 1
fi

# The environment the restored backend/pixi.lock describes (NEH-428),
# installed as the update installs it, before the start, whenever the code was
# rolled back, unless the record shows the restored lock is the one the
# update installed. Without a record, or without a digest in it, that is not
# known, and the install runs. Going back from the captua names, the reverse
# environment row has installed it already.
PIXI_INSTALL=""
if [ "$RB" -ne 1 ] && [ "$CODE_ROLLED_BACK" -eq 1 ]; then
    REC_LOCK=""
    [ -z "$STATE_RECORD" ] || REC_LOCK="$(state_field installing-pixi-lock-sha256 "$STATE_RECORD")"
    NOW_LOCK="$(file_digest "$PROJECT_ROOT/backend/pixi.lock" || true)"
    if [ -z "$REC_LOCK" ] || [ -z "$NOW_LOCK" ] || [ "$REC_LOCK" != "$NOW_LOCK" ]; then
        echo "→ Installing the pixi environment for the restored backend/pixi.lock..."
        if install_backend_env; then
            PIXI_INSTALL=done
        else
            PIXI_INSTALL=failed
            echo "  ✗ pixi install failed. It needs the network when packages are missing"
            echo "    from pixi's cache."
        fi
    fi
fi

if [ "$RB" -eq 1 ]; then
    rb_rows service
fi
# ---------------------------------------------------------------------------
# 5. Restart the service.
# ---------------------------------------------------------------------------
echo "→ Starting the appliance..."
end_update_page
systemctl start "$UNIT"
# The kiosk keeps the address it was launched with; relaunch it from the
# restored start-kiosk.sh, as update.sh does after an update. Before 0.1.0
# that is the frontend container on :3000, from 0.1.0 nginx on port 80.
# Only CAPTUA_USER's cage: on a unit as shipped that is pi, the user the tty1
# autologin runs the kiosk as (install-kiosk-service.sh).
if pkill -u "$CAPTUA_USER" -x cage 2>/dev/null; then
    echo "→ Relaunched the kiosk on the restored version's address."
fi
sleep 5
SERVICE_OK=0
if systemctl is-active --quiet "$UNIT"; then
    SERVICE_OK=1
fi
# nginx keeps the update page until the backend answers /health (NEH-411),
# for as long as update.sh waits for it.
if [ "$SERVICE_OK" -eq 1 ]; then
    RB_HEALTH_TIMEOUT="$(captua_env UPDATE_HEALTH_TIMEOUT 300)"
    RB_HEALTH_FROM="$(date +%s)"
    until backend_healthy || [ $(( $(date +%s) - RB_HEALTH_FROM )) -ge "$RB_HEALTH_TIMEOUT" ]; do
        sleep 2
    done
fi
end_nginx_page

# ---------------------------------------------------------------------------
# What does NOT correspond to the restored version?
#    Steps 3-4 restore the git checkout and the database; 4b retags the
#    frontend image when the record allows and otherwise builds it from the
#    restored code, and 4c installs the environment for the restored lock.
#    Read what update.sh recorded and what 4b and 4c did, and say, per
#    component, whether it matches, or that we cannot tell.
# ---------------------------------------------------------------------------
# Pixi environment. The lock digest says what the update installed against,
# not what is installed now: start.sh runs "pixi run start", which can
# reinstall for the restored lock before the summary prints.
PIXI_STATUS="unknown"
PIXI_DETAIL="$ENV_NOTE"
PIXI_FIX="cd $PROJECT_ROOT/backend && pixi install --locked   (needs the conda registry)"
if [ "$PIXI_INSTALL" = done ]; then
    PIXI_STATUS="corresponds"
    PIXI_DETAIL="installed again for the restored backend/pixi.lock"
elif [ "$PIXI_INSTALL" = failed ]; then
    PIXI_STATUS="differs"
    PIXI_DETAIL="the install for the restored backend/pixi.lock failed; it needs the network when packages are missing from pixi's cache"
elif [ -n "$STATE_RECORD" ]; then
    REC_LOCK="$(state_field installing-pixi-lock-sha256 "$STATE_RECORD")"
    NOW_LOCK="$(file_digest "$PROJECT_ROOT/backend/pixi.lock" || true)"
    if [ -z "$REC_LOCK" ] || [ -z "$NOW_LOCK" ]; then
        PIXI_DETAIL="the lock digest is missing from the record or from the checkout"
    elif [ "$REC_LOCK" = "$NOW_LOCK" ]; then
        PIXI_STATUS="corresponds"
        PIXI_DETAIL="backend/pixi.lock is identical in both versions"
    else
        PIXI_STATUS="lockdiffers"
        PIXI_DETAIL="backend/pixi.lock differs from the one the update installed. The environment may still be the newer one, or may already have been reinstalled for the restored lock when the service started; this script does not check which"
    fi
fi

# Frontend image.
IMG_STATUS="unknown"
IMG_DETAIL="$ENV_NOTE"
IMG_FIX="cd $PROJECT_ROOT && docker compose -f docker-compose.yml -f docker-compose.pi.yml build frontend && sudo systemctl restart $UNIT   (needs the npm registry)"
if [ -n "$STATE_RECORD" ]; then
    # The image that was serving when $TARGET_SHA was successfully deployed;
    # empty when no such record existed (older unit, or the write failed).
    REC_IMG="$(state_field previously-deployed-frontend-image "$STATE_RECORD")"
    NOW_IMG="$(frontend_image_id || true)"
    if [ -z "$REC_IMG" ]; then
        IMG_STATUS="norecord"
        IMG_DETAIL="no record of which image was serving when $TARGET_SHA was deployed; the image was left as it is"
    elif [ -z "$NOW_IMG" ]; then
        IMG_DETAIL="the running frontend container's image could not be read"
    elif [ "$REC_IMG" = "$NOW_IMG" ]; then
        IMG_STATUS="corresponds"
        IMG_DETAIL="the running frontend image is the one recorded when $TARGET_SHA was deployed"
    else
        IMG_STATUS="differs"
        IMG_DETAIL="$(frontend_rebuilt_detail "$(state_field installing-superproject "$STATE_RECORD")" "$TARGET_SHA")"
    fi
fi
# What 4b's build changed. Built: the image corresponds when the running
# container's image is the one the build tagged. Failed: the line above
# stands, with the failure added, and a "no record" line becomes UNKNOWN so
# that it carries the command to run on a network.
if [ "$FRONTEND_BUILD" = done ]; then
    NOW_IMG="$(frontend_image_id || true)"
    if [ -z "$NOW_IMG" ]; then
        IMG_STATUS="unknown"
        IMG_DETAIL="the frontend image was built again from the restored code, but the running frontend container's image could not be read"
    elif [ -n "$FRONTEND_BUILT_IMG" ] && [ "$NOW_IMG" = "$FRONTEND_BUILT_IMG" ]; then
        IMG_STATUS="corresponds"
        IMG_DETAIL="built again from the restored code"
    else
        IMG_STATUS="unknown"
        IMG_DETAIL="the frontend image was built again from the restored code, but the running image could not be matched with that build"
    fi
elif [ "$FRONTEND_BUILD" = failed ]; then
    [ "$IMG_STATUS" != norecord ] || IMG_STATUS="unknown"
    IMG_DETAIL="${IMG_DETAIL:+$IMG_DETAIL; }the build from the restored code failed, and it needs the npm registry"
fi

# Print one component line: <label> <status> <detail> <fix>
report_component() {
    case "$2" in
        corresponds) printf '  %-10s corresponds to the restored version (%s)\n' "$1" "$3" ;;
        differs)
            printf '  %-10s does NOT correspond: %s.\n' "$1" "$3"
            echo "      To fix: $4" ;;
        lockdiffers)
            printf '  %-10s NOT CONFIRMED: %s.\n' "$1" "$3"
            echo "      To make sure: $4" ;;
        norecord) printf '  %-10s %s.\n' "$1" "$3" ;;
        *)
            printf '  %-10s UNKNOWN: %s.\n' "$1" "$3"
            echo "      Cannot confirm it matches the restored version. If in doubt: $4" ;;
    esac
}

# ---------------------------------------------------------------------------
# What happened
# ---------------------------------------------------------------------------
echo ""
echo "=========================================="
echo " Rollback summary"
echo "=========================================="
echo "  Database:  RESTORED from $DUMP_FILE"
# With a commit recorded, step 3 either moved the code or exited: there is no
# third state to report here.
if [ "$CODE_ROLLED_BACK" -eq 1 ]; then
    echo "  Code:      restored to $TARGET_SHA"
else
    echo "  Code:      NOT changed (no pre-update commit was recorded)"
fi
report_component "Pixi env:" "$PIXI_STATUS" "$PIXI_DETAIL" "$PIXI_FIX"
[ -z "$FRONTEND_RECORD_NOTE" ] || IMG_DETAIL="${IMG_DETAIL:+$IMG_DETAIL; }$FRONTEND_RECORD_NOTE"
report_component "Frontend:" "$IMG_STATUS" "$IMG_DETAIL" "$IMG_FIX"
if [ -n "$RECORD_NOTE" ]; then
    echo "  Record:    $RECORD_NOTE"
fi
case "$SIGN_OUT" in
    done)   echo "  Sign-in:   everyone has been signed out; every session from before the rollback is ended" ;;
    unread) echo "  Sign-in:   everyone has been signed out, but sessions from before the rollback may still be valid (see above)" ;;
    *)      echo "  Sign-in:   sessions NOT ended; sessions from before the rollback may still be valid (see above)" ;;
esac
if [ "$SERVICE_OK" -eq 1 ]; then
    echo "  Service:   running ✓"
    echo ""
    if [ "$CODE_ROLLED_BACK" -ne 1 ]; then
        echo "  The database was restored but the code was not changed, so the"
        echo "  appliance is NOT confirmed to be on the previous version."
    elif [ "$PIXI_STATUS" != "corresponds" ] || [ "$IMG_STATUS" != "corresponds" ]; then
        echo "  The database and code are back on the previous version. The"
        echo "  appliance may still be running parts of the newer version (see"
        echo "  the lines above); it is not confirmed fully rolled back."
    else
        echo "  The database, code, pixi environment and frontend image all"
        echo "  correspond to the previous version."
    fi
else
    echo "  Service:   ✗ did NOT come back up"
    echo ""
    echo "  Check logs:  journalctl -u $UNIT -n 50"
fi
# The files of work done after the backup (header). The version put back is
# named only when its VERSION file gives a release before 0.5.0, whose
# colour card sets are numbered from the database alone.
RESTORED_VERSION=""
if [ "$CODE_ROLLED_BACK" -eq 1 ]; then
    RESTORED_VERSION="$(run_as_repo_owner git -C "$PROJECT_ROOT" show "$TARGET_SHA:VERSION" 2>/dev/null \
        | head -n 1 | tr -d '[:space:]')" || RESTORED_VERSION=""
fi
echo ""
echo "  Work done after the backup (pictures, colour card shots, retakes) is no"
echo "  longer in the database; its pictures and shots remain on disk."
echo "  In a volume where a colour card set was photographed or retaken after"
echo "  the backup, look at the volume's calibration folder before photographing"
if [[ "$RESTORED_VERSION" =~ ^0\.([0-4])\.[0-9]+$ ]]; then
    echo "  the next set there: the version put back ($RESTORED_VERSION) numbers the next set"
    echo "  from the database and can replace a file already on disk."
else
    echo "  the next set there: a file in it can have no row in the restored"
    echo "  database, or a row made for an earlier shot, and a version before 0.5.0"
    echo "  numbers the next set from the database and can replace a file already"
    echo "  on disk."
fi
echo ""
# The unit is back on the dtk names: the record goes last, so that an update
# to 0.3.3 starts its phase from the beginning.
if [ "$RB" -eq 1 ]; then
    if state_remove "$RENAME_RECORD"; then
        echo "  The record of the move to the captua names ($RENAME_RECORD) is removed."
    else
        echo "  ⚠ Could not remove $RENAME_RECORD; remove it by hand before the next update."
    fi
fi
