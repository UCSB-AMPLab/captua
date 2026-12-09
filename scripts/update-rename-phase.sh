# shellcheck shell=bash
# Part of scripts/update.sh: the rename phase's checkout and environment
# rows, the re-exec from the moved checkout, the journals that stop it, the
# phase itself, what the EXIT trap does after it, and the values a
# handed-over run takes over.
# update.sh loads it with `.` from beside itself, where these lines stand in
# the run, before the pull and the rename phase move anything. Not run on
# its own.
#
# Version: 0.5.0

# rename_run_dir: the scripts directory of the checkout as it is now, for the
# command a stop message gives.
rename_run_dir() {
    local o n
    read -r o n < <(rename_checkout_pair)
    if rename_absent "$o" && [ -e "$n/scripts/update.sh" ]; then
        printf '%s' "$n/scripts"
    else
        printf '%s' "$SCRIPT_DIR"
    fi
}
# The checkout row: one rename on one filesystem, then git's safe.directory
# entries naming /home/pi/dtk (root's and the checkout owner's global
# configuration). The run then goes on from the new path (rename_reexec).
RENAME_MOVED=0
rename_do_checkout() {
    local o n
    read -r o n < <(rename_checkout_pair)
    if rename_present "$o"; then
        rename_absent "$n" || { echo "✗ Both $o and $n exist."; return 1; }
        rename_py rename "$o" "$n" || { echo "✗ Could not rename $o to $n."; return 1; }
        RENAME_MOVED=1
        echo "    $o → $n"
    fi
    local root=0 owner=0
    if [ -z "$RENAME_SAFEDIR" ]; then
        if rename_safe_has "$o"; then root=1; fi
        if rename_safe_has "$o" run_as_repo_owner; then owner=1; fi
        RENAME_SAFEDIR="root=$root,owner=$owner"
        rename_write || return 1
    fi
    case ",$RENAME_SAFEDIR," in *",root=1,"*) root=1 ;; *) root=0 ;; esac
    case ",$RENAME_SAFEDIR," in *",owner=1,"*) owner=1 ;; *) owner=0 ;; esac
    rename_safe_directory "$root" "$o" "$n" || { echo "✗ Could not update git's safe.directory for root."; return 1; }
    rename_safe_directory "$owner" "$o" "$n" run_as_repo_owner || { echo "✗ Could not update git's safe.directory for $REPO_USER."; return 1; }
}
# The environment row: the environment the move left, which names /home/pi/dtk
# in its scripts and libraries (and which `pixi install` reports as
# installed and does not relink), removed and installed again from the
# lockfile, unchanged (--locked). What the old environment held beyond the
# lockfile (the camera link, a python-gphoto2 built from source) is recorded
# first and given back by scripts/provision-backend-env.sh, the steps
# setup.sh runs, before the row is done.
rename_do_environment() {
    local envs="$PROJECT_ROOT/backend/.pixi/envs" wheel tag
    # What the environment holds beyond its lockfile, read before it goes and
    # recorded, so that a run cut after the removal still knows.
    if [ -z "$RENAME_ENV_PTH" ] && rename_present "$envs"; then
        RENAME_ENV_KB="$(du -sk "$envs" 2>/dev/null | cut -f1)"
        RENAME_ENV_PTH=no
        if ls "$envs"/default/lib/python3*/site-packages/system-packages.pth >/dev/null 2>&1; then
            RENAME_ENV_PTH=yes
        fi
        RENAME_ENV_GPHOTO2=none
        wheel="$(ls "$envs"/default/lib/python3*/site-packages/gphoto2-*.dist-info/WHEEL 2>/dev/null | head -n 1)"
        if [ -n "$wheel" ]; then
            tag="$(sed -n 's/^Tag: *//p' "$wheel" | head -n 1)"
            case "$tag" in
                *manylinux*|*musllinux*) RENAME_ENV_GPHOTO2=wheel ;;
                *linux_*) RENAME_ENV_GPHOTO2=source ;;
                *) RENAME_ENV_GPHOTO2=wheel ;;
            esac
        fi
        rename_write || return 1
    fi
    if rename_present "$envs"; then
        rm -rf "$envs" || { echo "✗ Could not remove $envs."; return 1; }
    fi
    rename_kill_point environment:removed
    echo "    installing the backend's environment at $PROJECT_ROOT/backend..."
    ( cd "$PROJECT_ROOT/backend" && run_as_user "$PIXI_BIN" install --locked ) \
        || { echo "✗ pixi install failed at $PROJECT_ROOT/backend."; return 1; }
    rename_kill_point environment:installed
    # What the old environment had beyond the lockfile, given back before the
    # row is done; a step that cannot be redone fails the row.
    if [ "$RENAME_ENV_PTH" = yes ]; then
        run_as_user "$SCRIPT_DIR/provision-backend-env.sh" --camera-link \
            || { echo "✗ Could not link the system camera libraries into the environment."; return 1; }
    fi
    if [ "$RENAME_ENV_GPHOTO2" = source ]; then
        run_as_user "$SCRIPT_DIR/provision-backend-env.sh" --gphoto2-source \
            || { echo "✗ Could not build python-gphoto2 from source in the environment."; return 1; }
    fi
}
# rename_reexec: the run goes on in the update.sh of the moved checkout, by
# exec in this process, as at the hand-over (hand_over): the locks stay on
# descriptors 9 and 8, the trap is the new script's, and the marker carries
# what this run knows. Nothing after this uses /home/pi/dtk.
rename_reexec() {
    local n to
    read -r _ n < <(rename_checkout_pair)
    to="$(run_as_repo_owner git -C "$n" rev-parse HEAD 2>/dev/null || true)"
    export CAPTUA_UPDATE_HANDOVER="$HANDOVER_VERSION" \
        CAPTUA_UPDATE_HANDOVER_PID="$$" \
        CAPTUA_UPDATE_HANDOVER_ROOT="$n" \
        CAPTUA_UPDATE_HANDOVER_FROM="${PRE_HEAD:-$to}" \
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
        CAPTUA_UPDATE_HANDOVER_MODS_DIR="$MODS_DIR" \
        CAPTUA_RENAME_REEXEC="$n" \
        CAPTUA_RENAME_REEXEC_PID="$$"
    echo "→ The checkout is at $n; this update goes on from there."
    shopt -s execfail
    exec "$BASH" "$n/scripts/update.sh" "${ORIG_ARGS[@]}"
    echo "✗ Could not start $n/scripts/update.sh."
    exit 1
}
# rename_reexec_accept: the rest of the re-exec marker's checks, once the
# record is read: the old checkout is gone and the record says the checkout
# row is done.
rename_reexec_accept() {
    local o n why=""
    [ "$RENAME_REEXEC_IN" -eq 1 ] || return 0
    read -r o n < <(rename_checkout_pair)
    if rename_present "$o"; then
        why="$o still exists"
    elif [ "$(rename_row_state checkout)" != done ]; then
        why="the record does not say the checkout was moved"
    fi
    if [ -n "$why" ]; then
        echo "✗ This run carries the rename phase's re-exec marker, but it is not a re-exec"
        echo "  of this update: $why."
        exit 1
    fi
    unset CAPTUA_RENAME_REEXEC CAPTUA_RENAME_REEXEC_PID
}

