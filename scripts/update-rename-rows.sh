# shellcheck shell=bash
# Part of scripts/update.sh: the rename phase's description, its record as
# update.sh reads it, its refusals, the detection of each row's state, the
# preflight, and the rows up to finish.
# update.sh loads it with `.` from beside itself, where these lines stand in
# the run, before the pull and the rename phase move anything. Not run on
# its own.
#
# Version: 0.5.0

# Durable state (state_write, state_remove, state_sync, state_publish), in
# scripts/captua-rename.sh, sourced above: the dumps (take_dump), the stale
# partial dumps (prune_partial_dumps), the recovery state files (pre-update-SHA,
# pre-update-ref, the unresolved record and its flag, last-deployed-SHA,
# last-deployed-frontend) and the crossed install's records (below) are
# written through it. A write that fails stops the run before the step it
# guards, unless its caller says why not.

# ---------------------------------------------------------------------------
# The rename phase. A unit that still carries the dtk names (0.3.2 and
# earlier) moves to the captua names once, on its first update to this
# release, before anything else in that update reads or writes state. The
# names are in scripts/captua-names.sh. The checkout itself moves too, and
# the run goes on from its new path.
#
# The record, RENAME_RECORD, and everything the update and its rollback
# share (the names, the record's reader and writer, the file and database
# work of the rows both of them run) are in scripts/captua-rename.sh.
#
# The rows, in this order:
#   service   dtk is stopped and disabled, with dtk-secrets, so that nothing
#             starts on a reboot while the phase runs; captua is enabled
#             only by finish.
#   docker    the containers of the dtk compose project are removed (their
#             bind mounts name /var/lib/dtk: one restarted by Docker after
#             the state row would create an empty /var/lib/dtk and an empty
#             database in it), and the frontend image is tagged
#             captua-frontend; the dtk-frontend tags stay.
#   checkout  the checkout renamed to /home/pi/captua, in one rename on one
#             filesystem, with git's safe.directory entries; the run then
#             goes on from the new path (rename_reexec). After docker, so that
#             no container keeps the old path in its labels; before every row
#             that installs or records a path in the checkout (database's
#             `up -d db`, systemd's units, kiosk's login block).
#   environment
#             the pixi environment, which names the checkout's path inside,
#             removed and installed again from the lockfile. Before anything
#             can start the backend: the units stay disabled until finish.
#   state     /var/lib/dtk, /var/log/dtk and /etc/dtk renamed, each in one
#             rename on its own filesystem. Everything after reads them by
#             their new names.
#   volatile  the update page's files in /run removed (they last one boot);
#             the old update lock stays: descriptor 9 holds it.
#   settings  the DTK_ keys in .env and offsite.env rewritten to CAPTUA_,
#             and the old data and log paths in their values.
#   database  the bootstrap role renamed by ALTER ROLE through a temporary
#             superuser, with the database under the captua project on its
#             bind mount, then DATABASE_USER in .env.
#   paths     the stored paths: in one transaction, as the new role, the
#             prefix /var/lib/dtk/ replaced by /var/lib/captua/ in
#             record_images.file_path and .thumbnail_path and
#             colour_card_shots.file_path and .preview_path (a table the
#             unit's schema lacks is skipped), then storage-override.json's
#             projects_root. After database: the role is renamed and the
#             database runs under the captua project on its new bind mount.
#   systemd   the units and dtk.service.d installed under their captua
#             names from this checkout, the old ones disabled and removed.
#   files     the installed files: the helper, its sudoers file and the
#             update page from install-system-helper.sh, the others copied
#             under their new names with the names in them rewritten; the old
#             ones removed. After systemd, which creates captua.service.d.
#   kiosk     the kiosk's login block and triggerhappy's drop-in rewritten.
#   boot      the boot toggle renamed.
#   origin    the checkout's origin set to RENAME_ORIGIN.
#   finish    captua enabled where dtk was, the start flag set (the rename
#             record owns it until the install reaches starting).
# The environment row needs the network: while it or the checkout row is not
# done, the phase refuses before any change when the run is --offline or
# cannot reach the remote, and when the disk lacks the room for the install.
#
# After the phase the update runs as any update, on the new names, with
# one difference: the version before it cannot run under them, so a failure
# never puts its code back (see renamed_on_exit). The record's install line
# carries the install's step, as the crossing record's does.
# ---------------------------------------------------------------------------
# The checkout's path as the unit templates in scripts/ spell it.
RENAME_TEMPLATE_CHECKOUT="/home/pi/captua"
RENAME_PROFILE="$CAPTUA_USER_HOME/.bash_profile"
# Set from the record (rename_load): whether the phase must run, whether the
# install after it is under way, and whether this run changed anything.
RENAME_NEEDED=0
RENAMED=0
RENAME_CHANGED=0
RENAME_BEGUN=0
# This run reached the remote: a handed-over run (the previous script pulled,
# or this run's own first process did), or 0b's fetch.
RENAME_FETCHED=0
[ "$HANDOVER_IN" -ne 1 ] || RENAME_FETCHED=1
RENAME_REFUSED=0
# The unit that serves: captua, or the old unit before the phase.
SERVING_UNIT=captua



