# provision-rclone-steps.sh: part of provision-rclone.sh, which loads it with
# `.` before it reads its options; it is not run on its own and holds only
# function definitions. It holds the run's first steps, each a function that
# provision-rclone.sh calls in order at the top level: the refusals on
# --prefix and the paths (stage_check_paths), the run lock
# (stage_take_lock), the pinned rclone (stage_pinned_rclone) and what
# offsite.env records (stage_recorded_settings).
#
# Version: 0.5.0

stage_check_paths() {
    # Before any path is printed: --prefix and --config-path become part of every
    # path this script names, so an age private key pasted into either would be
    # echoed by every message below, including the refusals. Refused here with a
    # message that names no path, and directly rather than through
    # provision_failed, which itself prints one.
    if holds_age_secret_key "$PREFIX" || holds_age_secret_key "$CONFIG_PATH_ARG"; then
        echo "✗ provision-rclone.sh: --prefix or --config-path is shaped like an age"
        echo "  private key (AGE-SECRET-KEY-...). It is not printed, and nothing was"
        echo "  read or written."
        if [ "$ADVISORY" -eq 1 ]; then
            echo "  --advisory: not failing the caller."
            exit 0
        fi
        exit 1
    fi

    # No .env guard is needed: the install
    # destination and the settings file are derived from constants and from
    # --prefix, which is an argument. There is no environment variable for .env to
    # set that could move either of them.
    if ! valid_abs_path "$RCLONE_INSTALL_PATH"; then
        reject_value "rclone install path" "$RCLONE_INSTALL_PATH" "$ABS_PATH_RULE"
        provision_failed
    fi
    if ! valid_abs_path "$OFFSITE_ENV_PATH"; then
        reject_value "offsite settings path" "$OFFSITE_ENV_PATH" "$ABS_PATH_RULE"
        provision_failed
    fi
    # Checked here, before anything is inspected, because this value is both a
    # file this run may write a credential to and a value written into
    # offsite.env.
    if [ -n "$CONFIG_PATH_ARG" ] && ! valid_abs_path "$CONFIG_PATH_ARG"; then
        reject_value "rclone config path given with --config-path" \
            "$CONFIG_PATH_ARG" "$ABS_PATH_RULE"
        provision_failed
    fi
    # The 0.1.0 settings named on the command line, refused here, before anything
    # is inspected, by the rules the backend applies (see valid_tenant and
    # valid_age_recipient). A value the backend would refuse is a backup that never
    # runs, and the backend says so only in its own log.
    if [ -n "$TENANT_ARG" ] && ! valid_tenant "$TENANT_ARG"; then
        reject_value "tenant prefix given with --tenant" "$TENANT_ARG" "$TENANT_RULE"
        echo "  The backend refuses the same value (configured_tenant in"
        echo "  app/core/image_upload.py), and would then upload nothing."
        provision_failed
    fi
    if [ -n "$RECIPIENT_ARG" ] && ! valid_age_recipient "$RECIPIENT_ARG"; then
        reject_recipient "--dump-recipient" "$RECIPIENT_ARG"
        if ! looks_like_age_secret "$RECIPIENT_ARG"; then
            echo "  The backend refuses the same value (dump_recipient in"
            echo "  app/core/catalogue_backup.py), and would then upload no"
            echo "  catalogue dump."
        fi
        provision_failed
    fi
    if [ -n "$FISQUA_ENV_ARG" ] && ! valid_fisqua_env "$FISQUA_ENV_ARG"; then
        reject_value "Fisqua environment given with --fisqua-env" "$FISQUA_ENV_ARG" "$FISQUA_ENV_RULE"
        provision_failed
    fi
}