# rename_data_dirs: the data directory, under both names. The phase moves
# only the standard one: rename_preflight refuses a DATA_DIR set to any
# other (rename_data_dir_refusals).
rename_data_dirs() {
    printf '%s\n' "$(captua_name_old /var/lib/captua)" /var/lib/captua
}
RENAME_JOURNALS="project-rename.journal adopt-captures.journal volume-layout.journal volume-layout.sidecars"
# rename_data_dir_refusals: "<file>, line <n>" for each line of .env or
# offsite.env (at either name of the data directory) that holds the text
# DATA_DIR, is not a comment, and is not one of the accepted forms
# (RENAME_PY datadir); exit 2 when a file cannot be read.
rename_data_dir_refusals() {
    local old_lib
    old_lib="$(captua_name_old /var/lib/captua)"
    rename_py datadir "$old_lib" /var/lib/captua \
        "$PROJECT_ROOT/.env" "$old_lib/offsite.env" /var/lib/captua/offsite.env
}
# rename_journal_found: prints the first journal found in the data
# directory, under either name; non-zero when there is none.
rename_journal_found() {
    local d f
    while IFS= read -r d; do
        for f in $RENAME_JOURNALS; do
            if rename_present "$d/$f"; then printf '%s' "$d/$f"; return 0; fi
        done
    done < <(rename_data_dirs)
    return 1
}
rename_journal_lines() {
    echo "✗ $1 exists: the backend has not finished an operation that it records"
    echo "  there with absolute paths, which the move to the captua names would leave"
    echo "  pointing at the old data directory, so this update does not go on."
}
# rename_journal_advice: what clears the journal, said at the end of the run,
# once the code is where the run leaves it: the previous version's (its
# backend can finish the operation), or this release's (it cannot run under
# the old names, and the previous version cannot be started from it).
RENAME_JOURNAL=""
rename_journal_advice() {
    local head name
    [ -n "$RENAME_JOURNAL" ] || return 0
    name="$(basename "$RENAME_JOURNAL")"
    head="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"
    echo ""
    if [ -n "$RESTORE_SHA" ] && [ "$head" = "$RESTORE_SHA" ]; then
        echo "  The journal is $RENAME_JOURNAL. The backend of the previous version"
        echo "  clears the journal when it starts: it finishes or undoes the operation. $(rename_journal_help "$name")"
        echo "  To have it do so now, and then to go on:"
        echo "      sudo systemctl restart $SERVING_UNIT"
        echo "  then, once $RENAME_JOURNAL is gone, run the update again:"
        echo "      sudo $SCRIPT_DIR/update.sh"
    else
        echo "  The journal is $RENAME_JOURNAL. This checkout holds ${head:-(unreadable)}, which runs"
        echo "  only under the captua names: the previous version cannot be started from this checkout,"
        echo "  and only that version's backend can finish or undo what the journal records."
        echo "  To have it do so, put its code back and restart its backend, whose start runs"
        echo "  the recovery:"
        echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT checkout ${RESTORE_SHA:-<the deployed commit>}"
        if [ "$(rename_unit_enabled "$SERVING_UNIT")" != enabled ]; then
            echo "      sudo systemctl enable $SERVING_UNIT"
        fi
        echo "      sudo systemctl restart $SERVING_UNIT"
        echo "  Once $RENAME_JOURNAL is gone, check this release out again and run its update:"
        echo "      sudo -u $REPO_USER git -C $PROJECT_ROOT checkout ${head:-<this commit>}"
        echo "      sudo $PROJECT_ROOT/scripts/update.sh --no-pull"
        echo "  $(rename_journal_help "$name")"
    fi
}
# rename_journal_help <name>: when the backend keeps that journal.
rename_journal_help() {
    case "$1" in
        project-rename.journal)
            echo "It keeps a project rename's journal when the rename would land on another project's"
            echo "  directory (logged as project_rename_not_completed), for repair by hand." ;;
        adopt-captures.journal)
            echo "It keeps an adoption's journal when it can neither finish nor undo it (the records are"
            echo "  split, a row contradicts the files, a file is at both paths or at neither); the system"
            echo "  log then says what needs repair." ;;
        volume-layout.journal)
            echo "It completes a volume layout batch only with the storage the journal names active;"
            echo "  otherwise it keeps the journal and does not serve." ;;
        volume-layout.sidecars)
            echo "It keeps the sidecar list while a sidecar still cannot follow its master; its log names it." ;;
    esac
}
rename_do_paths() { rename_paths_move fwd; }