# rename_load: the record read into the RENAME_ variables. Without a record,
# the phase is needed when the unit has any of its old state, data or units.
rename_load() {
    local row
    RENAME_NEEDED=0; RENAMED=0
    for row in $RENAME_ROWS; do printf -v "RENAME_ROW_$row" '%s' pending; done
    if rename_absent "$RENAME_RECORD"; then
        if rename_present "$(captua_name_old /var/lib/captua)" \
                || rename_present "$(captua_name_old /etc/systemd/system/captua.service)"; then
            RENAME_NEEDED=1
            # Nothing renamed yet: the version serving runs as the old unit.
            SERVING_UNIT="$(captua_name_old captua.service)"
            SERVING_UNIT="${SERVING_UNIT%.service}"
        fi
        return 0
    fi
    rename_read || exit 1
    if rename_back_begun; then
        local lib co
        lib=/var/lib/captua; rename_present "$lib" || lib="$(captua_name_old /var/lib/captua)"
        co=/home/pi/captua; rename_present "$co" || co="$(captua_name_old /home/pi/captua)"
        echo "✗ A rollback of the move to the captua names is part-way ($RENAME_RECORD has"
        echo "  reverse rows begun), so this update does not run. Finish the rollback:"
        echo "      sudo $lib/rollback-update.sh --project-root=$co"
        echo "  Nothing has been changed."
        exit 1
    fi
    for row in $RENAME_ROWS; do
        if [ "$(rename_row_state "$row")" != done ]; then
            RENAME_NEEDED=1
        fi
    done
    # Every row done, and no install line yet: the phase ends by writing it.
    [ -n "$RENAME_INSTALL" ] || RENAME_NEEDED=1
    # A record past its service row: a failure from here is the rename
    # recovery's, before this run writes anything. A record no further than
    # its service row leaves the previous version the one to run.
    if rename_past_service; then
        SERVING_UNIT=captua
        if [ "$RENAME_NEEDED" -eq 1 ] || [ "$RENAME_INSTALL" != done ]; then
            RENAME_BEGUN=1
        fi
    else
        SERVING_UNIT="$(captua_name_old captua.service)"
        SERVING_UNIT="${SERVING_UNIT%.service}"
    fi
    if [ "$RENAME_NEEDED" -ne 1 ] && [ "$RENAME_INSTALL" != done ]; then
        RENAMED=1
    fi
}
# rename_refuse <line>...: print the lines and end the run, changing nothing.
rename_refuse() {
    local line
    for line in "$@"; do echo "$line"; done
    if rename_present "$RENAME_RECORD"; then
        echo "  Nothing has been changed by this run; the record ($RENAME_RECORD) is kept."
    else
        echo "  Nothing has been changed."
    fi
    RENAME_REFUSED=1
    exit 1
}

# rename_unclean <line>...: a refusal of the checks before the next row.
# Without a record nothing has changed (rename_refuse); with one, the phase
# has begun, and the run ends through the rename recovery, the unit left as
# the earlier run left it.
rename_unclean() {
    local line
    if rename_absent "$RENAME_RECORD"; then
        rename_refuse "$@"
    fi
    for line in "$@"; do echo "$line"; done
    exit 1
}