stage_take_lock() {
    # ── One run at a time ───────────────────────────────────────────────────────
    #
    # setup.sh calls this script and update.sh calls it with --advisory, and
    # nothing stops both from running at once — an operator re-running setup.sh in
    # one terminal while an update proceeds in another is not exotic. Two
    # invocations would each classify the config as `missing`, each decide it was
    # authorised to write a credential, and the second would publish over the
    # first; the unit would then hold key B while offsite.env recorded the bucket
    # from the run that wrote key A.
    #
    # The lock serialises the whole run rather than the write, because classifying
    # the config and acting on that classification have to be one indivisible
    # step: a lock held only around the write would still let both runs decide
    # `missing` first. The second invocation waits and then sees the finished
    # state, which every branch below already handles.
    #
    # The lock is not the only guard for the UPLOAD credential: its publish is
    # also atomic and non-replacing (see 2b), so a run without a lock cannot
    # clobber it either — which is what makes a missing flock(1) a warning, not a
    # refusal, for every path that writes only that. Adding the read section to a
    # config that already exists is different: it renames a rebuilt file over the
    # old one, which a second run could race, so that path refuses to run without
    # the lock (provision_read_remote, LOCK_HELD).
    #
    # WHO OWNS THE LOCK FILE. setup.sh and update.sh run this script as root; the
    # backend runs it as the appliance user ($CAPTUA_USER) when a unit is paired with
    # Fisqua by a code (NEH-345). A lock file created by root would be owned by
    # root and closed to that user, so a root run hands it over once it holds the
    # lock: owner $CAPTUA_USER, mode 0600. It does so through the open descriptor and
    # never through the path, because the directory belongs to $CAPTUA_USER, and a
    # path that user can replace must not be what root changes the owner of. For
    # the same reason root refuses a lock path that is a symlink, opens it for
    # append rather than truncating it, and hands over only a descriptor that is
    # the singly linked regular file at that path. The exclusion itself does not
    # change: flock(1) locks the open file, whoever owns it.
    LOCK_PATH="${PREFIX}/var/lib/captua/provision-rclone.lock"
    IS_ROOT=0
    if [ "$(id -u 2>/dev/null || true)" = 0 ]; then
        IS_ROOT=1
    fi
    if ! mkdir -p "$(dirname "$LOCK_PATH")"; then
        echo "✗ rclone: could not create $(dirname "$LOCK_PATH"), so the run lock"
        echo "  cannot be taken. Nothing was changed."
        provision_failed
    fi
    if command -v flock >/dev/null 2>&1; then
        # fd 9 stays open for the life of the script, so the lock is released by
        # the kernel when this process ends, on every exit path including the
        # ERR trap and a kill. No lock file is ever removed: removing it races
        # with the next run opening it.
        # Guarded rather than left to the ERR trap: an unopenable lock file has a
        # remedy worth naming, and the trap's generic "this command failed" would
        # bury it under bash's own redirection error. A failing redirection on a
        # bare `exec` would otherwise end the shell.
        if [ "$IS_ROOT" -eq 1 ] && [ -L "$LOCK_PATH" ]; then
            echo "✗ rclone: the run lock $LOCK_PATH is a symlink. This script never"
            echo "  creates one there, and as root it does not open or change the"
            echo "  owner of a file reached through one. Nothing was changed."
            echo "  Remove the link and re-run:"
            echo "    sudo rm $LOCK_PATH"
            provision_failed
        fi
        if ! exec 9>>"$LOCK_PATH"; then
            echo "✗ rclone: could not open the run lock $LOCK_PATH, so this run"
            echo "  cannot be serialised against another copy of itself. Nothing"
            if [ "$IS_ROOT" -eq 1 ]; then
                echo "  was changed. Check that $(dirname "$LOCK_PATH") is writable by"
                echo "  root and mounted read-write."
            else
                echo "  was changed. This run is not running as root, so it can open"
                echo "  the lock only if $(id -un 2>/dev/null || echo this user) may write to it. A lock"
                echo "  left owned by root by an earlier run as root is the likely"
                echo "  cause; a run as root now hands it over. Either re-run this"
                echo "  script once as root, or hand the lock over directly:"
                echo "    sudo chown $CAPTUA_USER:$CAPTUA_USER $LOCK_PATH"
            fi
            provision_failed
        fi
        # TWO DIFFERENT THINGS, with different messages.
        #
        # flock(1) exits with the conflict status — 1, unless --conflict-exit-code
        # says otherwise — when the lock is held by someone else or the -w wait
        # ran out. Any OTHER nonzero status is flock failing to operate at all: a
        # bad file descriptor, an unsupported filesystem, an OS error. Reading both
        # as contention would turn a status 71 returned instantly into "another
        # run still holds the lock after 120 seconds" — an owner that might not
        # exist, and 120 seconds that did not elapse.
        #
        # On real contention this run has nothing to add: the holder is another
        # provisioning run and it is doing the work. So it stands down through
        # provision_failed, the convention the rest of the script uses — setup.sh's
        # plain call fails, update.sh's --advisory call carries on.
        #
        # The wait is BOUNDED, and that matters more here than the lock does.
        # update.sh calls this script synchronously at its step 4c, before the
        # pre-migration backup, and passes --advisory so that provisioning can
        # never cost an update. An unbounded `flock 9` on a wedged holder would
        # hang that update for as long as the holder lived.
        if flock -n 9; then FLOCK_ST=0; else FLOCK_ST=$?; fi
        if [ "$FLOCK_ST" -eq 1 ]; then
            echo "  another provision-rclone.sh run holds $LOCK_PATH — waiting up to"
            echo "  120 seconds for it."
            if flock -w 120 9; then FLOCK_ST=0; else FLOCK_ST=$?; fi
            if [ "$FLOCK_ST" -eq 1 ]; then
                echo "✗ rclone: another provision-rclone.sh run still holds"
                echo "  $LOCK_PATH after the 120-second wait."
                echo "  That run is the one provisioning this unit, so this one has"
                echo "  nothing to add and has stood down. Nothing was read and"
                echo "  nothing was changed. If no other run is in fact going, find"
                echo "  what holds the lock and then re-run this script:"
                echo "    sudo fuser -v $LOCK_PATH"
                provision_failed
            fi
            [ "$FLOCK_ST" -eq 0 ] && echo "  lock acquired; continuing."
        fi
        if [ "$FLOCK_ST" -ne 0 ]; then
            echo "✗ rclone: flock could not operate on $LOCK_PATH (status $FLOCK_ST)."
            echo "  That is flock failing, not another run holding the lock: no"
            echo "  owner has been identified and nothing has been waited for."
            echo "  Nothing was read and nothing was changed. Check that"
            echo "  $(dirname "$LOCK_PATH") is on a filesystem that supports"
            echo "  locking and is mounted read-write:"
            echo "    sudo ls -l $LOCK_PATH"
            provision_failed
        fi
        LOCK_HELD=1
        if [ "$IS_ROOT" -eq 1 ]; then
            hand_lock_to_captua_user
        fi
    else
        echo "  ⚠ flock is not installed, so this run is NOT serialised against"
        echo "    another copy of this script running at the same time. The"
        echo "    upload credential write below is still atomic and will not"
        echo "    replace an existing credential, so a concurrent run cannot"
        echo "    overwrite one; what it can do is make the two runs report"
        echo "    different states. Adding a read key to a config that already"
        echo "    exists replaces that file, and is refused without the lock."
        echo "    Install util-linux to restore the lock."
    fi
}

