# provision-rclone-credential.sh: part of provision-rclone.sh, which loads it
# with `.` before it reads its options; it is not run on its own and holds
# only function definitions. It holds the run's last steps, each a function
# that provision-rclone.sh calls in order at the top level: the key material,
# the read key and the Fisqua token (stage_key_material), the recorded remote
# and the config file (stage_recorded_remote), the credential written from
# the key material (stage_write_credential) and the runs with no complete key
# material (stage_no_credential).
#
# Version: 0.5.0

stage_key_material() {
    # ── 2.2 Key material ────────────────────────────────────────────────────────

    B2_KEY_ID="$(captua_env B2_KEY_ID)"
    B2_APP_KEY="$(captua_env B2_APP_KEY)"
    B2_BUCKET="$(captua_env OFFSITE_BUCKET)"
    OFFSITE_KEY_FILE="$(captua_env OFFSITE_KEY_FILE)"

    if [ -n "$OFFSITE_KEY_FILE" ]; then
        if [ -r "$OFFSITE_KEY_FILE" ]; then
            [ -n "$B2_KEY_ID" ]  || B2_KEY_ID="$(key_file_value "$OFFSITE_KEY_FILE" KEY_ID)"
            [ -n "$B2_APP_KEY" ] || B2_APP_KEY="$(key_file_value "$OFFSITE_KEY_FILE" APP_KEY)"
            [ -n "$B2_BUCKET" ]  || B2_BUCKET="$(key_file_value "$OFFSITE_KEY_FILE" BUCKET)"
            echo "  read key material from $OFFSITE_KEY_FILE"
        else
            echo "  ⚠ The key file $OFFSITE_KEY_FILE is not readable — ignoring it."
        fi
    fi

    # Validate before any branch can use it. A value that fails here stops the
    # run: it is either an operator's typo, a character pasted invisibly out of
    # the Backblaze console, or an attempt to get syntax into a file a parser
    # reads, and none of those should be written.
    if [ -n "$B2_KEY_ID" ] && ! valid_b2_token "$B2_KEY_ID"; then
        reject_value "B2 key id" "$B2_KEY_ID" "$B2_TOKEN_CLASS"
        provision_failed
    fi
    if [ -n "$B2_APP_KEY" ] && ! valid_b2_token "$B2_APP_KEY"; then
        # The value is deliberately not echoed back: it is a credential.
        echo "✗ rclone: refusing the B2 application key — it must be"
        echo "  $B2_TOKEN_CLASS. The value is not printed here"
        echo "  because it is a secret."
        echo "  This is our check, not B2's: the key is written into an rclone"
        echo "  config file, where a newline or a '[' would add or redirect a"
        echo "  remote. Nothing was written."
        echo "  If you copied the key out of the Backblaze console, copy it again"
        echo "  as plain text: a highlighted copy can carry hidden formatting"
        echo "  characters, and that is the most likely cause of this message."
        provision_failed
    fi
    if [ -n "$B2_BUCKET" ] && ! valid_bucket "$B2_BUCKET"; then
        reject_value "B2 bucket name" "$B2_BUCKET" "$B2_BUCKET_RULE"
        provision_failed
    fi

    HAVE_KEY=0
    if [ -n "$B2_KEY_ID" ] && [ -n "$B2_APP_KEY" ] && [ -n "$B2_BUCKET" ]; then
        HAVE_KEY=1
    fi
    # --replace-credential replaces a credential with the one given to this run,
    # so it means nothing without one. And it renames the config this run
    # inspects, which only the run lock keeps another run from racing.
    if [ "$REPLACE_CREDENTIAL" -eq 1 ] && [ "$HAVE_KEY" -ne 1 ]; then
        echo "✗ rclone: --replace-credential needs key material for this run:"
        echo "  KEY_ID, APP_KEY and BUCKET together, from the key file named by"
        echo "  CAPTUA_OFFSITE_KEY_FILE. It replaces a credential only with one given"
        echo "  to the same run. No credential was moved or written and"
        echo "  $OFFSITE_ENV_PATH was not changed."
        provision_failed
    fi
    if [ "$REPLACE_CREDENTIAL" -eq 1 ] && [ "$LOCK_HELD" -ne 1 ]; then
        echo "✗ rclone: --replace-credential needs the run lock, and this run does"
        echo "  not hold it: flock is not installed. Moving the config aside and"
        echo "  writing a new one must not race another run. No credential was"
        echo "  moved or written and $OFFSITE_ENV_PATH was not changed. Install"
        echo "  util-linux and re-run."
        provision_failed
    fi

    # ── 2.2b The read key ───────────────────────────────────────────────────────
    # From the key file ONLY (READ_KEY_ID, READ_APP_KEY), never from the
    # environment, and never under --advisory. The write key still accepts
    # CAPTUA_B2_KEY_ID and CAPTUA_B2_APP_KEY; the read key does not take on that
    # exposure. update.sh exports every .env key before
    # calling this script, so anything it could read from the environment could
    # be planted by a line in .env — and that includes CAPTUA_OFFSITE_KEY_FILE
    # itself: a CAPTUA_OFFSITE_KEY_FILE= line in .env would feed whatever file it
    # names into the rclone config on every update. update.sh is the one caller
    # that passes --advisory, so under --advisory the read key is never written:
    # READ_KEY_ID is read only to compare it with KEY_ID, so that a file giving
    # both remotes the same key is refused there exactly as on a plain run, and
    # HAVE_READ_KEY stays 0. An operator adds the read key with a plain run.
    # The same token class as the write key, for the same reason: both values go
    # into the same INI file. The application key is never printed.
    #
    # No bucket of its own. The backend restores a freed file by appending its
    # object key, the same key the upload wrote, to CAPTUA_OFFSITE_READ_REMOTE
    # (read_remote_path in offsite_free.py, backend/free-local-space), so the read
    # remote must name the bucket the uploads went to, and it is derived from it.
    B2_READ_KEY_ID=""
    B2_READ_APP_KEY=""
    READ_KEY_FOR_COMPARISON_ONLY=0
    if [ -n "$OFFSITE_KEY_FILE" ] && [ -r "$OFFSITE_KEY_FILE" ]; then
        B2_READ_KEY_ID="$(key_file_value "$OFFSITE_KEY_FILE" READ_KEY_ID)"
        B2_READ_APP_KEY="$(key_file_value "$OFFSITE_KEY_FILE" READ_APP_KEY)"
        if [ "$ADVISORY" -eq 1 ] && { [ -n "$B2_READ_KEY_ID" ] || [ -n "$B2_READ_APP_KEY" ]; }; then
            READ_KEY_FOR_COMPARISON_ONLY=1
            # The application key is dropped at once; only the id is kept, for
            # the same-id comparison below.
            B2_READ_APP_KEY=""
            echo "  note: the read key is not written under --advisory, which is how"
            echo "        update.sh calls this script; CAPTUA_OFFSITE_KEY_FILE can come"
            echo "        from .env there. Its id is still compared with the upload"
            echo "        key's. Run this script without --advisory to add it."
        fi
    fi
    if [ -n "$B2_READ_KEY_ID" ] && ! valid_b2_token "$B2_READ_KEY_ID"; then
        reject_value "B2 read key id" "$B2_READ_KEY_ID" "$B2_TOKEN_CLASS"
        provision_failed
    fi
    if [ -n "$B2_READ_APP_KEY" ] && ! valid_b2_token "$B2_READ_APP_KEY"; then
        echo "✗ rclone: refusing the B2 read application key — it must be"
        echo "  $B2_TOKEN_CLASS. The value is not printed here"
        echo "  because it is a secret. No credential was written and"
        echo "  $OFFSITE_ENV_PATH was not changed."
        echo "  If you copied the key out of the Backblaze console, copy it again"
        echo "  as plain text: a highlighted copy can carry hidden formatting"
        echo "  characters, and that is the most likely cause of this message."
        provision_failed
    fi
    # One key for both remotes would give the upload remote read access, or the
    # read remote write access, depending on which key it was: the separation the
    # two remotes exist for would be gone without anything failing. So the same
    # key id for both is refused outright, before anything is written. The key id
    # is not printed: it would only repeat what the operator supplied twice.
    if [ -n "$B2_KEY_ID" ] && [ -n "$B2_READ_KEY_ID" ] && [ "$B2_KEY_ID" = "$B2_READ_KEY_ID" ]; then
        echo "✗ rclone: the read key id is the same as the upload key id."
        echo "  The upload remote [$RCLONE_REMOTE_NAME] and the read remote"
        echo "  [$RCLONE_READ_REMOTE_NAME] must hold different keys: the upload key"
        echo "  writes and lists only, and the read key lists and reads only."
        echo "  No credential was written and $OFFSITE_ENV_PATH was not changed."
        echo "  Issue a separate read key for this unit and re-run."
        provision_failed
    fi
    HAVE_READ_KEY=0
    if [ "$READ_KEY_FOR_COMPARISON_ONLY" -eq 1 ]; then
        # Compared above; never written. Cleared so that nothing below can use it.
        B2_READ_KEY_ID=""
    elif [ -n "$B2_READ_KEY_ID" ] && [ -n "$B2_READ_APP_KEY" ]; then
        HAVE_READ_KEY=1
    elif [ -n "$B2_READ_KEY_ID" ] || [ -n "$B2_READ_APP_KEY" ]; then
        # Half a read key is an operator part way through, exactly as half a write
        # key is: said, and not written.
        if [ -n "$B2_READ_KEY_ID" ]; then READ_MISSING="READ_APP_KEY"; else READ_MISSING="READ_KEY_ID"; fi
        echo "  ⚠ INCOMPLETE read key material — missing: $READ_MISSING."
        echo "    No read remote will be written by this run."
        RUN_READ_CRED="not written: incomplete read key material (missing $READ_MISSING)"
    fi

    # ── 2.2c The Fisqua token ───────────────────────────────────────────────────
    # From the key file ONLY (FISQUA_TOKEN), never from the environment, and never
    # under --advisory, for the read key's reasons above: update.sh exports every
    # .env key and passes --advisory, and CAPTUA_OFFSITE_KEY_FILE can come from .env
    # there. Under --advisory the line is not validated or used, and what
    # offsite.env records is carried forward.
    #
    # The token reaches only variables, builtins and the file: key_file_value
    # names the key on sed's command line, not the value, and nothing here
    # echoes it. No call is made to Fisqua to check it (see THE FISQUA LINK).
    if [ -n "$OFFSITE_KEY_FILE" ] && [ -r "$OFFSITE_KEY_FILE" ]; then
        FISQUA_TOKEN_GIVEN="$(key_file_value "$OFFSITE_KEY_FILE" FISQUA_TOKEN)"
        if [ "$ADVISORY" -eq 1 ] && [ -n "$FISQUA_TOKEN_GIVEN" ]; then
            FISQUA_TOKEN_GIVEN=""
            echo "  note: the Fisqua token is not written under --advisory, which is"
            echo "        how update.sh calls this script; CAPTUA_OFFSITE_KEY_FILE can"
            echo "        come from .env there. Any token $OFFSITE_ENV_PATH records"
            echo "        is kept. Run this script without --advisory to add or"
            echo "        replace it."
        fi
    fi
    if [ -n "$FISQUA_TOKEN_GIVEN" ]; then
        if ! valid_fisqua_token "$FISQUA_TOKEN_GIVEN"; then
            FISQUA_TOKEN_GIVEN=""
            reject_fisqua_token "from the key file (FISQUA_TOKEN)"
            provision_failed
        fi
        if [ -n "$OFFSITE_FISQUA_TOKEN_REC" ] && [ "$FISQUA_TOKEN_GIVEN" != "$OFFSITE_FISQUA_TOKEN_REC" ]; then
            echo "  note: the key file's FISQUA_TOKEN replaces the recorded Fisqua"
            echo "        token (neither is printed)."
        fi
        FISQUA_TOKEN_FINAL="$FISQUA_TOKEN_GIVEN"
    fi
    # The base URL is https://<tenant>.fisqua.org (staging:
    # https://<tenant>.staging.fisqua.org), so a token with no tenant is a token
    # for no site. Refused whether it was given now or recorded before.
    if [ -n "$FISQUA_TOKEN_FINAL" ] && [ -z "$TENANT_FINAL" ]; then
        echo "✗ rclone: refusing the Fisqua token: this unit has no tenant prefix,"
        echo "  given with --tenant or recorded in $OFFSITE_ENV_PATH, and the"
        echo "  unit's calls to Fisqua go to https://<tenant>.fisqua.org, or"
        echo "  https://<tenant>.staging.fisqua.org in staging. The token"
        echo "  is not printed. No credential was written and $OFFSITE_ENV_PATH"
        echo "  was not changed. Re-run with --tenant NAME beside the key file."
        provision_failed
    fi
    # The same for the environment: the host is <tenant>.fisqua.org or
    # <tenant>.staging.fisqua.org, and with neither recorded the backend would
    # hold a token it has no URL for, and say nothing.
    if [ -n "$FISQUA_TOKEN_FINAL" ] && [ -z "$FISQUA_ENV_FINAL" ]; then
        echo "✗ rclone: refusing the Fisqua token: no Fisqua environment is given"
        echo "  with --fisqua-env or recorded in $OFFSITE_ENV_PATH, and the"
        echo "  environment decides the host the unit calls:"
        echo "  https://<tenant>.fisqua.org or https://<tenant>.staging.fisqua.org."
        echo "  The token is not printed. No credential was written and"
        echo "  $OFFSITE_ENV_PATH was not changed. Re-run with"
        echo "  --fisqua-env production or --fisqua-env staging beside the key file."
        provision_failed
    fi


    # A recorded read remote that names the upload remote is refused HERE, before
    # 2b can publish a credential: refused after the fresh write, it would leave a
    # config in place that the next run would preserve and the operator would have
    # to move aside by hand. With a read key supplied the recorded value is replaced,
    # so there is nothing to refuse. reconcile_recorded_read_remote keeps the same
    # check as a backstop.
    if [ "$HAVE_READ_KEY" -eq 0 ] && [ -n "$READ_REMOTE_FINAL" ]; then
        RECORDED_READ_NAME="${READ_REMOTE_FINAL%%:*}"
        if [ "$RECORDED_READ_NAME" = "$RCLONE_REMOTE_NAME" ] \
                || { [ -n "$OFFSITE_REMOTE" ] && [ "$RECORDED_READ_NAME" = "${OFFSITE_REMOTE%%:*}" ]; }; then
            echo "✗ rclone: $OFFSITE_ENV_PATH records CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL,"
            echo "  which names the upload remote [$RECORDED_READ_NAME]. The read remote must"
            echo "  be a section of its own, holding a different key. No credential was"
            echo "  written and $OFFSITE_ENV_PATH was not changed. Remove that line, or"
            echo "  supply READ_KEY_ID and READ_APP_KEY in the key file to write"
            echo "  [$RCLONE_READ_REMOTE_NAME]."
            RUN_READ_CRED="refused: the recorded read remote names the upload remote"
            run_report
            provision_failed
        fi
    fi
}