rename_volatile_paths() {
    local o
    for o in /run/captua-update-page /run/captua-update-page.lock /run/captua-update-page.wanted; do
        captua_name_old "$o"; echo
    done
}
# The installed files, one line per new name: the helper's files first.
rename_file_pairs() {
    names_of installed-file --abs | sort -t '|' -k2,2 -u
}
rename_detect() {
    local row="$1" started st old_p new_p old_i new_i oc nc oi ni f o n rc pat
    started="$(rename_row_state "$row")"
    case "$row" in
        service|finish|database|environment|paths) echo todo ;;
        checkout)
            read -r o n < <(rename_checkout_pair)
            if [ -L "$o" ]; then
                echo "mixed: $o is a symbolic link"
            elif rename_present "$o" && rename_present "$n"; then
                echo "mixed: both $o and $n exist"
            elif [ "$PROJECT_ROOT" = "$n" ] && rename_absent "$o"; then
                echo done
            elif [ "$PROJECT_ROOT" = "$o" ] && rename_absent "$n"; then
                echo todo
            else
                echo "mixed: this update runs from $PROJECT_ROOT, which is neither $o nor $n"
            fi ;;
        docker)
            read -r old_p new_p old_i new_i < <(rename_docker)
            if ! oc="$(docker ps -aq --filter "label=com.docker.compose.project=$old_p" 2>/dev/null)" \
                    || ! nc="$(docker ps -aq --filter "label=com.docker.compose.project=$new_p" 2>/dev/null)"; then
                echo "mixed: Docker does not answer (docker ps failed), so its containers cannot be counted"
                return 0
            fi
            oi="$(docker image inspect --format '{{.Id}}' "$old_i:latest" 2>/dev/null || true)"
            ni="$(docker image inspect --format '{{.Id}}' "$new_i:latest" 2>/dev/null || true)"
            if [ -n "$oc" ] && [ -n "$nc" ]; then
                echo "mixed: containers of both the $old_p and the $new_p compose projects exist"
            elif [ -n "$oi" ] && [ -n "$ni" ] && [ "$oi" != "$ni" ] && [ "$started" != started ]; then
                echo "mixed: $old_i:latest and $new_i:latest are different images"
            elif [ -n "$oc" ] || { [ -n "$oi" ] && [ -z "$ni" ]; }; then
                echo todo
            else
                echo done
            fi ;;
        state) rename_state_pairs | rename_pairs_state "$started" "$(captua_name_old /var/lib/captua)" ;;
        volatile)
            st=done
            while IFS= read -r f; do
                if rename_present "$f"; then st=todo; fi
            done < <(rename_volatile_paths)
            echo "$st" ;;
        settings)
            rc=0; st="$(rename_path_map | rename_py env check "$PROJECT_ROOT/.env" \
                    "$(captua_name_old /var/lib/captua)/offsite.env" /var/lib/captua/offsite.env 2>&1)" || rc=$?
            if [ "$rc" -eq 3 ]; then
                echo "mixed: a setting is under both its DTK_ and its CAPTUA_ name, with different values: $st"
            elif [ "$rc" -ne 0 ]; then
                echo "mixed: the settings files could not be read ($(printf '%s' "$st" | tail -n 1))"
            else
                echo "$st"
            fi ;;
        systemd) rename_unit_pairs | rename_pairs_state "$started" ;;
        files) rename_file_pairs | rename_pairs_state "$started" ;;
        kiosk)
            st=done
            for f in "$RENAME_PROFILE|$(captua_name_old /boot/firmware/captua-no-kiosk)" \
                    "$RENAME_PROFILE|$(captua_name_old /home/pi/captua)/" \
                    "$RENAME_THD_DROPIN|$(captua_name_old /usr/local/sbin/captua-thd-sync)"; do
                rename_present "${f%%|*}" || continue
                rc=0; grep -qF -- "${f#*|}" "${f%%|*}" 2>/dev/null || rc=$?
                case "$rc" in
                    0) st=todo ;;
                    1) ;;
                    *) echo "mixed: ${f%%|*} could not be read"; return 0 ;;
                esac
            done
            echo "$st" ;;
        boot) rename_boot_pair | rename_pairs_state "$started" ;;
        origin) echo todo ;;
    esac
}