stage_pinned_rclone() {
    # ── 1. Pinned rclone ────────────────────────────────────────────────────────

    echo "→ Checking rclone (need >= $RCLONE_MIN_VERSION for B2 application keys)..."

    # Which rclone would be used: our own install path first, then whatever is on
    # PATH, so an operator's newer hand-installed rclone is accepted instead of
    # being downloaded over.
    FOUND_BIN=""
    if [ -x "$RCLONE_INSTALL_PATH" ]; then
        FOUND_BIN="$RCLONE_INSTALL_PATH"
    elif command -v rclone >/dev/null 2>&1; then
        FOUND_BIN="$(command -v rclone)"
    fi

    FOUND_VERSION=""
    if [ -n "$FOUND_BIN" ]; then
        FOUND_VERSION="$(rclone_version_of "$FOUND_BIN")"
    fi

    NEED_INSTALL=1
    if [ -n "$FOUND_VERSION" ] && version_at_least "$FOUND_VERSION" "$RCLONE_MIN_VERSION"; then
        NEED_INSTALL=0
        echo "  rclone $FOUND_VERSION at $FOUND_BIN  ✓ (nothing downloaded)"
    elif [ -n "$FOUND_BIN" ]; then
        echo "  rclone at $FOUND_BIN reports '${FOUND_VERSION:-unrecognised}', which is"
        echo "  below $RCLONE_MIN_VERSION — installing the pinned $RCLONE_VERSION alongside it."
    else
        echo "  rclone not installed — installing the pinned $RCLONE_VERSION."
    fi

    if [ "$NEED_INSTALL" -eq 1 ]; then
        TARGET="$(detect_rclone_target)"
        EXPECTED_SHA="$(sha256_for_target "$TARGET")"
        if [ -z "$TARGET" ] || [ -z "$EXPECTED_SHA" ]; then
            echo "✗ rclone: no pinned build recorded for this architecture ($(uname -m))."
            echo "  This script will not install a binary it cannot verify. Install"
            echo "  rclone >= $RCLONE_MIN_VERSION at $RCLONE_INSTALL_PATH by hand and re-run."
            provision_failed
        fi

        ASSET="rclone-${RCLONE_VERSION}-${TARGET}.zip"
        URL="$RCLONE_BASE_URL/$ASSET"

        # Separated from the download failure below on purpose: "this appliance is
        # offline" and "the download was corrupt" need different things from an
        # operator, and a single generic failure would hide which one happened.
        if ! reachable "$URL"; then
            echo "✗ rclone: a HEAD request for $URL did not succeed,"
            echo "  so nothing was downloaded and nothing was installed."
            echo "  Connect this unit to the internet and"
            echo "  re-run, or install rclone >= $RCLONE_MIN_VERSION at"
            echo "  $RCLONE_INSTALL_PATH by hand (download it on another machine"
            echo "  and copy it across)."
            provision_failed
        fi

        TMPDIR_RCLONE="$(mktemp -d)"
        # Covers the download directory AND the staged binary, and stays armed
        # until the staged binary has been asserted and promoted. Nothing is left
        # behind on any exit path, including the checksum-mismatch one: a rejected
        # download must not sit on an SD card whose last incident was a full card.
        # shellcheck disable=SC2064  # expand both paths now, not at trap time
        trap "rm -rf '$TMPDIR_RCLONE'; rm -f '$RCLONE_INSTALL_PATH.new'" EXIT

        echo "  Downloading $ASSET..."
        if ! curl -fsSL --max-time 600 -o "$TMPDIR_RCLONE/$ASSET" "$URL"; then
            echo "✗ rclone: download of $URL failed."
            echo "  Nothing was installed. Re-run with a working connection, or"
            echo "  install rclone >= $RCLONE_MIN_VERSION at $RCLONE_INSTALL_PATH by hand."
            provision_failed
        fi

        echo "  Verifying checksum..."
        if ! ACTUAL_SHA="$(sha256_of "$TMPDIR_RCLONE/$ASSET")"; then
            echo "✗ rclone: neither sha256sum nor shasum is available, so the"
            echo "  download cannot be verified. Nothing was installed."
            provision_failed
        fi
        if [ "$ACTUAL_SHA" != "$EXPECTED_SHA" ]; then
            echo "✗ rclone: CHECKSUM MISMATCH for $ASSET. Nothing was installed."
            echo "    expected $EXPECTED_SHA"
            echo "    got      $ACTUAL_SHA"
            echo "  This is either a corrupted download or a tampered-with one."
            echo "  Do not work around it by installing the file by hand. Re-run; if"
            echo "  it mismatches again, compare the pin in this script against"
            echo "  $RCLONE_BASE_URL/SHA256SUMS before changing anything."
            provision_failed
        fi
        echo "  sha256 $EXPECTED_SHA  ✓"

        if command -v unzip >/dev/null 2>&1; then
            unzip -qq -o "$TMPDIR_RCLONE/$ASSET" -d "$TMPDIR_RCLONE/x"
        elif command -v python3 >/dev/null 2>&1; then
            # -I so the interpreter cannot pick up a module from the archive's own
            # directory; the archive is downloaded content.
            python3 -I -m zipfile -e "$TMPDIR_RCLONE/$ASSET" "$TMPDIR_RCLONE/x"
        else
            echo "✗ rclone: neither unzip nor python3 is available to unpack $ASSET."
            echo "  Nothing was installed. Install unzip and re-run."
            provision_failed
        fi

        # sed, not head: head exits after the first line and would kill find with
        # SIGPIPE, which `set -o pipefail` would turn into an aborted run.
        NEW_BIN="$( { find "$TMPDIR_RCLONE/x" -type f -name rclone || true; } | sed -n '1p' )"
        if [ -z "$NEW_BIN" ]; then
            echo "✗ rclone: $ASSET did not contain an rclone binary. Nothing was installed."
            provision_failed
        fi

        # Stage beside the final path, ASSERT the staged file, and only then
        # promote it. Asserting after the rename would leave an unusable binary
        # at the final path whenever the assertion failed,
        # which is the one state the assertion exists to prevent. An absent rclone
        # is a clear failure; a present, unusable one is a day of debugging.
        mkdir -p "$(dirname "$RCLONE_INSTALL_PATH")"
        install -m 0755 "$NEW_BIN" "$RCLONE_INSTALL_PATH.new"
        STAGED_VERSION="$(rclone_version_of "$RCLONE_INSTALL_PATH.new")"
        if [ -z "$STAGED_VERSION" ] || ! version_at_least "$STAGED_VERSION" "$RCLONE_MIN_VERSION"; then
            echo "✗ rclone: the $RCLONE_VERSION build just unpacked reports"
            echo "  '${STAGED_VERSION:-nothing}', which is below the required"
            echo "  $RCLONE_MIN_VERSION. Refusing to promote it to"
            echo "  $RCLONE_INSTALL_PATH — an rclone that cannot authenticate to B2"
            echo "  would report every backup failure as a credentials problem."
            echo "  Nothing was installed; the staged file has been removed."
            provision_failed
        fi
        mv "$RCLONE_INSTALL_PATH.new" "$RCLONE_INSTALL_PATH"
        rm -rf "$TMPDIR_RCLONE"
        trap - EXIT

        echo "  rclone $STAGED_VERSION at $RCLONE_INSTALL_PATH  ✓"
        FOUND_BIN="$RCLONE_INSTALL_PATH"
        FOUND_VERSION="$STAGED_VERSION"
    fi

    # What the backend will be told to run: whatever was actually accepted above,
    # never the install path by assumption. Checked for existence here, because
    # this value becomes CAPTUA_RCLONE_BIN and a path with no file at it would turn
    # every backup into a silent no-op inside the backend.
    RCLONE_USE_BIN="$FOUND_BIN"
    if [ -z "$RCLONE_USE_BIN" ] || [ ! -x "$RCLONE_USE_BIN" ]; then
        echo "✗ rclone: finished with no executable rclone to record"
        echo "  (resolved to '${RCLONE_USE_BIN:-nothing}'). Nothing was written to"
        echo "  $OFFSITE_ENV_PATH, so this run has not recorded a path with no"
        echo "  file at it. Whatever was recorded before this run is unchanged."
        provision_failed
    fi
    if ! valid_abs_path "$RCLONE_USE_BIN"; then
        reject_value "resolved rclone path" "$RCLONE_USE_BIN" "$ABS_PATH_RULE"
        provision_failed
    fi
    RUN_RCLONE="${FOUND_VERSION:-unrecognised} at $RCLONE_USE_BIN"

    # An apt rclone left on the box is shadowed by /usr/local/bin on PATH, and the
    # value this run will record, if it gets that far, is absolute. Say so anyway:
    # the next person to run `rclone version` by hand in a login shell needs to
    # know which one answered.
    #
    # What it must NOT say is that the backend is pointed at the accepted
    # executable. Nothing has been written yet at this point, and several refusals
    # below exit before offsite.env is written — an undetermined classification, a
    # listing that cannot be bounded, an override in the environment — each of
    # which leaves the previously recorded CAPTUA_RCLONE_BIN in force, whatever it
    # was.
    OTHER_RCLONE=""
    if command -v rclone >/dev/null 2>&1; then
        OTHER_RCLONE="$(command -v rclone)"
    fi
    if [ -n "$OTHER_RCLONE" ] && [ "$OTHER_RCLONE" != "$RCLONE_USE_BIN" ]; then
        OTHER_VERSION="$(rclone_version_of "$OTHER_RCLONE")"
        if [ -n "$OTHER_VERSION" ] && ! version_at_least "$OTHER_VERSION" "$RCLONE_MIN_VERSION"; then
            echo "  ⚠ $OTHER_RCLONE is rclone $OTHER_VERSION (too old for B2). It is left"
            echo "    in place. This run is using $RCLONE_USE_BIN; the settings"
            echo "    line below says whether that got recorded."
        fi
    fi
    echo ""
}