# rename_phase: the phase, from the first row not done.
rename_phase() {
    local row pair u enabled="" active="" st f
    rename_preflight
    if rename_absent "$RENAME_RECORD"; then
        RENAME_FROM="${RESTORE_SHA:-}"
        [ -n "$RENAME_FROM" ] || RENAME_FROM="$(tr -d '[:space:]' < "$(captua_name_old /var/lib/captua)/backups/last-deployed-SHA" 2>/dev/null || true)"
        [ -n "$RENAME_FROM" ] || RENAME_FROM="$(tr -d '[:space:]' < "$LAST_DEPLOYED_SHA_FILE" 2>/dev/null || true)"
        RENAME_ROLE="$DATABASE_USER"
        RENAME_ORIGIN_OLD="$(run_as_repo_owner git -C "$PROJECT_ROOT" config --get remote.origin.url 2>/dev/null || true)"
        while IFS= read -r pair; do
            u="${pair%%|*}"
            # A unit with no file installed (the update page's, which is
            # transient) is not enabled; one whose state cannot be read
            # refuses, before the record is written.
            if rename_present "/etc/systemd/system/$u"; then
                case "$(rename_unit_enabled "$u")" in
                    enabled) enabled="$enabled${enabled:+,}$u" ;;
                    unknown) rename_refuse "✗ Could not read whether $u is enabled (systemctl is-enabled failed)." ;;
                esac
            fi
            if systemctl is-active --quiet "$u" 2>/dev/null; then active="$active${active:+,}$u"; fi
        done < <(rename_unit_names)
        RENAME_ENABLED="$enabled"; RENAME_ACTIVE="$active"
        RENAME_FILES="$( { rename_checkout_pair | tr ' ' '|'; rename_state_pairs; rename_unit_pairs; names_of installed-file --abs; rename_boot_pair; } \
            | while IFS= read -r pair; do
                if rename_present "${pair%%|*}"; then printf '%s\n' "${pair%%|*}"; fi
            done | sort -u)"$'\n'
        echo "→ Moving this unit to the captua names (record: $RENAME_RECORD)..."
        rename_write || exit 1
    else
        echo "→ Moving this unit to the captua names, from the record $RENAME_RECORD..."
    fi
    for row in $RENAME_ROWS; do
        [ "$(rename_row_state "$row")" != done ] || continue
        st="$(rename_detect "$row")"
        case "$st" in
            mixed:*) echo "✗ The move to the captua names stopped at its $row row: ${st#mixed: }."; exit 1 ;;
        esac
        # The old unit serves until the service row has stopped it: a refusal
        # or failure before then reports on it (backend_healthy, the hints).
        [ "$row" = service ] || SERVING_UNIT=captua
        rename_set_row "$row" started || exit 1
        echo "  • $row"
        if ! "rename_do_$row"; then
            echo "✗ The move to the captua names stopped at its $row row."
            exit 1
        fi
        rename_kill_point "rename:$row"
        # The row's own writes (renames, installs, removals, under /etc, /usr,
        # /var and /boot) on disk before the record says done: sync flushes
        # every filesystem.
        sync
        rename_set_row "$row" done || exit 1
        # The backend is stopped (the service row checks it): a journal now is
        # one no request can still write, and the last row that starting the
        # previous version undoes is behind.
        if [ "$row" = service ] && f="$(rename_journal_found)"; then
            RENAME_JOURNAL="$f"
            rename_journal_lines "$f"
            exit 1
        fi
        if [ "$row" = checkout ] && [ "$RENAME_MOVED" -eq 1 ]; then
            rename_reexec
        fi
    done
    RENAME_NEEDED=0
    RENAMED=1
    rename_set_install installing || exit 1
    echo "  ✓ The unit carries the captua names."
    echo ""
}