# ── Before the phase: what refuses it, with nothing changed. ───────────────
rename_preflight() {
    local old_etc old_lib f row st pair flagged rc changed o n
    old_etc="$(captua_name_old /etc/captua)"
    old_lib="$(captua_name_old /var/lib/captua)"
    # The checkout is the commit this run installs, as committed: no index
    # entry hides a change (assume-unchanged, skip-worktree), and the tracked
    # files and the index equal HEAD, by the --no-pull check's definitions
    # (flagged_index_entries, tracked_files_modified). Every way into the
    # phase passes here, before its next row.
    rc=0; flagged="$(flagged_index_entries)" || rc=$?
    if [ "$rc" -ne 0 ] || [ -n "$flagged" ]; then
        rename_unclean "✗ The move to the captua names does not start: tracked files are marked" \
            "  assume-unchanged or skip-worktree (or the index could not be read), so git" \
            "  does not report changes to them. The files (a lowercase tag is" \
            "  assume-unchanged, S is skip-worktree):" \
            "$(printf '%s\n' "$flagged" | sed 's/^/      /')" \
            "  Clear the flag on each file, look at what git then reports, and run this" \
            "  again:" \
            "      sudo -u $REPO_USER git -C $PROJECT_ROOT update-index --no-assume-unchanged --no-skip-worktree <file>"
    fi
    rc=0; tracked_files_modified || rc=$?
    if [ "$rc" -ne 0 ]; then
        changed="$( { run_as_repo_owner git -C "$PROJECT_ROOT" diff HEAD --name-only; run_as_repo_owner git -C "$PROJECT_ROOT" diff --cached HEAD --name-only; } 2>/dev/null | sort -u)"
        rename_unclean "✗ The move to the captua names does not start: the checkout has modified" \
            "  tracked files (changed or staged), or this could not be read:" \
            "$(printf '%s\n' "${changed:-(could not be listed)}" | sed 's/^/      /')" \
            "  See: sudo -u $REPO_USER git -C $PROJECT_ROOT status --short"
    fi
    # The backups directory, under whichever name it has now: what step 1's
    # secure_backup_dir refuses, refused here instead.
    f="$BACKUP_DIR"
    if rename_absent "$f" && rename_present "$(rename_old_path "$f")"; then f="$(rename_old_path "$f")"; fi
    if [ -L "$f" ]; then
        rename_unclean "✗ $f is a symbolic link. The pre-update backups hold password hashes" \
            "  and must be in a directory of their own. Move the link aside and run this again."
    elif [ -e "$f" ] && [ ! -d "$f" ]; then
        rename_unclean "✗ $f exists and is not a directory. Move it aside and run this again."
    fi
    for f in "$old_etc/crossing" /etc/captua/crossing; do
        if rename_present "$f"; then
            rename_refuse "✗ $f, a crossing record, exists: this unit has not finished crossing" \
                "  to the merged layout. This unit takes 0.3.1 first, then this update."
        fi
    done
    for f in "$old_etc/rollback-across-merge" /etc/captua/rollback-across-merge; do
        if rename_present "$f" && [ "$(sed -n 's/^step //p' "$f" 2>/dev/null | head -n 1)" != done ]; then
            rename_refuse "✗ $f, a rollback across the merge that has not finished, exists." \
                "  This unit takes 0.3.1 first, then this update."
        fi
    done
    for f in "$old_lib/backups/unresolved-deployment" "$old_etc/unresolved-deployment"; do
        if rename_present "$f"; then
            rename_refuse "✗ $f exists: an earlier update was left unresolved, so this update" \
                "  will not run. It recorded:" \
                "$(sed 's/^/      /' "$old_lib/backups/unresolved-deployment" 2>/dev/null || echo '      (no record)')" \
                "  Resolve it with the rollback that record names, then run this again."
        fi
    done
    # The phase moves the standard data directory only. A DATA_DIR set to
    # another, under either key, in .env or in offsite.env (which the backend
    # reads too, and above .env), refuses; the message names the file and
    # the key.
    rc=0; f="$(rename_data_dir_refusals 2>&1)" || rc=$?
    if [ "$rc" -ne 0 ]; then
        rename_refuse "✗ The data directory's setting cannot be checked: ${f:-the check failed}." \
            "  The move to the captua names does not go on without it."
    fi
    if [ -n "$f" ]; then
        rename_refuse "✗ A line that names DATA_DIR is not one the move to the captua names accepts:" \
            "$(printf '%s\n' "$f" | sed 's/^/      /')" \
            "  It moves only the standard data directory. The accepted lines are, exactly:" \
            "      [export ]CAPTUA_DATA_DIR=$(captua_name_old /var/lib/captua)  (or DTK_DATA_DIR, or /var/lib/captua," \
            "      with or without one trailing slash, and in one pair of quotes or none)" \
            "  Change or remove the line, then run this again."
    fi
    # A journal of an operation the backend has not finished holds absolute
    # paths under the data directory's old name. Refused here, while the
    # backend may still run, and again once it is stopped (rename_phase,
    # after the service row): the stop can interrupt an operation.
    if f="$(rename_journal_found)"; then
        RENAME_JOURNAL="$f"
        rename_refuse "$(rename_journal_lines "$f")"
    fi
    # The role the database row renames, as this run read DATABASE_USER from
    # .env: the old role or the new one, a plain role name.
    if [ "$(rename_row_state database)" != done ]; then
        pair="$(names_of db-role | head -n 1)"
        if ! printf '%s\n' "$DATABASE_USER" | grep -Eqx '[A-Za-z_][A-Za-z0-9_]*' \
                || { [ "$DATABASE_USER" != "${pair%%|*}" ] && [ "$DATABASE_USER" != "${pair#*|}" ]; }; then
            rename_refuse "✗ DATABASE_USER in $PROJECT_ROOT/.env is '$DATABASE_USER'; the move to the" \
                "  captua names renames the role ${pair%%|*} to ${pair#*|} and knows no other." \
                "  Find out which role this unit's database uses before going on."
        fi
    fi
    # Stored paths under the checkout's old path are not rewritten; none is
    # expected, and any refuses. Counted here when the database answers (the
    # old stack running), otherwise by the paths row before its transaction.
    # So are values that would not fit their column once rewritten (the new
    # prefix is three characters longer). Deferred to the paths row only
    # when no container of the old database runs; a listing or a query that
    # fails refuses.
    if [ "$(rename_row_state paths)" != done ]; then
        rc=0; changed="$(rename_checkout_paths_count before 2>&1)" || rc=$?
        [ "$rc" -ne 3 ] || changed=""
        case "$rc" in
            0) ;;
            3) changed=0 ;;
            4) rename_refuse "✗ Could not list the containers (docker ps failed), so the stored paths" \
                   "  cannot be counted before the move to the captua names." ;;
            *) rename_refuse "✗ Could not count the stored paths in the database before the move to the" \
                   "  captua names: ${changed:-the query failed}." ;;
        esac
        if [ -n "$changed" ] && [ "$changed" != 0 ]; then
            rename_refuse "✗ $changed stored image path(s) in the database begin with the checkout's path," \
                "  $(captua_name_old /home/pi/captua)/, which the move to the captua names does not rewrite." \
                "  Find out where those files are before going on."
        fi
        rc=0; changed="$(rename_paths_overflow before 2>&1)" || rc=$?
        case "$rc" in
            0|3) ;;
            4) rename_refuse "✗ Could not list the containers (docker ps failed), so the stored paths" \
                   "  cannot be checked before the move to the captua names." ;;
            *) rename_refuse "✗ Could not count the stored paths in the database before the move to the" \
                   "  captua names: ${changed:-the query failed}." ;;
        esac
        if [ "$rc" -eq 0 ] && [ -n "$changed" ]; then
            rename_refuse "✗ Stored image paths would pass their column's length once their prefix" \
                "  becomes /var/lib/captua/, which is three characters longer:" \
                "$(printf '%s\n' "$changed" | sed 's/^/      /')" \
                "  Shorten those paths (rename the project or volume) before going on."
        fi
    fi
    # Every row's state, before anything changes.
    for row in $RENAME_ROWS; do
        [ "$(rename_row_state "$row")" != done ] || continue
        st="$(rename_detect "$row")"
        case "$st" in
            mixed:*)
                if [ "$row" = settings ]; then
                    rename_refuse "✗ The move to the captua names cannot go on at its $row row: ${st#mixed: }." \
                        "  Decide which value this unit should keep, delete one of the two lines by hand," \
                        "  then run the update again."
                fi
                rename_refuse "✗ The move to the captua names cannot go on at its $row row: ${st#mixed: }." \
                    "  Find out which of the two holds this unit's data and remove the other," \
                    "  then run this again." ;;
        esac
    done
    if [ "$(rename_row_state checkout)" != done ]; then
        read -r o n < <(rename_checkout_pair)
        if rename_present "$o" && ! rename_py samefs "$o" "$n"; then
            rename_refuse "✗ $o is not on the filesystem of $(dirname "$n"), so it cannot be" \
                "  renamed to $n in one step."
        fi
    fi
    # The pixi environment is installed again at the new path (the move
    # leaves it naming the old one), which needs the internet and room.
    if [ "$(rename_row_state checkout)" != done ] || [ "$(rename_row_state environment)" != done ]; then
        if [ "$OFFLINE" -eq 1 ]; then
            rename_refuse "✗ This update moves the checkout to $(rename_checkout_pair | cut -d' ' -f2) and installs" \
                "  the backend's environment there again, which needs the internet, and this" \
                "  run is --offline. Run it again on a network."
        fi
        if [ "$RENAME_FETCHED" -ne 1 ]; then
            if ! run_as_repo_owner git -C "$PROJECT_ROOT" fetch origin >/dev/null 2>&1; then
                rename_refuse "✗ Could not reach the remote to fetch. This update moves the checkout and" \
                    "  installs the backend's environment again, which needs the internet." \
                    "  Run it again on a network."
            fi
            RENAME_FETCHED=1
        fi
        rename_disk_check
    fi
    if [ "$(rename_row_state state)" != done ]; then
        while IFS= read -r pair; do
            rename_present "${pair%%|*}" || continue
            if [ -L "${pair%%|*}" ]; then
                rename_refuse "✗ ${pair%%|*} is a symbolic link; the move to the captua names renames" \
                    "  a directory, not a link."
            fi
            if ! rename_py samefs "${pair%%|*}" "${pair#*|}"; then
                rename_refuse "✗ ${pair%%|*} is not on the filesystem of $(dirname "${pair#*|}"), so it" \
                    "  cannot be renamed to ${pair#*|} in one step."
            fi
        done < <(rename_state_pairs)
    fi
}