stage_recorded_settings() {
    # ── 2.1 What offsite.env records ────────────────────────────────────────────
    read_offsite_env
    case "$OFFSITE_STATUS" in
        unreadable)
            offsite_read_failed
            ;;
        secret)
            echo "✗ rclone: $OFFSITE_ENV_PATH holds a line shaped like an age"
            echo "  private key (AGE-SECRET-KEY-...). It is not printed, the file was"
            echo "  not read further, and it was not changed. This script never"
            echo "  writes such a value, so the file was edited by something else."
            echo "  Remove that line, or delete the file and re-run to rebuild it."
            provision_failed
            ;;
        malformed)
            offsite_malformed
            run_report
            sync
            exit 0
            ;;
    esac

    # Only this script writes offsite.env, so a path in it is one this script put
    # there. Adopting it is also what keeps a legacy unit's credential path from
    # being overridden: adopted here, it is written back unchanged, and with
    # nothing to adopt the key is left out of the file entirely rather than set to
    # this script's default.
    if [ -n "$OFFSITE_CFG" ]; then
        if ! valid_abs_path "$OFFSITE_CFG"; then
            reject_value "rclone config path recorded in $OFFSITE_ENV_PATH" \
                "$OFFSITE_CFG" "$ABS_PATH_RULE"
            provision_failed
        fi
        RCLONE_CONFIG_PATH="$OFFSITE_CFG"
        CONFIG_PATH_ESTABLISHED=1
    fi
    # --config-path wins over the recorded value: it was typed for this run, by
    # someone looking at this unit, and the recorded value is only ever something
    # an earlier run of this script put there. The two being different is worth
    # printing rather than resolving silently.
    if [ -n "$CONFIG_PATH_ARG" ]; then
        if [ -n "$OFFSITE_CFG" ] && [ "$OFFSITE_CFG" != "$CONFIG_PATH_ARG" ]; then
            echo "  note: --config-path names $CONFIG_PATH_ARG; $OFFSITE_ENV_PATH"
            echo "        records $OFFSITE_CFG. This run inspects and records the"
            echo "        path given on the command line."
        fi
        RCLONE_CONFIG_PATH="$CONFIG_PATH_ARG"
        CONFIG_PATH_ESTABLISHED=1
    fi
    # A path that exists must be a regular file. valid_abs_path checks the SHAPE of
    # the path and nothing about what is at it, and config_remote_state treats any
    # existing path as present. A directory therefore classifies as `unreadable`
    # (rclone refuses to load it), and with key material supplied that reaches the
    # preservation path in 2b, which runs chmod 0600 on it. 0600 on a directory
    # removes search permission: `--config-path /var/lib/captua` would take away the
    # access the appliance user needs to its own state directory. The same path is
    # chmod'd in 2a, 2a-bis and 2c-ante, so the refusal is made once, here, before
    # anything inspects the path and before any chown or chmod can reach it.
    #
    # `-f` follows symlinks, so a link to a DIRECTORY is refused here like a bare
    # directory: the test resolves to the target. A link to a regular file passes,
    # and is meant to: an operator who keeps the config on a mounted volume and
    # links it into place has arranged exactly that, and chown and chmod follow to
    # the target, which is the file they meant. What that leaves is silence about
    # which file was changed, so the link is resolved and named below.
    if [ -e "$RCLONE_CONFIG_PATH" ] && [ ! -f "$RCLONE_CONFIG_PATH" ]; then
        if [ -d "$RCLONE_CONFIG_PATH" ]; then
            FOUND_KIND="a directory"
        else
            FOUND_KIND="not a regular file (a device, socket or pipe)"
        fi
        echo "✗ rclone: refusing the rclone config path $RCLONE_CONFIG_PATH."
        echo "    found: $FOUND_KIND"
        echo "    must be: a regular file, or a path where nothing exists yet"
        echo "  This run would inspect that path, and may set its mode to 0600 and"
        echo "  its owner to $CAPTUA_USER, which on anything but a regular file would"
        echo "  damage something other than a credential. Nothing was written and"
        echo "  nothing was changed. Name the rclone config FILE with --config-path,"
        echo "  or check where $OFFSITE_ENV_PATH records CAPTUA_RCLONE_CONFIG."
        provision_failed
    fi
    # A symlink that survived the test above points at a regular file. Say which
    # one, before the mode and owner of that file are changed: `ls -l` on the path
    # given would show the link's own permissions, not the target's, so an operator
    # reading the report has no other way to see what this run touched. `-f`
    # resolves the whole chain; without it `readlink` gives one hop, which still
    # names something more useful than the path we were handed.
    if [ -L "$RCLONE_CONFIG_PATH" ]; then
        LINK_TARGET="$(readlink -f "$RCLONE_CONFIG_PATH" 2>/dev/null \
                   || readlink "$RCLONE_CONFIG_PATH" 2>/dev/null || true)"
        if [ -n "$LINK_TARGET" ]; then
            echo "  note: $RCLONE_CONFIG_PATH is a symlink to $LINK_TARGET."
            echo "        That file is what this run inspects, and whose mode and"
            echo "        owner it may set."
        else
            echo "  note: $RCLONE_CONFIG_PATH is a symlink whose target could not"
            echo "        be resolved for reporting. The run continues; the target"
            echo "        is a regular file, since the check above resolved it."
        fi
    fi
    SELECTED_REMOTE="$OFFSITE_REMOTE"

    # ── 2.1b The 0.1.0 settings: given, or carried forward ──────────────────────
    # A value given on the command line wins, and a change from what is recorded
    # is printed rather than made silently. With nothing given, what offsite.env
    # records is carried forward, which is how setup.sh and update.sh, which pass
    # neither option, keep them. A recorded value is held to the same rule as a
    # given one: this script wrote it, so one that fails the rule now means the
    # file was changed by something else, and it is not written back.
    if [ -n "$OFFSITE_TENANT_REC" ] && ! valid_tenant "$OFFSITE_TENANT_REC"; then
        reject_value "tenant prefix recorded in $OFFSITE_ENV_PATH" \
            "$OFFSITE_TENANT_REC" "$TENANT_RULE"
        provision_failed
    fi
    if [ -n "$OFFSITE_RECIPIENT_REC" ] && ! valid_age_recipient "$OFFSITE_RECIPIENT_REC"; then
        reject_recipient "$OFFSITE_ENV_PATH" "$OFFSITE_RECIPIENT_REC"
        provision_failed
    fi
    if [ -n "$OFFSITE_READ_REMOTE_REC" ] && ! valid_remote_spec "$OFFSITE_READ_REMOTE_REC"; then
        reject_value "read remote recorded in $OFFSITE_ENV_PATH" \
            "$OFFSITE_READ_REMOTE_REC" "$REMOTE_SPEC_RULE"
        provision_failed
    fi
    if [ -n "$OFFSITE_FISQUA_TOKEN_REC" ] && ! valid_fisqua_token "$OFFSITE_FISQUA_TOKEN_REC"; then
        reject_fisqua_token "recorded in $OFFSITE_ENV_PATH"
        provision_failed
    fi
    if [ -n "$OFFSITE_FISQUA_ENV_REC" ] && ! valid_fisqua_env "$OFFSITE_FISQUA_ENV_REC"; then
        reject_value "Fisqua environment recorded in $OFFSITE_ENV_PATH" \
            "$OFFSITE_FISQUA_ENV_REC" "$FISQUA_ENV_RULE"
        provision_failed
    fi
    TENANT_FINAL="${TENANT_ARG:-$OFFSITE_TENANT_REC}"
    RECIPIENT_FINAL="${RECIPIENT_ARG:-$OFFSITE_RECIPIENT_REC}"
    READ_REMOTE_FINAL="$OFFSITE_READ_REMOTE_REC"
    FISQUA_ENV_FINAL="${FISQUA_ENV_ARG:-$OFFSITE_FISQUA_ENV_REC}"
    # The recorded token is carried forward; 2.2c replaces it when the key file
    # gives one.
    FISQUA_TOKEN_FINAL="$OFFSITE_FISQUA_TOKEN_REC"
    # A different tenant over a recorded one is refused unless --change-tenant
    # says it is meant: nothing moves the objects already uploaded, so a change
    # leaves the unit's images under two prefixes. A recipient change is not
    # guarded the same way: dumps are whole and each one stands alone.
    if [ -n "$TENANT_ARG" ] && [ -n "$OFFSITE_TENANT_REC" ] && [ "$TENANT_ARG" != "$OFFSITE_TENANT_REC" ]; then
        if [ "$CHANGE_TENANT" -ne 1 ]; then
            echo "✗ rclone: refusing to replace the recorded tenant $OFFSITE_TENANT_REC"
            echo "  with $TENANT_ARG. Images already uploaded under $OFFSITE_TENANT_REC/"
            echo "  keep their keys there; new ones would go under $TENANT_ARG/."
            echo "  No credential was written and $OFFSITE_ENV_PATH was not changed."
            echo "  If the change is meant, re-run with --change-tenant beside"
            echo "  --tenant $TENANT_ARG."
            provision_failed
        fi
        echo "  note: --tenant $TENANT_ARG replaces the recorded tenant $OFFSITE_TENANT_REC"
        echo "        (--change-tenant). Images already uploaded under"
        echo "        $OFFSITE_TENANT_REC/ keep their keys there; new ones go under"
        echo "        $TENANT_ARG/."
    fi
    if [ -n "$RECIPIENT_ARG" ] && [ -n "$OFFSITE_RECIPIENT_REC" ] && [ "$RECIPIENT_ARG" != "$OFFSITE_RECIPIENT_REC" ]; then
        echo "  note: --dump-recipient replaces the recorded recipient"
        echo "        $OFFSITE_RECIPIENT_REC."
        echo "        Dumps already uploaded stay encrypted to that one."
    fi
    # No --change-fisqua-env: see THE FISQUA LINK at the top of this file.
    if [ -n "$FISQUA_ENV_ARG" ] && [ -n "$OFFSITE_FISQUA_ENV_REC" ] && [ "$FISQUA_ENV_ARG" != "$OFFSITE_FISQUA_ENV_REC" ]; then
        echo "  note: --fisqua-env $FISQUA_ENV_ARG replaces the recorded $OFFSITE_FISQUA_ENV_REC."
        echo "        The unit's calls to Fisqua go to $FISQUA_ENV_ARG from now on."
    fi
}