# renamed_on_exit <status>: the end of a run that did not succeed once the
# phase had begun. The version before the phase cannot run under the new
# names, so the code is never moved back and the database never restored
# here; the unit is stopped, the start flag set, and the record says where
# the next run starts.
renamed_on_exit() {
    local rc="$1" row="" r svc_line flag_line
    set +e
    if [ -d "$BACKUP_DIR" ]; then start_trap_log; fi
    [ -z "$DUMP_FILE" ] || rm -f "$(partial_name "$DUMP_FILE")" 2>/dev/null
    [ -z "$RESTORE_DUMP" ] || rm -f "$(partial_name "$RESTORE_DUMP")" 2>/dev/null
    for r in $RENAME_ROWS; do
        if [ "$(rename_row_state "$r")" != done ]; then row="$r"; break; fi
    done
    if [ "$RENAME_INSTALL" = done ]; then
        echo ""
        echo "✗ The update ended after the new version answered /health and was recorded"
        echo "  as deployed. It is left running."
        echo ""
        end_trap "$rc"
    fi
    echo ""
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    if [ -n "$row" ]; then
        echo "  THE MOVE TO THE CAPTUA NAMES STOPPED (row: $row)"
    else
        echo "  THE UPDATE AFTER THE MOVE TO THE CAPTUA NAMES FAILED (step: ${RENAME_INSTALL:-installing})"
    fi
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo ""
    if [ -z "$row" ]; then
        systemctl stop captua 2>/dev/null
        if wait_backend_stopped; then
            $COMPOSE down --remove-orphans >/dev/null 2>&1
            svc_line="stopped"
        else
            svc_line="asked to stop, but the backend was still running after 60s (systemctl status captua)"
        fi
        if rename_absent "$UNRESOLVED_FLAG"; then
            if ( mkdir -p "$UNRESOLVED_FLAG_DIR" && chmod 0700 "$UNRESOLVED_FLAG_DIR" \
                    && state_write 600 "$UNRESOLVED_FLAG" "" ) 2>/dev/null && ensure_unresolved_dropin 2>/dev/null; then
                flag_line="kept from starting by $UNRESOLVED_FLAG, set again"
            else
                flag_line="⚠ the start flag $UNRESOLVED_FLAG could not be set again: captua is NOT kept from starting on a reboot"
            fi
        else
            flag_line="kept from starting by $UNRESOLVED_FLAG"
        fi
    else
        # Read back, not assumed: what runs now, and what a reboot starts.
        # Each unit as it was read, and the backend process on its own.
        local u st units="" prc starts="" unknown_boot=""
        for u in "$(captua_name_old captua.service)" captua.service; do
            st="$(rename_unit_state "$u")"
            case "$st" in
                running) st="$u is still active (systemctl status $u)" ;;
                unknown) st="$u: state unknown (it could not be read)" ;;
                *) st="$u inactive" ;;
            esac
            units="$units${units:+; }$st"
            case "$(rename_unit_enabled "$u")" in
                enabled)
                    if [ "$u" = captua.service ] && rename_present "$UNRESOLVED_FLAG" \
                            && grep -qF "ConditionPathExists=!$UNRESOLVED_FLAG" "$UNRESOLVED_DROPIN" 2>/dev/null; then
                        continue
                    fi
                    starts="$starts${starts:+, }$u" ;;
                unknown) unknown_boot="$unknown_boot${unknown_boot:+, }$u" ;;
            esac
        done
        prc=0; pgrep -f '[u]vicorn app[.]main:app' >/dev/null 2>&1 || prc=$?
        case "$prc" in
            0) svc_line="$units; a backend process survives (pgrep -af uvicorn)" ;;
            1) svc_line="$units; no backend process" ;;
            *) svc_line="$units; whether a backend process survives could not be read" ;;
        esac
        if [ -n "$starts" ]; then
            flag_line="⚠ $starts is enabled: it starts on a reboot"
        elif [ -n "$unknown_boot" ]; then
            flag_line="it is unknown whether $unknown_boot starts on a reboot (systemctl is-enabled failed)"
        else
            flag_line="nothing starts it on a reboot"
        fi
    fi
    echo "  State of the unit:"
    echo "    • code: ${CURRENT_SHA:-$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null)}, not moved back: the"
    echo "      version before (${RENAME_FROM:-unknown}) does not run under the captua names"
    echo "    • service: $svc_line"
    echo "    • on a reboot: $flag_line"
    echo "    • record: $RENAME_RECORD"
    if [ -n "$row" ] || [ "${RENAME_INSTALL:-installing}" = installing ]; then
        echo "    • database: not migrated by this run"
        echo ""
        if [ -n "$row" ]; then
            echo "  The next run goes on from the $row row, then installs this version:"
        else
            echo "  The next run installs this version again, from the start, with new backups:"
        fi
        echo "      sudo $(rename_run_dir)/update.sh"
    else
        echo "    • database: NOT restored. The migration had begun, and the new version"
        echo "      may have been started and saved data."
        echo "    • backup taken with the backend stopped, before the migration:"
        echo "      ${RENAME_DUMP:-(not recorded)}"
        echo ""
        echo "  The next run refuses until this is resolved: restore that backup by hand"
        echo "  (the database only), then install again."
    fi
    echo ""
    show_update_page_if_unresolved
    end_trap "$rc"
}

