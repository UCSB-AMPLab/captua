# shellcheck shell=bash
# Part of scripts/captua-rename.sh: the names, units and checks both
# directions of the move read, the work of the rows both of them run (disk,
# safe.directory, state directories, database roles, stored paths), and the
# reverse rows the rollback runs. captua-rename.sh loads it with `.` from
# beside itself, at its end; update.sh and rollback-update.sh load
# captua-rename.sh. Not run on its own.
#
# Version: 0.5.0

# The names, the units and the checks both directions read. rename_refuse,
# which rename_disk_check calls, is the sourcing script's: it prints its
# lines and ends the run with nothing changed.
RENAME_ORIGIN="https://github.com/UCSB-AMPLab/captua.git"
RENAME_THD_DROPIN="/etc/systemd/system/triggerhappy.service.d/run-as-root.conf"
# The map RENAME_PY applies to a file's text: every path, unit and installed
# file name, longest first. The checkout's path is replaced only as a whole
# path ("old|new|whole"): /home/pi/dtk.pre-merge, the crossing's previous
# checkout, keeps its name.
rename_text_map() {
    local pair checkout
    checkout="$(captua_name_old /home/pi/captua)"
    { names_of path; names_of unit; names_of installed-file; } | while IFS= read -r pair; do
        if [ "${pair%%|*}" = "$checkout" ]; then
            printf '%s|whole\n' "$pair"
        else
            printf '%s\n' "$pair"
        fi
    done
}
rename_boot_pair() {
    printf '%s|%s\n' "$(captua_name_old /boot/firmware/captua-no-kiosk)" /boot/firmware/captua-no-kiosk
}
rename_unit_pairs() { names_of unit --abs; }
rename_unit_names() { names_of unit | grep -v '^/'; }
rename_helper_new() {
    case "$1" in
        /usr/local/bin/captua-system-helper|/etc/sudoers.d/captua-system-helper|/usr/local/share/captua-update-page) return 0 ;;
    esac
    return 1
}
# rename_unit_enabled <unit>: enabled, disabled, or unknown when the query
# itself fails (systemctl is-enabled printing no state).
rename_unit_enabled() {
    local out rc=0
    out="$(systemctl is-enabled "$1" 2>/dev/null)" || rc=$?
    if [ "$rc" -eq 0 ]; then echo enabled; return 0; fi
    case "$out" in
        disabled|masked|masked-runtime|not-found|static|indirect|generated|transient|linked|linked-runtime|bad|alias) echo disabled ;;
        *) echo unknown ;;
    esac
}
rename_origin_is_old() {
    printf '%s\n' "$1" | grep -Eqx '(https://github\.com/|git@github\.com:|ssh://git@github\.com/)UCSB-AMPLab/digitization-toolkit-software(\.git)?/?'
}
# rename_checkout_pair: "<old> <new>", the checkout's two paths.
rename_checkout_pair() {
    printf '%s %s\n' "$(captua_name_old /home/pi/captua)" /home/pi/captua
}
# rename_disk_check: the environment's install at its peak holds a new
# environment beside the package cache, which may have to be filled again:
# twice the environment as it is, and the 2 GB a unit keeps free.
rename_disk_check() {
    local env_kb need_kb avail_kb
    # The environment's size as recorded before the row removed it; before
    # that, as it is now; with neither, 1 GB. A partial environment that a
    # cut install left is no measure of the next.
    env_kb="$RENAME_ENV_KB"
    if [ -z "$env_kb" ] && [ "$(rename_row_state environment)" = pending ]; then
        env_kb="$(du -sk "$PROJECT_ROOT/backend/.pixi/envs" 2>/dev/null | cut -f1)"
    fi
    [ -n "$env_kb" ] || env_kb=1048576
    need_kb=$(( env_kb * 2 + 2097152 ))
    avail_kb="${CAPTUA_TEST_DF_AVAIL_KB:-$(df -Pk "$PROJECT_ROOT" 2>/dev/null | awk 'NR == 2 { print $4 }')}"
    if [ -z "$avail_kb" ]; then
        rename_refuse "✗ Could not read the free space on $PROJECT_ROOT's filesystem (df)."
    fi
    if [ "$avail_kb" -lt "$need_kb" ]; then
        rename_refuse "✗ Installing the backend's environment again needs about $((need_kb / 1024)) MB free on" \
            "  $PROJECT_ROOT's filesystem (twice the environment, and the 2 GB reserve);" \
            "  $((avail_kb / 1024)) MB are free. Free some space, then run this again."
    fi
}
# rename_safe_has <path> <run-as...>: the global configuration of that user
# trusts <path>.
rename_safe_has() {
    local path="$1" v
    shift
    while IFS= read -r v; do
        [ "$v" != "$path" ] || return 0
    done < <("$@" git config --global --get-all safe.directory 2>/dev/null)
    return 1
}
# rename_safe_directory <held> <old> <new> <run-as...>: in that user's
# global configuration, the new path trusted where the record says the old
# one was (<held> 1), then the old entry removed. Added before removed, and
# the record taken before either, so a cut at any point is finished by the
# next run.
rename_safe_directory() {
    local held="$1" old="$2" new="$3"
    shift 3
    if [ "$held" = 1 ] && ! rename_safe_has "$new" "$@"; then
        "$@" git config --global --add safe.directory "$new" || return 1
    fi
    rename_kill_point safe:between
    if rename_safe_has "$old" "$@"; then
        "$@" git config --global --unset-all safe.directory "^$(printf '%s' "$old" | sed 's/[][\.*^$/]/\\&/g')\$" || return 1
    fi
}
# rename_dir_pairs fwd|back: "old|new" pairs on stdin as "from|to" for the
# direction: unchanged forward, swapped back.
rename_dir_pairs() {
    if [ "$1" = back ]; then
        sed 's/^\([^|]*\)|\([^|]*\)$/\2|\1/'
    else
        cat
    fi
}
# rename_move_state fwd|back: the state directories renamed, each in one
# rename on its own filesystem, from one set of names to the other.
rename_move_state() {
    local pair o n
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        rename_present "$o" || continue
        rename_absent "$n" || { echo "✗ Both $o and $n exist."; return 1; }
        rename_py rename "$o" "$n" || { echo "✗ Could not rename $o to $n."; return 1; }
        echo "    $o → $n"
        rename_kill_point state:first
    done < <(rename_state_pairs | rename_dir_pairs "$1")
}
# rename_roles: "<old> <new>", the bootstrap role before the phase (the
# record's role line, else the map's) and after it.
rename_roles() {
    local pair old
    pair="$(names_of db-role | head -n 1)"
    old="${RENAME_ROLE:-}"
    [ -n "$old" ] && [ "$old" != - ] || old="${pair%%|*}"
    printf '%s %s\n' "$old" "${pair#*|}"
}
# rename_db_up: the database container up under COMPOSE's project, ready.
rename_db_up() {
    local i
    $COMPOSE up -d db
    for i in $(seq 1 30); do
        $COMPOSE exec -T db pg_isready -d "$DATABASE_NAME" >/dev/null 2>&1 && return 0
        if [ "$i" -eq 30 ]; then echo "✗ The database did not become ready after 60s."; return 1; fi
        sleep 2
    done
}
# rename_role_move <from> <to>: the database's bootstrap role (pg_authid OID
# 10) renamed from <from> to <to> by ALTER ROLE through a temporary
# superuser, since a session cannot rename its own role; then the temporary
# superuser dropped and DATABASE_USER in .env set to <to>. A run cut at any
# point is resumed: OID 10 is read again as whichever of the roles answers.
rename_role_move() {
    local from="$1" to="$2" as role env_user tmp_exists
    # As this run read it from .env (sourced), not as the file spells it.
    env_user="$DATABASE_USER"
    if ! read -r as role < <(rename_oid10 "$env_user" "$from" "$to" "$RENAME_TMP_ROLE"); then
        echo "✗ Could not connect to the database as $env_user, $from, $to or $RENAME_TMP_ROLE."
        return 1
    fi
    if [ "$role" = "$from" ] && [ "$from" != "$to" ]; then
        if [ "$env_user" != "$from" ]; then
            echo "✗ The database's bootstrap role is $from, and .env names $env_user."
            return 1
        fi
        tmp_exists="$(rename_psql "$as" "SELECT 1 FROM pg_roles WHERE rolname = '$RENAME_TMP_ROLE'")" || return 1
        if [ "$tmp_exists" != 1 ]; then
            rename_psql "$as" "CREATE ROLE $RENAME_TMP_ROLE WITH SUPERUSER LOGIN" >/dev/null || return 1
        fi
        rename_kill_point role:created
        rename_psql "$RENAME_TMP_ROLE" "ALTER ROLE \"$from\" RENAME TO \"$to\"" >/dev/null || return 1
        rename_kill_point role:renamed
        read -r as role < <(rename_oid10 "$to" "$RENAME_TMP_ROLE") || return 1
    fi
    if [ "$role" != "$to" ]; then
        echo "✗ The database's bootstrap role is $role, neither $from nor $to."
        return 1
    fi
    tmp_exists="$(rename_psql "$to" "SELECT 1 FROM pg_roles WHERE rolname = '$RENAME_TMP_ROLE'")" || return 1
    if [ "$tmp_exists" = 1 ]; then
        rename_psql "$to" "DROP ROLE $RENAME_TMP_ROLE" >/dev/null || return 1
    fi
    if [ "$env_user" != "$to" ]; then
        rename_py envset "$PROJECT_ROOT/.env" DATABASE_USER "$to" || return 1
    fi
    DATABASE_USER="$to"
    echo "    role $from → $to"
}
# rename_paths_move fwd|back: the stored paths from one data directory's
# prefix to the other's, with the data directory at /var/lib/captua (after
# the state row forward, before it back): the four columns in one
# transaction as DATABASE_USER, then storage-override.json's projects_root,
# then the missing-records memo removed when it names the prefix left. A
# value under the checkout's path (forward the old one, back the new one) is
# not rewritten, and refuses: the checkout moves at another row.
rename_paths_move() {
    local dir="$1" tables pairs out c old new co f d who where
    if [ "$dir" = back ]; then
        old=/var/lib/captua/; new="$(captua_name_old /var/lib/captua)/"
        co=/home/pi/captua/; who="this rollback"; where=new
    else
        old="$(captua_name_old /var/lib/captua)/"; new=/var/lib/captua/
        co="$(captua_name_old /home/pi/captua)/"; who="this update"; where=old
    fi
    tables="$(rename_paths_tables new)" || { echo "✗ Could not read the database's tables."; return 1; }
    c="$(rename_checkout_paths_count row "$co")" || { echo "✗ Could not count the stored paths under the $where checkout."; return 1; }
    if [ "$c" != 0 ]; then
        echo "✗ $c stored image path(s) begin with $co, which $who does"
        echo "  not rewrite. Find out where those files are before going on."
        return 1
    fi
    c="$(rename_paths_overflow row "$old" "$new")" || { echo "✗ Could not check the stored paths' lengths."; return 1; }
    if [ -n "$c" ]; then
        echo "✗ Stored image paths would pass their column's length once rewritten:"
        printf '%s\n' "$c" | sed 's/^/      /'
        echo "  Shorten those paths (rename the project or volume) before going on."
        return 1
    fi
    # The counts, before the transaction, once: a run cut after the commit
    # finds nothing to change and keeps them.
    if { [ "$dir" = fwd ] && [ -z "$RENAME_PATHS" ]; } || { [ "$dir" = back ] && [ -z "$RENAME_BACK_PATHS" ]; }; then
        pairs=""
        for c in record_images.file_path record_images.thumbnail_path colour_card_shots.file_path colour_card_shots.preview_path; do
            case " $tables " in
                *" ${c%%.*} "*)
                    out="$(printf 'SELECT count(*) FROM %s WHERE left(%s, length(%s)) = %s;\n' "${c%%.*}" "${c#*.}" "$(rename_sql_quote "$old")" "$(rename_sql_quote "$old")" \
                        | rename_db_psql new)" || { echo "✗ Could not count the stored paths in $c."; return 1; }
                    pairs="$pairs${pairs:+,}$c=$out" ;;
                *) pairs="$pairs${pairs:+,}$c=skipped" ;;
            esac
        done
        if [ "$dir" = back ]; then RENAME_BACK_PATHS="$pairs"; else RENAME_PATHS="$pairs"; fi
        rename_write || return 1
    fi
    rename_kill_point paths:before
    # shellcheck disable=SC2086
    out="$(rename_paths_sql update "$old" "$new" $tables | rename_db_psql new)" \
        || { echo "✗ The transaction that rewrites the stored paths failed; nothing in it was changed."; return 1; }
    printf '%s\n' "$out" | sed 's/^/    /'
    # The data directory under whichever name it has: the paths row runs with
    # it at /var/lib/captua, and the rollback again after a restore, at
    # /var/lib/dtk.
    d=/var/lib/captua
    rename_present "$d" || d="$(captua_name_old /var/lib/captua)"
    f="$d/storage-override.json"
    if rename_present "$f"; then
        rename_py jsonprefix "$f" projects_root "${old%/}" "${new%/}" \
            || { echo "✗ Could not rewrite $f."; return 1; }
    fi
    # The backend's memo of captures found in no manifest holds each
    # manifest's absolute path in its fingerprint (app/core/volume_layout_manifests.py,
    # _manifest_fingerprint), which no longer matches once the paths move; the
    # backend searches every manifest again when the memo is absent. One that
    # names the prefix left is removed, and the record says so.
    f="$d/volume-layout.missing-records"
    if rename_present "$f" && grep -qF "$old" "$f" 2>/dev/null; then
        state_remove "$f" || { echo "✗ Could not remove $f."; return 1; }
        if [ "$dir" = back ]; then RENAME_BACK_MEMO=removed; else RENAME_MEMO=removed; fi
        rename_write || return 1
        echo "    $f removed (it named manifests under $old)"
    fi
}