stage_recorded_remote() {
    # ── 2.3 Which remote is recorded, and what is in the config file ────────────
    # The name inspected is taken from the recorded settings, not fixed to the
    # remote this script writes: inspecting [b2unit] when the recorded remote is
    # "missing:archive" would report a working remote that is not the one
    # recorded.
    #
    # A spec is "<remote>:<bucket>". Anything else is not something to interpret.
    SELECTED_NAME=""
    SELECTED_MALFORMED=0
    if [ -n "$SELECTED_REMOTE" ]; then
        case "$SELECTED_REMOTE" in
            *:*)
                SELECTED_NAME="${SELECTED_REMOTE%%:*}"
                if [ -z "$SELECTED_NAME" ] || [ -z "${SELECTED_REMOTE#*:}" ]; then
                    SELECTED_MALFORMED=1
                    SELECTED_NAME=""
                fi
                ;;
            *) SELECTED_MALFORMED=1 ;;
        esac
    fi

    # When key material is being written, the remote that matters is the one about
    # to be written, not whatever is recorded now. With nothing recorded, ask about
    # the remote this script writes, so the unconfigured path still reports the
    # state of the file it would write rather than assuming there is nothing there.
    CHECK_NAME="$SELECTED_NAME"
    if [ "$HAVE_KEY" -eq 1 ] || [ -z "$CHECK_NAME" ]; then
        CHECK_NAME="$RCLONE_REMOTE_NAME"
    fi

    # ── 2.3a --replace-credential ───────────────────────────────────────────────
    # A unit paired again with Fisqua (NEH-345) is handed NEW keys for the same
    # workspace, and 2b would preserve the credential it already holds. With
    # --replace-credential, and only with complete key material (refused above
    # otherwise), the config this run would inspect — RCLONE_CONFIG_PATH, chosen
    # by the same rule as always: --config-path, else the recorded
    # CAPTUA_RCLONE_CONFIG, else the default — is moved aside, under the lock, to
    # <path>.replaced-<UTC time>, and the run goes on as for a unit with no
    # credential: 2b writes the new file whole.
    #
    # The moved file holds the previous credential, so it keeps its owner, loses
    # any group and other access, and is never printed. Until the new settings
    # are recorded in offsite.env, a failure anywhere puts it back exactly
    # (provision_failed calls undo_replacement), replacing any new file this run
    # left at the path. Once they are recorded, the replacement stands and the
    # moved file is kept. A symlink at the path is moved aside as a link; its
    # target is not touched.
    if [ "$REPLACE_CREDENTIAL" -eq 1 ]; then
        if [ -e "$RCLONE_CONFIG_PATH" ] || [ -L "$RCLONE_CONFIG_PATH" ]; then
            REPLACED_PATH="$RCLONE_CONFIG_PATH.replaced-$(date -u +%Y%m%dT%H%M%SZ)"
            if [ -e "$REPLACED_PATH" ] || [ -L "$REPLACED_PATH" ]; then
                echo "✗ rclone: --replace-credential would move $RCLONE_CONFIG_PATH"
                echo "  to $REPLACED_PATH, and something is already there."
                echo "  No credential was moved or written and $OFFSITE_ENV_PATH was"
                echo "  not changed. Re-run in a moment."
                provision_failed
            fi
            if [ ! -L "$RCLONE_CONFIG_PATH" ]; then
                REPLACED_MODE="$(file_mode_of "$RCLONE_CONFIG_PATH")"
            fi
            # Signals held across the rename, as for the publication of
            # offsite.env: REPLACE_PENDING becomes 1 exactly when the file is
            # aside, so a signal at any point either finds nothing to undo or
            # puts it back.
            replace_hold_signals
            if mv -- "$RCLONE_CONFIG_PATH" "$REPLACED_PATH"; then MV_ST=0; else MV_ST=1; fi
            if [ -e "$REPLACED_PATH" ] || [ -L "$REPLACED_PATH" ]; then
                REPLACE_PENDING=1
            fi
            replace_release_signals
            if [ "$REPLACE_PENDING" -ne 1 ]; then
                echo "✗ rclone: --replace-credential could not move $RCLONE_CONFIG_PATH"
                echo "  aside. No credential was written and $OFFSITE_ENV_PATH was"
                echo "  not changed."
                provision_failed
            fi
            if [ ! -L "$REPLACED_PATH" ] && ! chmod go-rwx "$REPLACED_PATH"; then
                echo "✗ rclone: --replace-credential could not remove group and other"
                echo "  access from $REPLACED_PATH."
                provision_failed
            fi
            echo "  --replace-credential: moved $RCLONE_CONFIG_PATH aside to"
            echo "    $REPLACED_PATH"
            echo "    It holds the previous credential (not printed). It is kept,"
            echo "    owner unchanged, with no access for group or others. If this"
            echo "    run fails before it records the new settings, it is put back."
            RUN_REPLACED="moved the previous config to $REPLACED_PATH; the run did not reach the point of recording the new settings"
        else
            echo "  --replace-credential: $RCLONE_CONFIG_PATH does not exist, so there"
            echo "    is nothing to move aside."
            RUN_REPLACED="nothing to move aside: $RCLONE_CONFIG_PATH did not exist"
        fi
    fi
    CONFIG_STATE="$(config_remote_state "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$CHECK_NAME")"

    # ── 2.4 The classification could not be run ─────────────────────────────────
    # FIRST, before any branch that prints a diagnosis. `undetermined` means this
    # script does not know what is in that file, and every branch below reasons
    # from knowing: reaching one of them, a working credential plus a failed check
    # would get a false failure diagnosis.
    #
    # A failed check is not an answer. It stops the run through provision_failed,
    # so setup.sh fails and update.sh carries on, and nothing is written either
    # way: not knowing must not authorise writing a credential over that file.
    if [ "$CONFIG_STATE" = "undetermined" ]; then
        echo "✗ rclone: could not classify $RCLONE_CONFIG_PATH, so this run makes"
        echo "  NO claim about what it holds and changed nothing."
        echo "  The file exists. Reading it means asking rclone for its config as"
        echo "  JSON, inside a ${RCLONE_READ_TIMEOUT}-second bound, and reading that JSON with"
        echo "  python3. One of those did not finish: the bound expired, the"
        echo "  invocation could not run, python3 is absent, or what came back"
        echo "  could not be parsed. rclone has NOT refused the file — it was not"
        echo "  heard from. Not knowing is not the same as the file being empty,"
        echo "  and it does not authorise writing a credential over it."
        if ! command -v python3 >/dev/null 2>&1; then
            echo "  python3 is not installed on this unit, which is the likely"
            echo "  cause. Install it and re-run."
        else
            echo "  Read the file yourself with:"
            echo "    sudo -u $CAPTUA_USER $RCLONE_USE_BIN --config \\"
            echo "        $RCLONE_CONFIG_PATH config dump"
        fi
        provision_failed
    fi

    if [ "$SELECTED_MALFORMED" -eq 1 ] && [ "$HAVE_KEY" -eq 0 ]; then
        echo "  ⚠ The recorded CAPTUA_OFFSITE_REMOTE is not a remote specification:"
        echo "        $SELECTED_REMOTE"
        echo "    It must be <remote>:<bucket>, e.g. $RCLONE_REMOTE_NAME:<bucket>."
        echo "    Nothing was changed. Supply this unit's key material to rewrite"
        echo "    it, or delete $OFFSITE_ENV_PATH and re-run."
        read_key_unused "the recorded upload remote is not a remote specification"
        echo ""
        print_key_instructions
        run_report
        sync
        exit 0
    fi

    # ── 2a. The recorded remote is backed by a complete credential ──────────────
    # Never overwritten, never re-derived. Re-assert the mode and owner, which is
    # what drifts (a cloned SD card, a file copied in as root), and rewrite
    # offsite.env so what it records is current.
    if [ "$HAVE_KEY" -eq 0 ] && [ -n "$SELECTED_NAME" ] && [ "$CONFIG_STATE" = "complete" ]; then
        chown "$CAPTUA_USER:$CAPTUA_USER" "$RCLONE_CONFIG_PATH"
        chmod 0600 "$RCLONE_CONFIG_PATH"
        describe_config_state "  "
        echo "  It was left untouched; mode 0600, owner $CAPTUA_USER re-asserted."
        RUN_CRED="$RUN_CRED; mode 0600, owner $CAPTUA_USER re-asserted"
        # CONFIG_PATH_ESTABLISHED is deliberately NOT set here. This branch found
        # a complete section named $CHECK_NAME at the path it was inspecting, and
        # a section name is not evidence that this is the file the recorded remote
        # is served from — see the note on CONFIG_PATH_ESTABLISHED for the
        # counterexample in which treating it as evidence promotes the wrong
        # file. If offsite.env recorded a path, or --config-path named one, it is already established
        # and gets written back; if neither did, the key stays out and whatever
        # .env sets stays in force.
        #
        # A read key supplied now goes in beside the recorded remote, on the same
        # bucket — and only into an established config path; see
        # provision_read_remote.
        provision_read_remote "$SELECTED_NAME" "${SELECTED_REMOTE#*:}" kept
        offsite_write_or_fail "$SELECTED_REMOTE"
        sync
        probe_read_listing_once
        run_report
        exit 0
    fi

    # ── 2a-bis. A remote is recorded but its credential is not usable ───────────
    # Either the config has no section for that remote at all, or it has one that
    # is missing type, account or key. Preserved, not overwritten, and not
    # overwritten even when fresh key material is to hand for a DIFFERENT remote
    # name: this script does not delete a credential an operator may have
    # half-typed, and it cannot tell a half-typed one from a truncated one.
    if [ "$HAVE_KEY" -eq 0 ] && [ -n "$SELECTED_NAME" ]; then
        echo "  ⚠ $OFFSITE_ENV_PATH records CAPTUA_OFFSITE_REMOTE=$SELECTED_REMOTE, and"
        echo "    this run found no usable [$SELECTED_NAME] credential behind it."
        describe_config_state "    "
        if [ "$CONFIG_STATE" = "incomplete" ]; then
            chown "$CAPTUA_USER:$CAPTUA_USER" "$RCLONE_CONFIG_PATH"
            chmod 0600 "$RCLONE_CONFIG_PATH"
            echo "      mode 0600, owner $CAPTUA_USER re-asserted; the file is"
            echo "      otherwise left exactly as it is."
            RUN_CRED="$RUN_CRED; mode 0600, owner $CAPTUA_USER re-asserted"
        fi
        echo ""
        echo "    This is not a deliberate no-op. Nothing here will overwrite that"
        echo "    credential, including a re-run with key material: it may be"
        echo "    something an operator was part way through. Resolve it one of"
        echo "    two ways:"
        echo "      • move the credential aside and provision a new one:"
        echo "          sudo mv $RCLONE_CONFIG_PATH $RCLONE_CONFIG_PATH.bad"
        echo "          sudo CAPTUA_OFFSITE_KEY_FILE=<file> $SCRIPT_DIR/provision-rclone.sh"
        echo "      • or, if this unit is not meant to back up offsite, clear"
        echo "        CAPTUA_OFFSITE_REMOTE wherever it is set."
        read_key_unused "the recorded upload remote has no usable credential"
        echo ""
        print_key_instructions
        run_report
        sync
        exit 0
    fi
}