# rename_abandon_on_exit <status>: the end of a run that stopped after the
# service row and before the docker row. The record's rows go back to
# pending (its enabled and active lines are kept), so the next run starts
# the phase from the beginning. A handed-over run puts the previous
# version's code back, as a failure before the stop does; then, with that
# code checked out, the old units are enabled and started as the record says
# they were. With this release's code checked out (a --no-pull run), the
# previous version cannot be started from it: the unit is left stopped.
rename_abandon_on_exit() {
    local rc="$1" row u head started=0
    set +e
    SERVING_UNIT="$(captua_name_old captua.service)"
    SERVING_UNIT="${SERVING_UNIT%.service}"
    for row in $RENAME_ROWS; do printf -v "RENAME_ROW_$row" '%s' pending; done
    rename_write || echo "  ⚠ Could not reset $RENAME_RECORD: the next run goes on from where this one stopped."
    if [ "$RESTORE_ARMED" -eq 1 ]; then
        restore_code
        restore_frontend_image || true
    fi
    head="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"
    echo ""
    if [ -n "$RESTORE_SHA" ] && [ "$head" = "$RESTORE_SHA" ]; then
        for u in $(printf '%s' "$RENAME_ENABLED" | tr ',' ' '); do
            [ "$u" = - ] || systemctl enable "$u" >/dev/null 2>&1 || echo "  ⚠ Could not enable $u."
        done
        for u in $(printf '%s' "$RENAME_ACTIVE" | tr ',' ' '); do
            [ "$u" = - ] || systemctl start "$u" >/dev/null 2>&1 || echo "  ⚠ Could not start $u."
        done
        if wait_for_health "$HEALTH_TIMEOUT"; then started=1; fi
        if [ "$started" -eq 1 ]; then
            echo "✗ The update stopped before it changed anything the previous version needs."
            echo "  The unit runs the previous version again ($RESTORE_SHA): $SERVING_UNIT is active and"
            echo "  its backend answers /health."
        else
            echo "✗ The update stopped before it changed anything the previous version needs. Its code"
            echo "  ($RESTORE_SHA) is back and its units are enabled and started as they were, but the"
            echo "  backend does not answer /health: systemctl status $SERVING_UNIT"
        fi
    else
        echo "✗ The update stopped before it changed anything but the service. The previous version"
        echo "  cannot be started from this checkout, so its units are left as they are now:"
        rename_old_units_report
    fi
    rename_journal_advice
    end_trap "$rc"
}