# ── The reverse rows. ──────────────────────────────────────────────────────
# The forward functions with their pairs swapped where they serve; the
# installed files and units are copied back through the name map reversed.
# rename_text_map_back: rename_text_map with each pair swapped; of the old
# names that share one new name (dtk-storage and dtk-system-helper), the one
# spelled as the new name is.
rename_text_map_back() {
    local pair o n f
    rename_text_map | while IFS='|' read -r o n f; do
        case "$o" in *dtk-storage*) continue ;; esac
        printf '%s|%s%s\n' "$n" "$o" "${f:+|$f}"
    done
}
# rename_copy_back <new> <old>: <old> written from <new>, its names mapped back.
rename_copy_back() {
    rename_text_map_back | rename_py copymap "$1" "$2"
}
# rename_was_present <old>: the record lists <old> as present before the phase.
rename_was_present() {
    printf '%s' "$RENAME_FILES" | grep -qxF -- "$1"
}
rename_volatile_new() {
    printf '%s\n' /run/captua-update-page /run/captua-update-page.lock /run/captua-update-page.wanted
}
# rename_back_detect <row>: done, todo, or "mixed: <why>", for the way back.
rename_back_detect() {
    local row="$1" started st rc o n
    started="$(rename_back_row "$row")"
    case "$row" in
        finish|origin|kiosk|paths|database|volatile|environment|service) echo todo ;;
        boot) rename_boot_pair | rename_dir_pairs back | rename_pairs_state "$started" ;;
        settings)
            rc=0; st="$(rename_path_map | rename_dir_pairs back | rename_py env back-check "$PROJECT_ROOT/.env" \
                    /var/lib/captua/offsite.env "$(captua_name_old /var/lib/captua)/offsite.env" 2>&1)" || rc=$?
            if [ "$rc" -eq 3 ]; then
                echo "mixed: a setting is under both its CAPTUA_ and its DTK_ name, with different values: $st"
            elif [ "$rc" -ne 0 ]; then
                echo "mixed: the settings files could not be read ($(printf '%s' "$st" | tail -n 1))"
            else
                echo "$st"
            fi ;;
        docker)
            if ! docker image inspect "$(rename_docker | cut -d' ' -f3):latest" >/dev/null 2>&1; then
                echo "mixed: $(rename_docker | cut -d' ' -f3):latest, the image the old version runs, is not on this unit"
            else
                echo todo
            fi ;;
        state) rename_state_pairs | rename_dir_pairs back | rename_pairs_state "$started" /var/lib/captua ;;
        checkout)
            read -r o n < <(rename_checkout_pair)
            if rename_present "$o" && rename_present "$n"; then
                echo "mixed: both $o and $n exist"
            elif rename_present "$n"; then
                echo todo
            elif rename_present "$o"; then
                echo done
            else
                echo "mixed: neither $o nor $n exists"
            fi ;;
        systemd) rename_unit_pairs | rename_dir_pairs back | rename_pairs_state "$started" ;;
        files) names_of installed-file --abs | grep -v dtk-storage | rename_dir_pairs back | rename_pairs_state "$started" ;;
    esac
}
rename_back_finish() {
    [ "$(rename_unit_enabled captua.service)" != enabled ] || systemctl disable captua.service >/dev/null 2>&1 \
        || { echo "✗ Could not disable captua.service."; return 1; }
}
rename_back_origin() {
    local url
    url="$(run_as_repo_owner git -C "$PROJECT_ROOT" config --get remote.origin.url 2>/dev/null || true)"
    if [ "$url" = "$RENAME_ORIGIN" ] && rename_origin_is_old "$RENAME_ORIGIN_OLD"; then
        run_as_repo_owner git -C "$PROJECT_ROOT" remote set-url origin "$RENAME_ORIGIN_OLD" \
            || { echo "✗ Could not set the checkout's origin back to $RENAME_ORIGIN_OLD."; return 1; }
    fi
}
rename_back_boot() {
    local o
    o="$(captua_name_old /boot/firmware/captua-no-kiosk)"
    rename_present /boot/firmware/captua-no-kiosk || return 0
    rename_py rename /boot/firmware/captua-no-kiosk "$o"
}
rename_back_kiosk() {
    if [ -f "$RENAME_PROFILE" ]; then
        rename_py sub "$RENAME_PROFILE" /boot/firmware/captua-no-kiosk "$(captua_name_old /boot/firmware/captua-no-kiosk)" || return 1
        rename_py sub "$RENAME_PROFILE" /home/pi/captua/ "$(captua_name_old /home/pi/captua)/" || return 1
    fi
    if [ -f "$RENAME_THD_DROPIN" ]; then
        rename_py sub "$RENAME_THD_DROPIN" /usr/local/sbin/captua-thd-sync "$(captua_name_old /usr/local/sbin/captua-thd-sync)" || return 1
    fi
}
rename_back_paths() {
    rename_db_up || return 1
    rename_paths_move back
}
rename_back_database() {
    local old new
    read -r old new < <(rename_roles)
    rename_db_up || return 1
    rename_role_move "$new" "$old"
}
rename_back_settings() {
    rename_path_map | rename_dir_pairs back | rename_py env back-apply "$PROJECT_ROOT/.env" /var/lib/captua/offsite.env
}
rename_back_volatile() {
    local f
    while IFS= read -r f; do
        rename_present "$f" || continue
        rm -rf "$f" || { echo "✗ Could not remove $f."; return 1; }
    done < <(rename_volatile_new)
}
# The captua project's containers removed (they bind /var/lib/captua), and
# the captua-frontend:latest tag (the forward docker row refuses it beside a
# different dtk-frontend:latest); the dtk-frontend tags the phase kept serve
# the old version.
rename_back_docker() {
    local new_p new_i left
    read -r _ new_p _ new_i < <(rename_docker)
    $COMPOSE down --remove-orphans >/dev/null 2>&1 || true
    if ! left="$(docker ps -aq --filter "label=com.docker.compose.project=$new_p" 2>/dev/null)"; then
        echo "✗ Docker does not answer (docker ps failed) after removing the $new_p containers."
        return 1
    fi
    if [ -n "$left" ]; then
        echo "✗ The containers of the $new_p compose project could not all be removed."
        return 1
    fi
    if docker image inspect "$new_i:latest" >/dev/null 2>&1; then
        docker image rm "$new_i:latest" >/dev/null 2>&1 || { echo "✗ Could not remove the tag $new_i:latest."; return 1; }
    fi
}
rename_back_state() { rename_move_state back; }
# The checkout renamed back, and git's safe.directory entries with it; the
# caller goes on from the old path.
rename_back_checkout() {
    local o n root=0 owner=0
    read -r o n < <(rename_checkout_pair)
    if rename_present "$n"; then
        rename_absent "$o" || { echo "✗ Both $o and $n exist."; return 1; }
        rename_py rename "$n" "$o" || { echo "✗ Could not rename $n to $o."; return 1; }
        echo "    $n → $o"
    fi
    case ",$RENAME_SAFEDIR," in *",root=1,"*) root=1 ;; esac
    case ",$RENAME_SAFEDIR," in *",owner=1,"*) owner=1 ;; esac
    rename_safe_directory "$root" "$n" "$o" || { echo "✗ Could not update git's safe.directory for root."; return 1; }
    rename_safe_directory "$owner" "$n" "$o" run_as_repo_owner || { echo "✗ Could not update git's safe.directory for the checkout's owner."; return 1; }
}
# The backend's environment installed from the lockfile of the code checked
# out, as the checkout's owner, as an update installs it: this reverse row,
# and an ordinary rollback whose restored lock differs from the one the
# update installed (rollback-update.sh). It needs the network for any
# package missing from pixi's cache.
install_backend_env() {
    ( cd "$PROJECT_ROOT/backend" && run_as_user "$PIXI_BIN" install --locked )
}
# The environment installed again from the lockfile of the code checked out
# (the version before the phase), with what the record says it held beyond
# the lockfile: the same commands as scripts/provision-backend-env.sh, which
# that version's checkout does not carry.
rename_back_environment() {
    local envs="$PROJECT_ROOT/backend/.pixi/envs"
    if rename_present "$envs"; then
        rm -rf "$envs" || { echo "✗ Could not remove $envs."; return 1; }
    fi
    echo "    installing the backend's environment at $PROJECT_ROOT/backend..."
    install_backend_env || { echo "✗ pixi install failed at $PROJECT_ROOT/backend."; return 1; }
    if [ "$RENAME_ENV_PTH" = yes ]; then
        ( cd "$PROJECT_ROOT/backend" && run_as_user "$PIXI_BIN" run setup-camera-link ) \
            || { echo "✗ Could not link the system camera libraries into the environment."; return 1; }
    fi
    if [ "$RENAME_ENV_GPHOTO2" = source ]; then
        ( cd "$PROJECT_ROOT/backend" && run_as_user "$PIXI_BIN" run python -m pip install \
            --no-deps --no-binary gphoto2 --force-reinstall "gphoto2==2.6.4" ) \
            || { echo "✗ Could not build python-gphoto2 from source in the environment."; return 1; }
    fi
}
# The units back under their old names (copied, names mapped back), the new
# ones disabled and removed. Enabling the old ones is the service row's.
rename_back_systemd() {
    local pair o n
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        rename_present "$n" || continue
        if rename_absent "$o"; then
            rename_copy_back "$n" "$o" || { echo "✗ Could not install $o."; return 1; }
        fi
    done < <(rename_unit_pairs)
    while IFS= read -r pair; do
        systemctl disable "${pair#*|}" >/dev/null 2>&1 || true
    done < <(rename_unit_names)
    while IFS= read -r pair; do
        n="${pair#*|}"
        rename_present "$n" || continue
        rm -rf "$n" || { echo "✗ Could not remove $n."; return 1; }
        echo "    $n → ${pair%%|*}"
    done < <(rename_unit_pairs)
    systemctl daemon-reload
    # shellcheck disable=SC2046
    rename_forget_units $(rename_unit_names | cut -d'|' -f2)
}
# The installed files back: the version's own install-system-helper.sh when
# its checkout has one, then a copy, names mapped back, of each file the
# record lists and that is still missing; the new ones removed.
rename_back_files() {
    local pair o n
    if [ -x "$PROJECT_ROOT/scripts/install-system-helper.sh" ] && rename_present /usr/local/bin/captua-system-helper; then
        "$PROJECT_ROOT/scripts/install-system-helper.sh" || { echo "✗ install-system-helper.sh failed."; return 1; }
    fi
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        rename_present "$n" && rename_absent "$o" && rename_was_present "$o" || continue
        rename_copy_back "$n" "$o" || { echo "✗ Could not install $o."; return 1; }
    done < <(names_of installed-file --abs)
    while IFS= read -r pair; do
        n="${pair#*|}"
        rename_present "$n" || continue
        rm -rf "$n" || { echo "✗ Could not remove $n."; return 1; }
        echo "    $n → ${pair%%|*}"
    done < <(names_of installed-file --abs | sort -t '|' -k2,2 -u)
}
# The old units enabled as the record says they were, the mDNS alias started
# again where it ran; the old main unit is started by the rollback.
rename_back_service() {
    local pair o
    while IFS= read -r pair; do
        o="${pair%%|*}"
        case ",$RENAME_ENABLED," in *",$o,"*) ;; *) continue ;; esac
        systemctl enable "$o" >/dev/null 2>&1 || { echo "✗ Could not enable $o."; return 1; }
    done < <(rename_unit_names)
    o="$(captua_name_old captua-mdns-alias.service)"
    case ",$RENAME_ACTIVE," in *",$o,"*) systemctl restart "$o" >/dev/null 2>&1 || true ;; esac
}
# rename_back <row>...: the reverse rows named, in the order given, from
# the first not done; each marked started before its work and done after
# it, its writes synced first. A row whose forward row is pending is
# recorded done. Non-zero, the row named, when one is found mixed or fails.
rename_back() {
    local row st
    for row in "$@"; do
        [ "$(rename_back_row "$row")" != done ] || continue
        if [ "$(rename_row_state "$row")" = pending ]; then
            rename_set_back "$row" done || return 1
            continue
        fi
        st="$(rename_back_detect "$row")"
        case "$st" in
            mixed:*) echo "✗ The move back to the dtk names stopped at its $row row: ${st#mixed: }."; return 1 ;;
        esac
        rename_set_back "$row" started || return 1
        echo "  • $row"
        if ! "rename_back_$row"; then
            echo "✗ The move back to the dtk names stopped at its $row row."
            return 1
        fi
        rename_kill_point "back:$row"
        sync
        rename_set_back "$row" done || return 1
    done
}
# rename_back_mixed: "<row>: <why>" for the first reverse row not done that
# is found mixed now; non-zero when there is none. The rollback asks before
# its first change.
rename_back_mixed() {
    local row st
    for row in $RENAME_BACK_ROWS; do
        [ "$(rename_back_row "$row")" != done ] || continue
        [ "$(rename_row_state "$row")" != pending ] || continue
        st="$(rename_back_detect "$row")"
        case "$st" in mixed:*) printf '%s: %s\n' "$row" "${st#mixed: }"; return 0 ;; esac
    done
    return 1
}