stage_write_credential() {
    # ── 2b. Key material was supplied ───────────────────────────────────────────
    if [ "$HAVE_KEY" -eq 1 ]; then
        # ONLY a config file that does not exist authorises writing one. Every
        # other state — complete, incomplete, foreign, unreadable — preserves what
        # is there, and `undetermined` never gets this far. Under
        # --replace-credential, 2.3a has already moved the existing file aside,
        # so the state here is `missing` and the rule is unchanged.
        #
        # `missing` rather than "no section of ours" because the write below
        # produces the config file WHOLE: on a file that exists and holds another
        # remote, writing it would delete that remote along with everything else
        # in it. And `unreadable` must not authorise an overwrite either; nor may
        # any parser's verdict of absence, since a parser that disagrees with
        # rclone can report a config rclone reads perfectly as absent, and
        # absence reaches this path.
        #
        # ONE EXCEPTION, and it is not a replacement: the credential is the one
        # this script wrote on an earlier run that then failed before it could
        # record anything. That run wrote the section, read it back, and then
        # could not write offsite.env (a full card, say). Without this exception,
        # re-running with the same key file would find a complete section,
        # preserve it, and never publish the settings; a later run with no key
        # cannot recover it either, because 2a needs a recorded remote and none
        # was recorded.
        #
        # So when the section is complete and its key id and type are the ones
        # supplied, the file is left exactly as it is and the run goes on to
        # publish the settings. Only the key id is compared: the application key
        # is not read, and the section holds no bucket — rclone's b2 remote takes
        # the bucket from the remote specification, not from the config — so the
        # bucket is checked only against a recorded remote, which must be absent
        # or already name this bucket. On the interrupted run this exists for,
        # nothing is recorded, so nothing here verifies the bucket: a matching
        # key id beside a mistyped bucket would resume and record the mistake.
        # The listing probe at the end is what would say so, which is why this
        # path runs it rather than exiting first. A different id, a different
        # recorded remote, or a comparison that could not be made takes the
        # preservation path below unchanged.
        #
        # CONFIG_PATH_ESTABLISHED is NOT set by finding a match: the note on that
        # variable explains why a section found at an inspected path does not
        # establish it, and a matching id there is no better evidence than a
        # matching section name. If the path was not established some other way,
        # CAPTUA_RCLONE_CONFIG stays out of offsite.env.
        RESUME_INTERRUPTED=0
        if [ "$CONFIG_STATE" = "complete" ] \
                && { [ -z "$SELECTED_REMOTE" ] \
                     || [ "$SELECTED_REMOTE" = "$RCLONE_REMOTE_NAME:$B2_BUCKET" ]; } \
                && [ "$(config_section_key_id_matches "$RCLONE_USE_BIN" \
                    "$RCLONE_CONFIG_PATH" "$RCLONE_REMOTE_NAME" "$B2_KEY_ID")" = "match" ]; then
            RESUME_INTERRUPTED=1
        fi
        if [ "$RESUME_INTERRUPTED" -eq 1 ]; then
            echo "  $RCLONE_CONFIG_PATH already holds a complete [$RCLONE_REMOTE_NAME]"
            echo "  remote with the key id supplied, so it was not rewritten. Its"
            echo "  application key was not compared. Publishing the settings."
            chown "$CAPTUA_USER:$CAPTUA_USER" "$RCLONE_CONFIG_PATH"
            chmod 0600 "$RCLONE_CONFIG_PATH"
            echo "  mode 0600, owner $CAPTUA_USER re-asserted."
            RUN_CRED="left the complete [$RCLONE_REMOTE_NAME] section in $RCLONE_CONFIG_PATH untouched (same key id as supplied); mode 0600, owner $CAPTUA_USER re-asserted"
            provision_read_remote "$RCLONE_REMOTE_NAME" "$B2_BUCKET" new
            offsite_write_or_fail "$RCLONE_REMOTE_NAME:$B2_BUCKET"
            sync
            probe_listing_once
            probe_read_listing_once
            run_report
            exit 0
        fi
        if [ "$CONFIG_STATE" != "missing" ]; then
            echo "  ⚠ $RCLONE_CONFIG_PATH already exists and was NOT replaced."
            echo "    The key material supplied was not used."
            describe_config_state "    "
            chown "$CAPTUA_USER:$CAPTUA_USER" "$RCLONE_CONFIG_PATH"
            chmod 0600 "$RCLONE_CONFIG_PATH"
            echo "    mode 0600, owner $CAPTUA_USER re-asserted."
            RUN_CRED="not written: $RCLONE_CONFIG_PATH already exists and was preserved; mode 0600, owner $CAPTUA_USER re-asserted"
            echo ""
            echo "    To replace it with the key material you supplied, move it"
            echo "    aside and re-run:"
            echo "      sudo mv $RCLONE_CONFIG_PATH $RCLONE_CONFIG_PATH.bad"
            echo "      sudo CAPTUA_OFFSITE_KEY_FILE=<file> $SCRIPT_DIR/provision-rclone.sh"
            read_key_unused "the upload key supplied was not written"
            # This exits nonzero, so setup.sh stops and update.sh carries on. An
            # operator supplied a credential for this unit and the unit is holding
            # a different one: either the key material is wrong or the file is,
            # and a fresh unit must not be handed over with that unresolved. The
            # benign case — a run interrupted between writing the credential and
            # publishing the settings, where the installed credential IS the one
            # supplied — resumes above and never reaches here, so what reaches
            # here is only a credential this script cannot account for.
            #
            # update.sh calls this script --advisory, where provision_failed
            # prints its note and returns 0: an update to a working appliance is
            # not the moment to stop over an offsite credential, and the next run
            # tries again.
            run_report
            sync
            provision_failed
        fi

        # Written here rather than through `rclone config create` so the
        # application key never appears in the process table, where any other user
        # on the box could read it out of /proc while this runs. The format is
        # exactly what rclone v1.75.2's own `config create b2unit b2 ...`
        # produces, verified against it: for the b2 backend `key` is stored in
        # plain text, which is why the file's mode is the only thing protecting it.
        echo "  Writing $RCLONE_CONFIG_PATH..."
        mkdir -p "$(dirname "$RCLONE_CONFIG_PATH")"
        RCLONE_CONF_TMP="$(mktemp "${RCLONE_CONFIG_PATH}.XXXXXX")"
        # shellcheck disable=SC2064  # expand the path now, not at trap time
        trap "rm -f '$RCLONE_CONF_TMP'" EXIT
        chmod 0600 "$RCLONE_CONF_TMP"
        cat > "$RCLONE_CONF_TMP" <<RCLONE_CONF
# Digitization Toolkit — per-unit offsite remote (NEH-249, NEH-227).
# Written by scripts/provision-rclone.sh at deployment. NEVER commit this
# file: it holds this unit's B2 application key in plain text, which is how
# rclone stores B2 credentials. Mode 0600, owned by the appliance user.
# The key is scoped to one bucket with writeFiles + listFiles only.
[$RCLONE_REMOTE_NAME]
type = b2
hard_delete = false
account = $B2_KEY_ID
key = $B2_APP_KEY
RCLONE_CONF
        # The read section, when a read key was supplied, goes into the same new
        # file and is published with it, by the same non-replacing `ln`.
        if [ "$HAVE_READ_KEY" -eq 1 ]; then
            emit_read_section >> "$RCLONE_CONF_TMP"
        fi
        chown "$CAPTUA_USER:$CAPTUA_USER" "$RCLONE_CONF_TMP"
        # `ln` and not `mv`: the publish must be atomic AND non-replacing.
        #
        # `mv` over the final path replaces whatever is there without being
        # asked, which would make the whole "only `missing` authorises a write"
        # rule depend on the classification above still being true by the time the
        # write happens. Between those two points another invocation can publish
        # a credential of its own, and a `mv` would delete it — the run
        # lock makes that window small rather than absent, and a unit whose
        # flock(1) is missing has no lock at all. `ln` fails with EEXIST instead,
        # which is the answer this path wants: a credential that arrived while we
        # were working is a credential this script does not replace, exactly like
        # one that was there from the start.
        #
        # Both names refer to one inode, so the mode and owner set on the
        # temporary file are the mode and owner of the published file; removing
        # the temporary name afterwards leaves the published one intact. `mv` is
        # still right for offsite.env, which this script alone writes and which
        # it rebuilds whole on every run by design.
        if ! ln "$RCLONE_CONF_TMP" "$RCLONE_CONFIG_PATH" 2>/dev/null; then
            echo "✗ rclone: could not put the new credential at $RCLONE_CONFIG_PATH."
            echo "  The most likely reason is that something created that file"
            echo "  while this run was working — another provision-rclone.sh, most"
            echo "  likely. This script does not replace a credential it did not"
            echo "  write, so nothing was replaced and the key material supplied"
            echo "  was not used. $OFFSITE_ENV_PATH was not updated either."
            echo "  Look at what is there now and re-run:"
            echo "    sudo ls -l $RCLONE_CONFIG_PATH"
            provision_failed
        fi
        rm -f "$RCLONE_CONF_TMP"
        trap - EXIT
        echo "  mode 0600, owner $CAPTUA_USER  ✓"
        RUN_CRED="wrote a [$RCLONE_REMOTE_NAME] section to $RCLONE_CONFIG_PATH (mode 0600, owner $CAPTUA_USER)"
        CONFIG_PATH_ESTABLISHED=1

        # Verify what was just written really reads back as a complete credential
        # before recording it. Writing the file and trusting it are two different
        # things.
        WROTE_STATE="$(config_remote_state "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$RCLONE_REMOTE_NAME")"
        if [ "$WROTE_STATE" != "complete" ]; then
            echo "✗ rclone: the credential just written to $RCLONE_CONFIG_PATH does"
            echo "  not read back as a complete [$RCLONE_REMOTE_NAME] remote"
            echo "  (classified: $WROTE_STATE)."
            echo "  $OFFSITE_ENV_PATH was NOT updated, so this run recorded nothing"
            echo "  pointing at a credential it could not read back. What was"
            echo "  recorded before this run, here or in the project .env, is"
            echo "  unchanged."
            provision_failed
        fi
        if [ "$HAVE_READ_KEY" -eq 1 ]; then
            WROTE_READ_STATE="$(config_remote_state "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$RCLONE_READ_REMOTE_NAME")"
            WROTE_READ_ID="$(config_section_key_id_matches "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" \
                            "$RCLONE_READ_REMOTE_NAME" "$B2_READ_KEY_ID")"
            WROTE_UP_ID="$(config_section_key_id_matches "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" \
                            "$RCLONE_REMOTE_NAME" "$B2_READ_KEY_ID")"
            if [ "$WROTE_READ_STATE" != "complete" ] || [ "$WROTE_READ_ID" != "match" ] \
                    || [ "$WROTE_UP_ID" != "differ" ]; then
                echo "✗ rclone: the credential just written to $RCLONE_CONFIG_PATH does"
                echo "  not read back as a complete [$RCLONE_READ_REMOTE_NAME] remote holding the"
                echo "  read key id, beside a [$RCLONE_REMOTE_NAME] that does not"
                echo "  (classified: $WROTE_READ_STATE; read key id: $WROTE_READ_ID;"
                echo "  upload section against the read key id: $WROTE_UP_ID)."
                echo "  That file, with both sections as written, is left in place;"
                echo "  $OFFSITE_ENV_PATH was NOT updated, so nothing points at it."
                echo "  Move it aside before re-running: this script will not replace it."
                RUN_READ_CRED="written to $RCLONE_CONFIG_PATH and left there; it did not read back, and offsite.env was not updated"
                run_report
                provision_failed
            fi
            RUN_READ_CRED="wrote a [$RCLONE_READ_REMOTE_NAME] section to $RCLONE_CONFIG_PATH beside [$RCLONE_REMOTE_NAME]"
            READ_CONFIRMED=1
            READ_BUCKET="$B2_BUCKET"
            READ_REMOTE_FINAL="$RCLONE_READ_REMOTE_NAME:$B2_BUCKET"
        else
            reconcile_recorded_read_remote "$RCLONE_REMOTE_NAME" "$B2_BUCKET" fresh
        fi

        if [ -n "$SELECTED_REMOTE" ] && [ "$SELECTED_REMOTE" != "$RCLONE_REMOTE_NAME:$B2_BUCKET" ]; then
            echo "  note: replacing the recorded remote $SELECTED_REMOTE"
        fi
        offsite_write_or_fail "$RCLONE_REMOTE_NAME:$B2_BUCKET"
        replacement_final
        sync

        probe_listing_once
        probe_read_listing_once
        run_report
        exit 0
    fi
}