# rename_old_units_report: the old units' state as read now: each one's
# (rename_unit_state), whether a backend process survives, and what a reboot
# starts.
rename_old_units_report() {
    local u st units="" prc starts="" unknown_boot=""
    for u in "$(captua_name_old captua.service)" "$(captua_name_old captua-secrets.service)"; do
        st="$(rename_unit_state "$u")"
        case "$st" in
            running) units="$units${units:+; }$u is still active" ;;
            unknown) units="$units${units:+; }$u: state unknown (it could not be read)" ;;
            *) units="$units${units:+; }$u inactive" ;;
        esac
        case "$(rename_unit_enabled "$u")" in
            enabled) starts="$starts${starts:+, }$u" ;;
            unknown) unknown_boot="$unknown_boot${unknown_boot:+ }$u" ;;
        esac
    done
    prc=0; pgrep -f '[u]vicorn app[.]main:app' >/dev/null 2>&1 || prc=$?
    case "$prc" in
        0) units="$units; a backend process survives (pgrep -af uvicorn)" ;;
        1) ;;
        *) units="$units; whether a backend process survives could not be read" ;;
    esac
    echo "    • $units"
    for u in $(printf '%s' "$starts" | tr -d ' ' | tr ',' ' '); do
        echo "    • on a reboot: ⚠ $u is enabled: it starts on a reboot, from this checkout"
    done
    for u in $unknown_boot; do
        echo "    • on a reboot: it is unknown whether $u starts on a reboot (systemctl is-enabled failed)"
    done
    if [ -z "$starts" ] && [ -z "$unknown_boot" ]; then
        echo "    • on a reboot: nothing starts it on a reboot"
    fi
}