# ── The rows' work. Each is idempotent: it finishes what a run cut off
# began. ────────────────────────────────────────────────────────────────────
# rename_unit_state <unit>: stopped (the unit inactive or failed, with no
# main PID, and no backend process), running, or unknown when a check itself
# fails. The wait and the exit report both use it.
rename_unit_state() {
    local u="$1" state pid rc
    state="$(systemctl show "$u" -p ActiveState --value 2>/dev/null)" || { echo unknown; return 0; }
    pid="$(systemctl show "$u" -p MainPID --value 2>/dev/null)" || { echo unknown; return 0; }
    case "$state" in inactive|failed|"") ;; *) echo running; return 0 ;; esac
    { [ -z "$pid" ] || [ "$pid" = 0 ]; } || { echo running; return 0; }
    rc=0; pgrep -f '[u]vicorn app[.]main:app' >/dev/null 2>&1 || rc=$?
    case "$rc" in
        0) echo backend ;;
        1) echo stopped ;;
        *) echo unknown ;;
    esac
}
rename_old_unit_wait() {
    local i
    for i in $(seq 1 30); do
        [ "$(rename_unit_state "$1")" != stopped ] || return 0
        sleep 2
    done
    return 1
}
rename_do_service() {
    local main secrets page u
    main="$(captua_name_old captua.service)"
    secrets="$(captua_name_old captua-secrets.service)"
    page="$(captua_name_old captua-update-page.service)"
    systemctl stop "$page" 2>/dev/null || true
    systemctl stop "$main" 2>/dev/null || true
    systemctl stop captua.service 2>/dev/null || true
    for u in "$main" "$secrets"; do
        case "$(rename_unit_enabled "$u")" in
            disabled) continue ;;
            unknown) echo "✗ Could not read whether $u is enabled (systemctl is-enabled failed)."; return 1 ;;
        esac
        if ! systemctl disable "$u" >/dev/null 2>&1 || [ "$(rename_unit_enabled "$u")" != disabled ]; then
            echo "✗ Could not disable $u; the move to the captua names does not go on"
            echo "  while it would start on a reboot."
            return 1
        fi
    done
    if ! rename_old_unit_wait "$main" || ! rename_old_unit_wait captua.service; then
        echo "✗ The backend did not stop ($main is still active, or a uvicorn process"
        echo "  survives); the move to the captua names does not go on beside it."
        return 1
    fi
}
rename_do_docker() {
    local old_p new_p old_i new_i oi ni left
    read -r old_p new_p old_i new_i < <(rename_docker)
    # A Docker that does not answer is not one with no containers: every
    # listing below must succeed for the row to pass.
    if ! docker ps -q >/dev/null 2>&1; then
        echo "✗ Docker does not answer (docker ps failed), so the containers of the"
        echo "  $old_p compose project cannot be removed or counted."
        return 1
    fi
    docker compose -p "$old_p" down --remove-orphans >/dev/null 2>&1 || true
    if ! left="$(docker ps -aq --filter "label=com.docker.compose.project=$old_p" 2>/dev/null)"; then
        echo "✗ Docker does not answer (docker ps failed) after removing the $old_p containers."
        return 1
    fi
    if [ -n "$left" ]; then
        echo "✗ The containers of the $old_p compose project could not all be removed:"
        docker ps -a --filter "label=com.docker.compose.project=$old_p" --format '    {{.Names}}  ({{.Status}})' 2>/dev/null || true
        return 1
    fi
    oi="$(docker image inspect --format '{{.Id}}' "$old_i:latest" 2>/dev/null || true)"
    ni="$(docker image inspect --format '{{.Id}}' "$new_i:latest" 2>/dev/null || true)"
    if [ -n "$oi" ] && [ -z "$ni" ]; then
        docker tag "$oi" "$new_i:latest" || { echo "✗ Could not tag $oi as $new_i:latest."; return 1; }
    fi
}
rename_do_state() { rename_move_state fwd; }
rename_do_volatile() {
    local f
    while IFS= read -r f; do
        rename_present "$f" || continue
        rm -rf "$f" || { echo "✗ Could not remove $f."; return 1; }
    done < <(rename_volatile_paths)
}
rename_do_settings() {
    rename_path_map | rename_py env apply "$PROJECT_ROOT/.env" /var/lib/captua/offsite.env
}
rename_do_database() {
    local old new
    read -r old new < <(rename_roles)
    echo "    Starting the database under the new compose project..."
    rename_db_up || return 1
    rename_role_move "$old" "$new"
}
# rename_unit_source <new path>: the file in this checkout a unit is
# installed from; empty for one copied from its old file.
rename_unit_source() {
    case "$1" in
        /etc/systemd/system/captua.service) echo "$SCRIPT_DIR/captua.service" ;;
        /etc/systemd/system/captua-secrets.service) echo "$SCRIPT_DIR/captua-secrets.service" ;;
        /etc/systemd/system/captua-mdns-alias.service) echo "$SCRIPT_DIR/captua-mdns-alias.service" ;;
        /etc/systemd/system/captua.service.d/unresolved.conf) echo "$SCRIPT_DIR/captua-unresolved.conf" ;;
        /etc/systemd/system/captua.service.d/update-page.conf) echo "$SCRIPT_DIR/captua-update-page.conf" ;;
    esac
}
rename_install_one() {   # rename_install_one <old> <new>
    local src f
    if [ -d "$1" ] && [ ! -L "$1" ]; then
        mkdir -p "$2" && chmod 0755 "$2" || return 1
        for f in "$1"/* "$1"/.[!.]*; do
            rename_present "$f" || continue
            rename_install_one "$f" "$2/$(basename "$f")" || return 1
        done
        return 0
    fi
    src="$(rename_unit_source "$2")"
    if [ -n "$src" ]; then
        rename_py install "$src" "$2" 0644 "$PROJECT_ROOT" "$RENAME_TEMPLATE_CHECKOUT"
    else
        rename_text_map | rename_py copymap "$1" "$2"
    fi
}
rename_do_systemd() {
    local pair o n u
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        rename_present "$o" || continue
        rename_install_one "$o" "$n" || { echo "✗ Could not install $n."; return 1; }
    done < <(rename_unit_pairs)
    # Enabled as the old ones were, but captua itself only by finish.
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        case ",$RENAME_ENABLED," in *",$o,"*) ;; *) continue ;; esac
        systemctl disable "$o" >/dev/null 2>&1 || true
        [ "$n" = captua.service ] || systemctl enable "$n" >/dev/null 2>&1 \
            || { echo "✗ Could not enable $n."; return 1; }
    done < <(rename_unit_names)
    while IFS= read -r pair; do
        o="${pair%%|*}"
        rename_present "$o" || continue
        rm -rf "$o" || { echo "✗ Could not remove $o."; return 1; }
        echo "    $o → ${pair#*|}"
    done < <(rename_unit_pairs)
    systemctl daemon-reload
    # shellcheck disable=SC2046
    rename_forget_units $(rename_unit_names | cut -d'|' -f1)
}
rename_do_files() {
    local pair o n helper=0
    while IFS= read -r pair; do
        if rename_helper_new "${pair#*|}" && rename_present "${pair%%|*}"; then helper=1; fi
    done < <(names_of installed-file --abs)
    if [ "$helper" -eq 1 ]; then
        "$SCRIPT_DIR/install-system-helper.sh" || { echo "✗ install-system-helper.sh failed."; return 1; }
    fi
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        rename_present "$o" || continue
        if ! rename_helper_new "$n" && rename_absent "$n"; then
            rename_install_one "$o" "$n" || { echo "✗ Could not install $n."; return 1; }
        fi
        rm -rf "$o" || { echo "✗ Could not remove $o."; return 1; }
        echo "    $o → $n"
    done < <(names_of installed-file --abs)
}
rename_do_kiosk() {
    local o n
    o="$(captua_name_old /boot/firmware/captua-no-kiosk)"
    if [ -f "$RENAME_PROFILE" ]; then
        rename_py sub "$RENAME_PROFILE" "$o" /boot/firmware/captua-no-kiosk || return 1
        # The kiosk's start line: the checkout where it is now.
        rename_py sub "$RENAME_PROFILE" "$(captua_name_old /home/pi/captua)/" /home/pi/captua/ || return 1
    fi
    o="$(captua_name_old /usr/local/sbin/captua-thd-sync)"
    if [ -f "$RENAME_THD_DROPIN" ]; then
        rename_py sub "$RENAME_THD_DROPIN" "$o" /usr/local/sbin/captua-thd-sync || return 1
    fi
}
rename_do_boot() {
    local o
    o="$(captua_name_old /boot/firmware/captua-no-kiosk)"
    rename_present "$o" || return 0
    rename_py rename "$o" /boot/firmware/captua-no-kiosk
}
rename_do_origin() {
    local url
    # As configured: get-url would apply an insteadOf rewrite (NEH-217).
    url="$(run_as_repo_owner git -C "$PROJECT_ROOT" config --get remote.origin.url 2>/dev/null || true)"
    if rename_origin_is_old "$url"; then
        run_as_repo_owner git -C "$PROJECT_ROOT" remote set-url origin "$RENAME_ORIGIN" \
            || { echo "✗ Could not set the checkout's origin to $RENAME_ORIGIN."; return 1; }
        echo "    origin → $RENAME_ORIGIN"
    elif [ "$url" != "$RENAME_ORIGIN" ]; then
        echo "    origin left as it is: $url"
    fi
}
rename_do_finish() {
    local alias
    # The start flag first, durably, with its drop-in: captua is enabled only
    # once it cannot start on a reboot. The flag stays until the install after
    # the phase reaches starting.
    if ! { mkdir -p "$UNRESOLVED_FLAG_DIR" && chmod 0700 "$UNRESOLVED_FLAG_DIR" \
            && state_write 600 "$UNRESOLVED_FLAG" "" && ensure_unresolved_dropin; }; then
        echo "✗ Could not set the start flag $UNRESOLVED_FLAG."
        return 1
    fi
    # The drop-in is written by ensure_unresolved_dropin with plain writes:
    # on disk, with the flag, before anything can start captua.
    sync
    rename_kill_point finish:between
    case ",$RENAME_ENABLED," in
        *",$(captua_name_old captua.service),"*)
            systemctl enable captua.service >/dev/null 2>&1 || { echo "✗ Could not enable captua."; return 1; } ;;
    esac
    alias="$(captua_name_old captua-mdns-alias.service)"
    case ",$RENAME_ACTIVE," in
        *",$alias,"*) systemctl restart captua-mdns-alias.service >/dev/null 2>&1 || true ;;
    esac
}