stage_no_credential() {
    # ── 2c. No remote is recorded and no complete key material was supplied ─────

    # ── 2c-ante. The bucket alone, over a credential that is already complete ───
    # This is the recovery the note at the end of this script tells an operator to
    # run:
    #
    #   sudo CAPTUA_OFFSITE_BUCKET=<bucket> provision-rclone.sh \
    #       --config-path <the file that holds the credential>
    #
    # A bucket alone makes B2_BUCKET non-empty with no key id and no application
    # key beside it, so the partial-key branch below would catch it and report
    # "INCOMPLETE key material — missing: KEY_ID APP_KEY" — correct for an
    # operator half way through typing a new credential, and wrong for this one,
    # where the credential is already there and only the selector is missing.
    #
    # So it runs BEFORE the partial-key branch, and it is narrow: ONLY the bucket
    # supplied, nothing recorded, rclone reading the credential as complete, and
    # the config path ESTABLISHED rather than inferred. A key id or an application
    # key alongside the bucket is an operator part way through a NEW credential.
    # Nothing here creates or replaces a credential.
    #
    # The last of those four conditions exists because this branch writes
    # CAPTUA_OFFSITE_REMOTE, and a
    # selector recorded without the path its credential is in names a remote the
    # backend may not find — so the path has to be recorded beside it. What it may
    # NOT do is infer the path from the fact that a complete section of the right
    # NAME happens to be at the path it was inspecting: that would promote a stale
    # credential at the default path over a working one named in .env. The path
    # is therefore required to come from offsite.env or from --config-path, and
    # the refusal below says so.
    if [ -n "$B2_BUCKET" ] && [ -z "$B2_KEY_ID" ] && [ -z "$B2_APP_KEY" ] \
            && [ "$CONFIG_STATE" = "complete" ] && [ "$CONFIG_PATH_ESTABLISHED" -eq 0 ]; then
        echo "  ⚠ a bucket was supplied with no key material, which is the"
        echo "    bucket-only recovery, and this run has no established config"
        echo "    path to record beside the remote it would write."
        describe_config_state "    "
        echo "    That path is this script's default: $OFFSITE_ENV_PATH records no"
        echo "    CAPTUA_RCLONE_CONFIG and no --config-path was given. A section named"
        echo "    [$CHECK_NAME] is this script's own remote name, which is not evidence"
        echo "    that this is the credential the recorded remote uses. Nothing was"
        echo "    changed. Name the file that holds it and re-run:"
        echo "      sudo CAPTUA_OFFSITE_BUCKET=$B2_BUCKET \\"
        echo "          $SCRIPT_DIR/provision-rclone.sh \\"
        echo "          --config-path $RCLONE_CONFIG_PATH"
        read_key_unused "the bucket-only recovery was refused"
        provision_failed
    fi
    if [ -n "$B2_BUCKET" ] && [ -z "$B2_KEY_ID" ] && [ -z "$B2_APP_KEY" ] \
            && [ "$CONFIG_STATE" = "complete" ]; then
        chown "$CAPTUA_USER:$CAPTUA_USER" "$RCLONE_CONFIG_PATH"
        chmod 0600 "$RCLONE_CONFIG_PATH"
        describe_config_state "  "
        echo "  It was left untouched — no credential was created or replaced."
        echo "  mode 0600, owner $CAPTUA_USER  ✓"
        RUN_CRED="$RUN_CRED; mode 0600, owner $CAPTUA_USER re-asserted"
        # CONFIG_PATH_ESTABLISHED is already 1 — the branch above refuses this
        # recovery otherwise — so the path written beside the selector is one
        # offsite.env recorded or --config-path named, never one inferred here.
        provision_read_remote "$CHECK_NAME" "$B2_BUCKET" new
        offsite_write_or_fail "$CHECK_NAME:$B2_BUCKET"
        sync
        probe_read_listing_once
        echo ""
        echo "  The bucket was taken on trust: it is recorded as supplied, and"
        echo "  nothing here checked that this unit's key can reach it. If the"
        echo "  next backup fails, check the bucket name first:"
        echo "    sudo -u $CAPTUA_USER $RCLONE_USE_BIN --config $RCLONE_CONFIG_PATH \\"
        echo "        lsf --max-depth 1 $CHECK_NAME:$B2_BUCKET"
        run_report
        exit 0
    fi

    # Partial key material is an operator half way through, not a disabled unit.
    if [ -n "$B2_KEY_ID" ] || [ -n "$B2_APP_KEY" ] || [ -n "$B2_BUCKET" ]; then
        MISSING_PARTS=""
        [ -n "$B2_KEY_ID" ]  || MISSING_PARTS="$MISSING_PARTS KEY_ID"
        [ -n "$B2_APP_KEY" ] || MISSING_PARTS="$MISSING_PARTS APP_KEY"
        [ -n "$B2_BUCKET" ]  || MISSING_PARTS="$MISSING_PARTS BUCKET"
        echo "  ⚠ INCOMPLETE key material — missing:$MISSING_PARTS"
        echo "    No remote was recorded, and nothing already on this unit was"
        echo "    changed. This script writes a credential only from all three"
        echo "    values together: two of them are an operator part way through"
        echo "    typing, not a credential to write."
        read_key_unused "the upload key material is incomplete"
        echo ""
        print_key_instructions
        run_report
        sync
        exit 0
    fi

    # Nothing is recorded and no key material was supplied. offsite.env is still
    # written, because it records which rclone the backend runs, and that is a fact
    # about this unit whether or not it backs up. What it does NOT do is declare
    # CAPTUA_OFFSITE_REMOTE, and it declares CAPTUA_RCLONE_CONFIG only when this run
    # established that path.
    #
    # An explicit empty CAPTUA_OFFSITE_REMOTE might seem to state "disabled" more
    # clearly than an absent key, but it states it to the wrong audience:
    # offsite.env is later than .env in the backend's env_file tuple, so an empty
    # declaration here overrides .env with nothing, and on a unit configured
    # through .env it would turn a working backup off.
    #
    # Nothing below claims to have disabled anything, and nothing below says what
    # the backend will do: this script does not read .env and cannot speak for
    # what it sets. It reports the file it inspected, and stops there.
    read_key_unused "no upload remote is recorded or being written"
    # A read remote reads what the upload remote wrote. With no upload remote
    # recorded there is nothing for it to read beside, so it is dropped rather
    # than carried forward; one naming the upload remote was refused above.
    if [ -n "$READ_REMOTE_FINAL" ]; then
        echo "  ⚠ CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL was recorded with no upload"
        echo "    remote beside it. It was dropped from $OFFSITE_ENV_PATH."
        RUN_READ_CRED="dropped the recorded $READ_REMOTE_FINAL: no upload remote is recorded"
        READ_REMOTE_FINAL=""
    fi
    offsite_write_or_fail ""
    sync
    describe_config_state "  "
    if [ "$CONFIG_STATE" = "complete" ]; then
        echo "    Nothing this script wrote names it. If that credential is meant"
        echo "    to be used, name this unit's bucket and the file the credential"
        echo "    is in, which needs no new credential:"
        echo "      sudo CAPTUA_OFFSITE_BUCKET=<bucket> \\"
        echo "          $SCRIPT_DIR/provision-rclone.sh \\"
        echo "          --config-path $RCLONE_CONFIG_PATH"
    elif [ "$CONFIG_STATE" = "missing" ]; then
        echo "    No credential file there, which is expected until this unit has"
        echo "    been issued a key. That path is the only one this run looked at."
    fi
    echo ""
    print_key_instructions
    run_report
}