# rename_refused_on_exit <status>: the end of a refused run with the record
# on disk; nothing to report beyond the refusal.
rename_refused_on_exit() {
    end_trap "$1"
}

# rename_check: a run that finds the install after the phase stopped at
# migrating or starting refuses, as crossing_unresolved does.
rename_check() {
    case "$RENAME_INSTALL" in
        migrating|starting) ;;
        *) return 0 ;;
    esac
    if [ "$RESOLVE_FORWARD" -eq 1 ]; then
        rename_refuse "✗ --resolve-forward does not apply after the move to the captua names" \
            "  ($RENAME_RECORD, install step: $RENAME_INSTALL)."
    fi
    echo "✗ The install after the move to the captua names stopped before it was"
    echo "  recorded as deployed (step: $RENAME_INSTALL), so this update will not run."
    if [ "$RENAME_INSTALL" = migrating ]; then
        echo "  The migration had begun: the database may be migrated or partly migrated."
    else
        echo "  The new version was started, or was about to be, and may have saved data."
    fi
    echo "  The backup taken with the backend stopped, before the migration, is:"
    echo "      ${RENAME_DUMP:-(not recorded)}"
    echo "  The way out: restore that backup by hand (the database only), then set"
    echo "  the record's install line back to installing and run this again."
    rename_refuse
}

# rename_handover_values: what a handed-over run took over from the previous
# update.sh names the old paths and image; from here they are the new ones.
# The saved pre-update tag stays under its old name, which is kept.
rename_handover_values() {
    local old_i new_i
    [ -z "$MODS_DIR" ] || MODS_DIR="$(rename_new_path "$MODS_DIR")"
    read -r _ _ old_i new_i < <(rename_docker)
    case "$FRONTEND_IMAGE" in
        "$old_i") FRONTEND_IMAGE="$new_i" ;;
        "$old_i":*|"$old_i"@*) FRONTEND_IMAGE="$new_i${FRONTEND_IMAGE#"$old_i"}" ;;
    esac
}

