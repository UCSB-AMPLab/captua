# provision-rclone-config.sh: part of provision-rclone.sh, which loads it with
# `.` before it reads its options; it is not run on its own and holds only
# function definitions. It holds the rclone config file's state and the
# listing probes, the read remote (provision_read_remote), the run report,
# --replace-credential's undo, the failure exits (provision_failed,
# on_unexpected_error), the run lock's helpers, the key instructions and
# read_key_unused.
#
# Version: 0.5.0

config_remote_state() {   # <rclone> <file> <remote>
    local rc_bin="$1" f="$2" want="$3" dump st state
    # The remote name is printed in the messages below, so a name outside this
    # class is not interpreted at all — it is reported as undetermined, which
    # blocks the overwrite path like every other uncertain answer.
    if ! [[ "$want" =~ ^[A-Za-z0-9_.-]+$ ]]; then
        echo "undetermined"; return 0
    fi
    [ -e "$f" ] || { echo "missing"; return 0; }
    if [ ! -x "$rc_bin" ] || ! command -v python3 >/dev/null 2>&1; then
        echo "undetermined"; return 0
    fi
    # `if cmd; then` and not `set +e`: an ERR trap fires on a failing command
    # whether or not errexit is on, and only a condition context suppresses
    # it. With `set +e` here, a config rclone cannot load would trip the trap
    # inside this command substitution and the caller would get the generic
    # "stopped unexpectedly" abort instead of the diagnosis below.
    #
    # --ask-password=false because this runs unattended, from setup.sh and
    # from update.sh: rclone otherwise prompts for the password of an
    # encrypted config, the prompt goes to a suppressed stderr, and the run
    # hangs. That flag is not a bound on the invocation — see bounded.
    if dump="$(bounded "$RCLONE_READ_TIMEOUT" "$rc_bin" --config "$f" \
                   --ask-password=false config dump 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    # TWO DIFFERENT ANSWERS.
    #
    # Status 1 is rclone having been asked and having refused the file: `config
    # dump` exits 1 on a config it cannot load, which is what `unreadable`
    # names.
    #
    # Any other nonzero status is the INSPECTION not finishing, and says
    # nothing about the file. timeout(1) exits 124 when the deadline expires,
    # 125 when the bound itself could not be applied, 126 when the command is
    # not executable and 127 when it is not found, and the -k follow-up KILL
    # lands as 137. Reporting a deadline that expired on a config whose
    # password command never returns as "rclone cannot load it" would be a
    # verdict on the file, from a clock running out.
    #
    # Exit 1 for a config it refuses is what rclone 1.70.2 was verified to do
    # on an unparseable line. If some other refusal of its own returns a
    # different status, this reads it as undetermined, which is the safe
    # direction: no claim is made, the run stops through provision_failed, and
    # nothing is authorised to write over the file.
    if [ "$st" -eq 1 ]; then
        echo "unreadable"; return 0
    fi
    if [ "$st" -ne 0 ]; then
        echo "undetermined"; return 0
    fi
    # $dump holds this unit's B2 application key. It goes to python on stdin
    # and is never echoed.
    if state="$(printf '%s' "$dump" \
                  | python3 -I -c "$CONFIG_DUMP_CLASSIFIER" "$want" 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    # The check itself failing is not a field being missing. Saying
    # `incomplete` here would be a claim about the credential made on no
    # evidence, and could report a usable one as unusable.
    if [ "$st" -ne 0 ]; then
        echo "undetermined"; return 0
    fi
    # `unreadable` is deliberately not in this list: it is established by
    # rclone's own exit status above, never by the classifier, which only ever
    # sees output rclone exited 0 to produce.
    case "$state" in
        complete|incomplete|foreign|undetermined) echo "$state" ;;
        *) echo "undetermined" ;;
    esac
}

config_section_key_id_matches() {   # <rclone> <file> <remote> <supplied key id>
    local rc_bin="$1" f="$2" want="$3" supplied="$4" dump st answer
    if ! [[ "$want" =~ ^[A-Za-z0-9_.-]+$ ]] || [ ! -f "$f" ] \
            || [ ! -x "$rc_bin" ] || ! command -v python3 >/dev/null 2>&1; then
        echo "unknown"; return 0
    fi
    if dump="$(bounded "$RCLONE_READ_TIMEOUT" "$rc_bin" --config "$f" \
                   --ask-password=false config dump 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    if [ "$st" -ne 0 ]; then
        echo "unknown"; return 0
    fi
    if answer="$(printf '%s' "$dump" \
                   | CAPTUA_CMP_KEY_ID="$supplied" \
                     python3 -I -c "$CONFIG_ID_COMPARER" "$want" 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    if [ "$st" -ne 0 ]; then
        echo "unknown"; return 0
    fi
    case "$answer" in
        match|differ) echo "$answer" ;;
        *) echo "unknown" ;;
    esac
}

reachable() {
    curl -fsS --head --max-time 15 "$1" >/dev/null 2>&1
}

# host_answers <url>: whether the server answers at all. Any HTTP status is an
# answer, 4xx and 5xx included (api.backblazeb2.com answers a bare HEAD with
# 405); only a connection that cannot be made (refused, a name that does not
# resolve, TLS, a timeout) is not, and curl then reports status 000. The
# listing probes that follow test the credentials themselves. reachable(),
# which fails on a 4xx, stays for the download, where a 404 means the asset
# is not there.
host_answers() {
    local code
    code="$(curl -sS --head --max-time 15 -o /dev/null -w '%{http_code}' "$1" 2>/dev/null)" || return 1
    [ -n "$code" ] && [ "$code" != 000 ]
}

probe_listing_once() {
    # Called on both paths that record a remote: the one that just wrote a
    # credential, and the resume in 2b that found the supplied key id already
    # in place. The resume needs it more, not less: the section holds no
    # bucket, so a key id can match while the bucket supplied beside it is
    # mistyped, and this listing is the only thing that would say so.
    #
    # Best-effort, never fatal: one listing call, so that a mistyped key
    # surfaces here instead of half an hour later as something that reads as a
    # credentials problem. It LISTS; it writes nothing, because the only
    # capability worth confirming without side effects is the one a failed
    # listing already explains. Not attempted at all when api.backblazeb2.com
    # does not answer — being unable to ask is not an answer, so it must not be
    # reported as one, and must not fail the run.
    #
    # WHAT A SUCCESS ESTABLISHES, AND NOTHING MORE: that this invocation of
    # this rclone, with this config file, listed that remote and exited 0. It
    # is NOT "the key can list the bucket". The environment can redefine the
    # remote out from under the listing — RCLONE_CONFIG_B2UNIT_TYPE=local makes
    # `rclone lsf b2unit:scripts` list a local directory and exit 0 — which is
    # why §2 refuses to run at all when such a variable is set, and why the
    # line this prints says a listing succeeded rather than what the key can
    # do.
    #
    # WHAT IT LISTS. With a tenant prefix recorded, the prefix: that is the
    # only part of the bucket the backend ever lists (remote_dir() and
    # remote_path() in backend app/core/catalogue_backup.py and
    # image_upload.py both address <remote>/<tenant>/...), and a key scoped to
    # that prefix, as an upload key may be, is refused a listing of the bucket
    # root while every listing the backend makes succeeds. A wrong key id,
    # application key or bucket still fails the probe, and it asks the same
    # question the read probe asks, of the same place. With no tenant, the
    # backend uploads nothing (configured_tenant), and the probe lists the
    # bucket.
    #
    # Nothing is inferred from the two probes together. Both keys may list,
    # so a failed upload listing beside a successful read listing does not
    # say which key is which.
    local where="$RCLONE_REMOTE_NAME:$B2_BUCKET"
    if [ -n "$TENANT_FINAL" ]; then
        where="$RCLONE_REMOTE_NAME:$B2_BUCKET/$TENANT_FINAL"
    fi
    if host_answers "https://api.backblazeb2.com"; then
        echo "  Listing $where once..."
        # --ask-password=false for the same reason the classification carries
        # it, and `bounded` for the same reason too: the flags below are
        # per-operation and idle timeouts, not a maximum runtime, and this
        # call happens AFTER the credential and offsite.env are both written,
        # which is the worst place in the script to stall.
        if bounded "$RCLONE_PROBE_TIMEOUT" \
                "$RCLONE_USE_BIN" --config "$RCLONE_CONFIG_PATH" \
                --ask-password=false lsf --max-depth 1 \
                --retries 1 --low-level-retries 1 --contimeout 10s --timeout 20s \
                "$where" >/dev/null 2>&1; then
            echo "  a listing of $where succeeded  ✓"
            RUN_PROBE="a listing of $where succeeded"
        else
            echo "  ⚠ the listing of $where did not succeed. The"
            echo "    remote is recorded; check the key id, the application key, the"
            echo "    bucket name, and that the key grants listFiles there. Run"
            echo "    this to see what rclone says:"
            echo "      sudo -u $CAPTUA_USER $RCLONE_USE_BIN --config $RCLONE_CONFIG_PATH \\"
            echo "          lsf --max-depth 1 $where"
            RUN_PROBE="a listing of $where did not succeed"
        fi
    else
        echo "  (api.backblazeb2.com did not answer from here: no connection could be"
        echo "  made, so no listing was attempted)"
        RUN_PROBE="not attempted: api.backblazeb2.com did not answer (no connection)"
    fi
}

config_others_digest() {   # <rclone> <file> <section to leave out>
    local rc_bin="$1" f="$2" skip="$3" dump st out
    if [ ! -f "$f" ] || [ ! -x "$rc_bin" ] || ! command -v python3 >/dev/null 2>&1; then
        echo "undetermined"; return 0
    fi
    if dump="$(bounded "$RCLONE_READ_TIMEOUT" "$rc_bin" --config "$f" \
                   --ask-password=false config dump 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    if [ "$st" -ne 0 ]; then
        echo "undetermined"; return 0
    fi
    if out="$(printf '%s' "$dump" | python3 -I -c "$CONFIG_OTHERS_DIGEST" "$skip" 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    if [ "$st" -ne 0 ] || ! [[ "$out" =~ ^[0-9a-f]{64}$ ]]; then
        echo "undetermined"; return 0
    fi
    echo "$out"
}

# The read section, in the format the upload section is written in. A heredoc,
# so the application key is never on an argument list. No hard_delete line:
# that setting governs what rclone does when it deletes, and this key cannot.
emit_read_section() {
    cat <<RCLONE_READ_CONF
# Read key for restoring freed files (CAPTUA_OFFSITE_READ_REMOTE): listFiles and
# readFiles only, under this unit's tenant prefix. Never the upload key.
[$RCLONE_READ_REMOTE_NAME]
type = b2
account = $B2_READ_KEY_ID
key = $B2_READ_APP_KEY
RCLONE_READ_CONF
}

# What a refusal leaves is stated exactly: no [b2read] was written and
# offsite.env was not touched. Anything else this run had already done, such
# as re-asserting the config file's mode and owner, is in the report printed
# with it.
read_refused() {   # read_refused <lines...>: print, report, stop
    local line
    for line in "$@"; do echo "$line"; done
    echo "  The read key supplied was not used. No [$RCLONE_READ_REMOTE_NAME] section was written and $OFFSITE_ENV_PATH was not changed."
    RUN_READ_CRED="not written: refused (see above)"
    run_report
    provision_failed
}

# A recorded read remote, carried forward when no read key is supplied, is
# checked against the upload remote this run records beside it:
#
#   • naming the upload remote itself is refused: the two keys would be one;
#   • on another bucket, it is DROPPED when this run records a new upload
#     remote (fresh, new) — the restore would read a bucket the uploads do not
#     go to — and REFUSED when the upload remote is the one already recorded
#     (kept), where the pair as recorded is inconsistent and this script will
#     not choose between them;
#   • after a fresh write, whose config this run produced whole, a read remote
#     with no complete section in it is dropped as well;
#   • otherwise it is carried forward, with a warning when rclone finds no
#     complete section behind it.
reconcile_recorded_read_remote() {   # <upload remote name> <bucket> <fresh|new|kept>
    local up="$1" bucket="$2" mode="$3" name rbucket state
    [ -n "$READ_REMOTE_FINAL" ] || return 0
    name="${READ_REMOTE_FINAL%%:*}"
    rbucket="${READ_REMOTE_FINAL#*:}"
    if [ "$name" = "$up" ] || [ "$name" = "$RCLONE_REMOTE_NAME" ]; then
        echo "✗ rclone: $OFFSITE_ENV_PATH records CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL,"
        echo "  which names the upload remote [$name]. The read remote must be a"
        echo "  section of its own, holding a different key. $OFFSITE_ENV_PATH"
        echo "  was not changed. Remove that line, or supply READ_KEY_ID and"
        echo "  READ_APP_KEY in the key file to write [$RCLONE_READ_REMOTE_NAME]."
        RUN_READ_CRED="refused: the recorded read remote names the upload remote"
        run_report
        provision_failed
    fi
    if [ "$rbucket" != "$bucket" ]; then
        if [ "$mode" = "kept" ]; then
            echo "✗ rclone: $OFFSITE_ENV_PATH records CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL,"
            echo "  on bucket $rbucket, not the upload remote's bucket $bucket. A"
            echo "  restore reads the objects the upload wrote, so the two must share"
            echo "  a bucket. $OFFSITE_ENV_PATH was not changed; correct or remove"
            echo "  that line and re-run."
            RUN_READ_CRED="refused: the recorded read remote is on another bucket"
            run_report
            provision_failed
        fi
        echo "  ⚠ CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL was recorded on bucket"
        echo "    $rbucket, and this run records the upload remote on $bucket. It"
        echo "    was dropped from $OFFSITE_ENV_PATH. Supply READ_KEY_ID and"
        echo "    READ_APP_KEY to write a read remote for $bucket."
        RUN_READ_CRED="dropped the recorded $READ_REMOTE_FINAL: another bucket than $bucket"
        READ_REMOTE_FINAL=""
        return 0
    fi
    if [ "$mode" = "fresh" ]; then
        state="$(config_remote_state "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$name")"
        if [ "$state" != "complete" ]; then
            echo "  ⚠ CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL was recorded, and the"
            echo "    config this run wrote has no complete [$name] section. It was"
            echo "    dropped from $OFFSITE_ENV_PATH. Supply READ_KEY_ID and"
            echo "    READ_APP_KEY to write one."
            RUN_READ_CRED="dropped the recorded $READ_REMOTE_FINAL: no [$name] in the config this run wrote"
            READ_REMOTE_FINAL=""
            return 0
        fi
    fi
    warn_recorded_read_remote
}

# Put the read key beside an upload credential that is already installed and
# complete at RCLONE_CONFIG_PATH. Called only from the paths that go on to
# record <upload remote>:<bucket>, before offsite.env is written, so that a
# read remote is never recorded ahead of the section behind it.
provision_read_remote() {   # <upload remote name> <bucket> <new|kept>
    local up_name="$1" bucket="$2" mode="$3" same state target before after d_old d_new
    if [ "$HAVE_READ_KEY" -ne 1 ]; then
        reconcile_recorded_read_remote "$up_name" "$bucket" "$mode"
        return 0
    fi
    if ! valid_bucket "$bucket"; then
        read_refused "✗ rclone: the upload remote's bucket part '$bucket' is not a bucket" \
                     "  name ($B2_BUCKET_RULE), so no read remote can be derived from it."
    fi
    if [ "$up_name" = "$RCLONE_READ_REMOTE_NAME" ]; then
        read_refused "✗ rclone: the upload remote is named [$up_name], which is the name" \
                     "  this script gives the read remote. One section cannot hold both keys."
    fi
    # The checks below only READ the file. The two that guard a WRITE — an
    # established path and the run lock — come after the state check in mode
    # `new`, so that a [b2read] already holding the supplied key resumes: 2b's
    # resume is a run interrupted after it wrote that config itself.
    #
    # In mode `kept` the established path comes FIRST, before anything is
    # recorded. There the config was not written by this run or its
    # interrupted predecessor, and a complete [b2read] at a path nobody named
    # is the same non-evidence a complete [b2unit] there is (see
    # CONFIG_PATH_ESTABLISHED): recording it would point the restore at a
    # credential this run cannot vouch for.
    if [ "$mode" != "new" ] && [ "$CONFIG_PATH_ESTABLISHED" -ne 1 ]; then
        read_refused "✗ rclone: the read remote would be recorded from $RCLONE_CONFIG_PATH, and" \
                     "  this run has not established that file as the backend's config:" \
                     "  $OFFSITE_ENV_PATH records no CAPTUA_RCLONE_CONFIG and no" \
                     "  --config-path was given. Name the file that holds [$up_name]" \
                     "  with --config-path and re-run."
    fi
    same="$(config_section_key_id_matches "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$up_name" "$B2_READ_KEY_ID")"
    case "$same" in
        differ) ;;
        match)
            read_refused "✗ rclone: the upload remote [$up_name] in $RCLONE_CONFIG_PATH already" \
                         "  holds the key id supplied as the READ key. The two remotes must" \
                         "  hold different keys. Issue a separate read key and re-run."
            ;;
        *)
            read_refused "✗ rclone: could not confirm that the upload remote [$up_name] in" \
                         "  $RCLONE_CONFIG_PATH holds a different key id from the read key" \
                         "  supplied, and the two must differ."
            ;;
    esac
    state="$(config_remote_state "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$RCLONE_READ_REMOTE_NAME")"
    case "$state" in
        complete)
            if [ "$(config_section_key_id_matches "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" \
                    "$RCLONE_READ_REMOTE_NAME" "$B2_READ_KEY_ID")" = "match" ]; then
                echo "  $RCLONE_CONFIG_PATH already holds a complete [$RCLONE_READ_REMOTE_NAME]"
                echo "  remote with the read key id supplied, so it was not rewritten."
                RUN_READ_CRED="left the complete [$RCLONE_READ_REMOTE_NAME] section in $RCLONE_CONFIG_PATH untouched (same key id as supplied)"
                READ_CONFIRMED=1
                READ_BUCKET="$bucket"
                READ_REMOTE_FINAL="$RCLONE_READ_REMOTE_NAME:$bucket"
                return 0
            fi
            read_refused "✗ rclone: $RCLONE_CONFIG_PATH already holds a complete" \
                         "  [$RCLONE_READ_REMOTE_NAME] remote with a different key id, or one" \
                         "  this run could not compare. It was NOT replaced. To replace" \
                         "  it, remove that section by hand and re-run."
            ;;
        foreign) ;;
        *)
            read_refused "✗ rclone: $RCLONE_CONFIG_PATH holds a [$RCLONE_READ_REMOTE_NAME] section" \
                         "  this run cannot use or will not replace (classified: $state)."
            ;;
    esac

    # From here on the file is rewritten. Appending to a file is writing it,
    # and this run may only write a config it has established as the one the
    # backend reads — the same rule the bucket-only recovery follows, for the
    # same counterexample.
    if [ "$CONFIG_PATH_ESTABLISHED" -ne 1 ]; then
        read_refused "✗ rclone: the read key would be added to $RCLONE_CONFIG_PATH, and this" \
                     "  run has not established that file as the backend's config:" \
                     "  $OFFSITE_ENV_PATH records no CAPTUA_RCLONE_CONFIG and no" \
                     "  --config-path was given. Name the file that holds [$up_name]" \
                     "  with --config-path and re-run."
    fi
    # The rename replaces the file, so unlike the upload write it is not safe
    # against a second run without the lock: the second run's file would be
    # renamed over, or rename over, this one's.
    if [ "$LOCK_HELD" -ne 1 ]; then
        read_refused "✗ rclone: refusing to add the read key to $RCLONE_CONFIG_PATH without" \
                     "  the run lock: flock is not installed, so this run is not" \
                     "  serialised against another copy of itself, and adding a section" \
                     "  replaces the file. Install util-linux and re-run."
    fi

    target="$RCLONE_CONFIG_PATH"
    if [ -L "$target" ]; then
        if ! target="$(readlink -f "$RCLONE_CONFIG_PATH" 2>/dev/null)" || [ ! -f "$target" ]; then
            read_refused "✗ rclone: could not resolve the symlink $RCLONE_CONFIG_PATH to the file" \
                         "  the read key would be added to."
        fi
    fi
    # The resolved target is named in a trap, in mktemp's template and in
    # messages; it is held to the same class as every other path here.
    if ! valid_abs_path "$target"; then
        reject_value "resolved rclone config path" "$target" "$ABS_PATH_RULE"
        read_refused "  (The symlink $RCLONE_CONFIG_PATH resolves to that path.)"
    fi
    if ! before="$(sha256_of "$target")" || [ -z "$before" ]; then
        read_refused "✗ rclone: could not take a checksum of $target before changing it."
    fi
    d_old="$(config_others_digest "$RCLONE_USE_BIN" "$target" "$RCLONE_READ_REMOTE_NAME")"
    if [ "$d_old" = "undetermined" ]; then
        read_refused "✗ rclone: could not read $target as rclone does before changing it."
    fi
    echo "  Adding the [$RCLONE_READ_REMOTE_NAME] remote to $target..."
    if ! READ_TMP="$(mktemp "${target}.XXXXXX")"; then
        READ_TMP=""
        read_refused "✗ rclone: could not create a temporary file beside $target."
    fi
    # Single quotes: the path is read from the variable when the trap fires,
    # never pasted into the trap's text.
    trap 'rm -f -- "$READ_TMP"' EXIT
    if ! chmod 0600 "$READ_TMP" \
            || ! { cat "$target"
                   if [ -n "$(tail -c 1 "$target")" ]; then echo; fi
                   emit_read_section; } > "$READ_TMP" \
            || ! chown "$CAPTUA_USER:$CAPTUA_USER" "$READ_TMP"; then
        rm -f -- "$READ_TMP"; trap - EXIT
        read_refused "✗ rclone: could not write the new $target beside the old one." \
                     "  The existing file was left exactly as it was."
    fi
    d_new="$(config_others_digest "$RCLONE_USE_BIN" "$READ_TMP" "$RCLONE_READ_REMOTE_NAME")"
    state="$(config_remote_state "$RCLONE_USE_BIN" "$READ_TMP" "$RCLONE_READ_REMOTE_NAME")"
    same="$(config_section_key_id_matches "$RCLONE_USE_BIN" "$READ_TMP" "$RCLONE_READ_REMOTE_NAME" "$B2_READ_KEY_ID")"
    if ! after="$(sha256_of "$target")"; then after=""; fi
    if [ "$state" != "complete" ] || [ "$same" != "match" ] \
            || [ "$d_new" = "undetermined" ] || [ "$d_new" != "$d_old" ] \
            || [ "$after" != "$before" ]; then
        rm -f -- "$READ_TMP"; trap - EXIT
        read_refused "✗ rclone: the new $target was not promoted. Before the rename, rclone" \
                     "  had to read it as a complete [$RCLONE_READ_REMOTE_NAME] with the read key" \
                     "  id and every other section unchanged, and the old file had to be" \
                     "  unchanged since it was copied; one of those did not hold" \
                     "  ([$RCLONE_READ_REMOTE_NAME]: $state, key id: $same, other sections:" \
                     "  $( [ "$d_new" = "$d_old" ] && echo unchanged || echo "changed or unread")," \
                     "  old file: $( [ "$after" = "$before" ] && echo unchanged || echo "changed or unread"))." \
                     "  The existing file was left exactly as it was."
    fi
    if ! mv -- "$READ_TMP" "$target"; then
        rm -f -- "$READ_TMP"; trap - EXIT
        read_refused "✗ rclone: could not put the new $target in place. The existing file" \
                     "  was left exactly as it was."
    fi
    trap - EXIT
    echo "  mode 0600, owner $CAPTUA_USER  ✓"
    RUN_READ_CRED="added a [$RCLONE_READ_REMOTE_NAME] section to $target (mode 0600, owner $CAPTUA_USER); the other sections read back unchanged"
    READ_CONFIRMED=1
    READ_BUCKET="$bucket"
    READ_REMOTE_FINAL="$RCLONE_READ_REMOTE_NAME:$bucket"
}

# With no read key supplied, a recorded read remote is carried forward. Say so
# when rclone finds no complete section behind it in the file inspected — a
# statement about that file, not about whether a restore would work.
warn_recorded_read_remote() {
    local name state
    [ -n "$READ_REMOTE_FINAL" ] || return 0
    name="${READ_REMOTE_FINAL%%:*}"
    state="$(config_remote_state "$RCLONE_USE_BIN" "$RCLONE_CONFIG_PATH" "$name")"
    if [ "$state" != "complete" ]; then
        echo "  ⚠ $OFFSITE_ENV_PATH records CAPTUA_OFFSITE_READ_REMOTE=$READ_REMOTE_FINAL,"
        echo "    and rclone does not read a complete [$name] section in"
        echo "    $RCLONE_CONFIG_PATH (classified: $state). It is carried forward"
        echo "    unchanged. Supply READ_KEY_ID and READ_APP_KEY to write one."
    fi
}

probe_read_listing_once() {
    # The read key is scoped to the tenant prefix, so the listing is of that
    # prefix: a listing of the bucket root is refused to a prefix-scoped key
    # whatever else is right. Best-effort and never fatal, like the upload
    # probe, and with the same limit on what a success establishes.
    [ "$READ_CONFIRMED" -eq 1 ] || return 0
    if [ -z "$TENANT_FINAL" ]; then
        RUN_READ_PROBE="not attempted: no tenant prefix to list under"
        return 0
    fi
    if host_answers "https://api.backblazeb2.com"; then
        echo "  Listing $RCLONE_READ_REMOTE_NAME:$READ_BUCKET/$TENANT_FINAL once..."
        if bounded "$RCLONE_PROBE_TIMEOUT" \
                "$RCLONE_USE_BIN" --config "$RCLONE_CONFIG_PATH" \
                --ask-password=false lsf --max-depth 1 \
                --retries 1 --low-level-retries 1 --contimeout 10s --timeout 20s \
                "$RCLONE_READ_REMOTE_NAME:$READ_BUCKET/$TENANT_FINAL" >/dev/null 2>&1; then
            echo "  a listing of $RCLONE_READ_REMOTE_NAME:$READ_BUCKET/$TENANT_FINAL succeeded  ✓"
            RUN_READ_PROBE="a listing of $RCLONE_READ_REMOTE_NAME:$READ_BUCKET/$TENANT_FINAL succeeded"
        else
            echo "  ⚠ the listing of $RCLONE_READ_REMOTE_NAME:$READ_BUCKET/$TENANT_FINAL did not"
            echo "    succeed. The read remote is recorded; check the read key id, its"
            echo "    application key, and that it grants listFiles and readFiles under"
            echo "    $TENANT_FINAL/ in that bucket."
            RUN_READ_PROBE="a listing of $RCLONE_READ_REMOTE_NAME:$READ_BUCKET/$TENANT_FINAL did not succeed"
        fi
    else
        RUN_READ_PROBE="not attempted: api.backblazeb2.com did not answer (no connection)"
    fi
}

#
# rclone takes remote definitions from the environment as well as from its
# config file. RCLONE_CONFIG_<REMOTE>_<FIELD> defines or overrides one field of
# one remote, whether or not that remote is in the config file at all, and
# RCLONE_B2_<FIELD> overrides a field for every b2 remote. Verified against
# rclone 1.70.2 on 2026-10-16: with RCLONE_CONFIG_B2UNIT_TYPE=local,
# `rclone lsf b2unit:scripts` lists the local scripts/ directory and exits 0 —
# a successful listing that reached no bucket. RCLONE_B2_KEY= empty works from
# the other side: the config dump reports a complete section and the key rclone
# would actually use is empty.
#
# So with any of those set, neither the classification of the config file nor a
# successful listing says anything about the credential or the bucket. This
# does NOT model rclone's precedence rules — which variable wins over which
# file is exactly the arithmetic this script does not do. It detects that an
# override is present and stops claiming.
#
# Names only, never values: RCLONE_B2_KEY holds a key.
rclone_env_overrides() {
    local names n out=""
    names="$(compgen -e 2>/dev/null || true)"
    while IFS= read -r n; do
        case "$n" in
            RCLONE_CONFIG*|RCLONE_B2_*) out="$out $n" ;;
        esac
    done <<< "$names"
    printf '%s\n' "${out# }"
}

note_options_not_recorded() {
    [ "$OPTIONS_NOTE_PRINTED" -eq 0 ] || return 0
    if [ "$SETTINGS_WRITTEN" -eq 0 ] && { [ -n "$TENANT_ARG" ] || [ -n "$RECIPIENT_ARG" ] \
            || [ -n "$FISQUA_ENV_ARG" ] || [ -n "$FISQUA_TOKEN_GIVEN" ]; }; then
        OPTIONS_NOTE_PRINTED=1
        echo "  note: $OFFSITE_ENV_PATH was not written by this run, so the"
        echo "        --tenant, --dump-recipient, --fisqua-env or FISQUA_TOKEN"
        echo "        given was NOT recorded."
    fi
}

run_report() {
    echo ""
    echo "  What this run did:"
    echo "    rclone       $RUN_RCLONE"
    echo "    credential   $RUN_CRED"
    echo "    bucket probe $RUN_PROBE"
    echo "    read key     $RUN_READ_CRED"
    echo "    read probe   $RUN_READ_PROBE"
    echo "    settings     $RUN_SETTINGS"
    if [ "$REPLACE_CREDENTIAL" -eq 1 ]; then
        echo "    replaced     $RUN_REPLACED"
    fi
    note_options_not_recorded
    echo ""
    echo "  That is an account of this run, not a verdict on the unit. This"
    echo "  script does not report whether offsite backup is working: that is"
    echo "  a question about whether a backup has actually run and been"
    echo "  verified, which is answered from this unit's own backup records in"
    echo "  the Captua interface. Do not infer it from the lines above."
    echo ""
    echo "  One scope note that applies to every line above: this script reads"
    echo "  and writes $OFFSITE_ENV_PATH only. The project"
    echo "  .env can set the same keys, and nothing here inspects it."
    echo ""
}

# The two renames that change what --replace-credential would undo — the move
# aside, and the publication of offsite.env — run with signals held: a signal
# is recorded, not acted on, until the state matches what the rename did.
replace_hold_signals() {
    [ "$REPLACE_CREDENTIAL" -eq 1 ] || return 0
    REPLACE_SIGNAL=0
    trap 'REPLACE_SIGNAL=1' INT TERM HUP
}

replace_release_signals() {
    [ "$REPLACE_CREDENTIAL" -eq 1 ] || return 0
    if [ "$REPLACE_PENDING" -eq 1 ]; then
        trap 'replace_interrupted' INT TERM HUP
    else
        trap - INT TERM HUP
    fi
    if [ "$REPLACE_SIGNAL" -eq 1 ]; then
        replace_interrupted
    fi
}

# offsite.env now names the new credential: nothing may restore the old one.
replace_published() {
    [ "$REPLACE_PENDING" -eq 1 ] || return 0
    REPLACE_PENDING=0
    REPLACE_FINAL=1
    RUN_REPLACED="moved the previous config to $REPLACED_PATH and kept it there (it holds the previous credential; not printed)"
}

# The permission bits, as chmod takes them; empty when stat cannot say.
file_mode_of() { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1" 2>/dev/null || true; }

# Put the moved-aside config back where it was, replacing whatever this run
# put there (a new file, complete or partial). The content and owner are the
# moved file's own, since it is renamed back; the mode it had is re-applied.
undo_replacement() {
    [ "$REPLACE_PENDING" -eq 1 ] || return 0
    REPLACE_PENDING=0
    trap - INT TERM HUP
    if mv -f -- "$REPLACED_PATH" "$RCLONE_CONFIG_PATH" \
            && { [ -z "$REPLACED_MODE" ] || chmod "$REPLACED_MODE" "$RCLONE_CONFIG_PATH"; }; then
        echo "  --replace-credential: this run failed before recording the new"
        echo "    settings, so the previous config was put back at"
        echo "    $RCLONE_CONFIG_PATH as it was. No new credential is left there."
        RUN_REPLACED="put the previous config back at $RCLONE_CONFIG_PATH after the failure"
    else
        echo "✗ rclone: --replace-credential could not put the previous config"
        echo "  back. It is still at $REPLACED_PATH"
        echo "  and holds the previous credential. Put it back by hand:"
        echo "    sudo mv $REPLACED_PATH $RCLONE_CONFIG_PATH"
        RUN_REPLACED="could not put the previous config back; it is at $REPLACED_PATH"
    fi
}

# The new settings are recorded: from here the replacement stands, and the
# moved file is kept.
replacement_final() {
    [ "$REPLACE_FINAL" -eq 1 ] || return 0
    echo "  --replace-credential: the new settings are recorded. The previous"
    echo "    config is kept at $REPLACED_PATH"
    echo "    (it holds the previous credential, which is not printed). Remove it"
    echo "    once the new credential is known to work."
}

replace_interrupted() {
    trap - INT TERM HUP
    echo "✗ rclone: interrupted by a signal."
    if [ "$REPLACE_FINAL" -eq 1 ]; then
        echo "  The new settings were already recorded, so the new credential"
        echo "  stays; the previous config is kept at $REPLACED_PATH."
    fi
    undo_replacement
    exit 1
}

# Leave after a failure to provision. Every caller has already printed its own
# diagnosis; this decides only whether the surrounding script dies with us. In
# advisory mode it says plainly that it is not failing the caller, so a reader
# of an update log can tell "this was tolerated" from "nothing went wrong".
#
# It says nothing about the state of offsite backup, such as that backup
# "stays unprovisioned on this unit": that is a claim about the unit, and
# several of the paths that reach here have inspected no configuration at all
# (a lock that could not be taken, an architecture with no pinned build).
provision_failed() {
    undo_replacement
    note_options_not_recorded
    if [ "$ADVISORY" -eq 1 ]; then
        echo ""
        echo "  --advisory: not failing the caller. Everything above still"
        echo "  applies; only this script's exit status has been suppressed, so"
        echo "  the calling script carries on. The next run tries again."
        echo ""
        exit 0
    fi
    exit 1
}

# Record the run's settings. The config path is written only when this run
# established it (see write_offsite_env); otherwise the key is left out and
# whatever .env sets stays in force, which is said out loud because an
# operator reading offsite.env will notice the absence.
offsite_write_or_fail() {   # <remote-or-empty>
    local cfg=""
    if [ "$CONFIG_PATH_ESTABLISHED" -eq 1 ]; then
        cfg="$RCLONE_CONFIG_PATH"
    fi
    if ! write_offsite_env "$RCLONE_USE_BIN" "$cfg" "$1" \
            "$READ_REMOTE_FINAL" "$TENANT_FINAL" "$RECIPIENT_FINAL" \
            "$FISQUA_TOKEN_FINAL" "$FISQUA_ENV_FINAL"; then
        provision_failed
    fi
    SETTINGS_WRITTEN=1
    RUN_SETTINGS="$OFFSITE_ENV_PATH written (mode 0600, owner $CAPTUA_USER): CAPTUA_RCLONE_BIN=$RCLONE_USE_BIN"
    echo "  $OFFSITE_ENV_PATH written  ✓ (mode 0600, owner $CAPTUA_USER)"
    if [ -n "$1" ]; then
        RUN_SETTINGS="$RUN_SETTINGS, CAPTUA_OFFSITE_REMOTE=$1"
        echo "    CAPTUA_OFFSITE_REMOTE=$1"
    else
        RUN_SETTINGS="$RUN_SETTINGS, no CAPTUA_OFFSITE_REMOTE"
        echo "    no CAPTUA_OFFSITE_REMOTE: this run recorded no remote, and it has"
        echo "    not disabled one. An omitted key overrides nothing, so whatever"
        echo "    the project .env sets is still in force."
    fi
    if [ -n "$cfg" ]; then
        RUN_SETTINGS="$RUN_SETTINGS, CAPTUA_RCLONE_CONFIG=$cfg"
        echo "    CAPTUA_RCLONE_CONFIG=$cfg"
    else
        RUN_SETTINGS="$RUN_SETTINGS, CAPTUA_RCLONE_CONFIG left out"
        echo "    no CAPTUA_RCLONE_CONFIG: this run did not establish the config"
        echo "    path, so it does not override one. Whatever the project .env"
        echo "    sets stays in force. The config inspected here was"
        echo "    $RCLONE_CONFIG_PATH."
    fi
    # The 0.1.0 settings: each written, or left out, by the same rule.
    local key val
    for key in CAPTUA_OFFSITE_READ_REMOTE CAPTUA_OFFSITE_TENANT CAPTUA_OFFSITE_DUMP_RECIPIENT CAPTUA_FISQUA_ENV; do
        case "$key" in
            CAPTUA_OFFSITE_READ_REMOTE)    val="$READ_REMOTE_FINAL" ;;
            CAPTUA_OFFSITE_TENANT)         val="$TENANT_FINAL" ;;
            CAPTUA_OFFSITE_DUMP_RECIPIENT) val="$RECIPIENT_FINAL" ;;
            CAPTUA_FISQUA_ENV)             val="$FISQUA_ENV_FINAL" ;;
        esac
        if [ -n "$val" ]; then
            RUN_SETTINGS="$RUN_SETTINGS, $key=$val"
            echo "    $key=$val"
        else
            RUN_SETTINGS="$RUN_SETTINGS, no $key"
            echo "    no $key: not given to this run and not recorded before it."
        fi
    done
    # The token: whether it was written, never what it is.
    if [ -n "$FISQUA_TOKEN_FINAL" ]; then
        RUN_SETTINGS="$RUN_SETTINGS, CAPTUA_FISQUA_TOKEN written (not printed)"
        echo "    CAPTUA_FISQUA_TOKEN written (not printed)"
    else
        RUN_SETTINGS="$RUN_SETTINGS, no CAPTUA_FISQUA_TOKEN"
        echo "    no CAPTUA_FISQUA_TOKEN: not given to this run and not recorded before it."
    fi
}

# What the inspected config file is, in the same words everywhere: one
# description shared by every branch, so that separate copies cannot disagree
# with each other or with the state they describe. Sets RUN_CRED to match.
# `undetermined` is not here: it never reaches a branch that prints a
# diagnosis.
describe_config_state() {   # describe_config_state <indent>
    local i="$1"
    case "$CONFIG_STATE" in
        missing)
            echo "$i$RCLONE_CONFIG_PATH does not exist."
            RUN_CRED="none: $RCLONE_CONFIG_PATH does not exist"
            ;;
        complete)
            echo "$i$RCLONE_CONFIG_PATH holds a complete [$CHECK_NAME] remote:"
            echo "$i  rclone reads its type, account and key as non-empty."
            RUN_CRED="left the complete [$CHECK_NAME] section in $RCLONE_CONFIG_PATH untouched"
            ;;
        incomplete)
            echo "$i$RCLONE_CONFIG_PATH has a [$CHECK_NAME] remote that rclone"
            echo "$i  reads as unusable: type, account and key must all have"
            echo "$i  non-empty values, and at least one does not. A later"
            echo "$i  assignment overrides an earlier one, so a trailing"
            echo "$i  'key =' empties a key set above it."
            RUN_CRED="left the unusable [$CHECK_NAME] section in $RCLONE_CONFIG_PATH untouched"
            ;;
        foreign)
            echo "$i$RCLONE_CONFIG_PATH exists, and rclone finds no [$CHECK_NAME]"
            echo "$i  remote in it."
            RUN_CRED="left $RCLONE_CONFIG_PATH untouched; rclone finds no [$CHECK_NAME] remote in it"
            ;;
        unreadable)
            echo "$i$RCLONE_CONFIG_PATH exists; rclone was asked to dump its"
            echo "$i  config and exited 1 refusing the file, so no claim is"
            echo "$i  made about what it holds. One unparseable line does"
            echo "$i  that, and so does a config encrypted with a password —"
            echo "$i  this script supplies none. Ask it the same question:"
            echo "$i    sudo -u $CAPTUA_USER $RCLONE_USE_BIN --config \\"
            echo "$i        $RCLONE_CONFIG_PATH config dump"
            RUN_CRED="left $RCLONE_CONFIG_PATH untouched; rclone refused it when asked to dump its config"
            ;;
    esac
}

# Everything that is NOT one of the failures below — an unzip that returns 50,
# an install that cannot write, a chown that fails — lands here, so --advisory
# means what it says for every failure rather than for the enumerated ones.
# `set -E` carries the trap into functions.
#
# It reports the failing command rather than $LINENO: inside an ERR trap
# $LINENO gives the line of the enclosing compound statement, not of the
# command that failed, so it would point at the `fi` of the install block for
# a failure in the middle of it. $BASH_COMMAND is the command text,
# pre-expansion, and no command in this script carries the application key:
# the key only ever reaches a heredoc and a variable, never an argument list.
# Keep it that way if you add one.
on_unexpected_error() {
    local rc="$1" cmd="$2"
    # Inside a subshell — a command substitution, a pipeline element, a
    # process substitution — --advisory must NOT convert this to success, and
    # this handler must print nothing.
    #
    # `set -E` carries this trap into command substitutions, and a subshell's
    # exit status becomes the substitution's status while its STDOUT becomes
    # the substitution's VALUE. So an advisory `exit 0` here would make the
    # subshell succeed and hand the caller this diagnostic text as data: if the
    # handler fired inside $(mktemp -d), TMPDIR_RCLONE would be assigned an
    # error message and the script would carry on with that string as a
    # directory path.
    # A failure that becomes a value is worse than one that stops the run,
    # because everything after it is reasoning about an error message.
    #
    # Preserving the status is enough: the failing assignment then fails in
    # the parent, where this trap fires again with BASH_SUBSHELL at 0 and
    # converts to success there if --advisory was given.
    if [ "${BASH_SUBSHELL:-0}" -gt 0 ]; then
        if [ "$rc" -eq 0 ]; then rc=1; fi
        exit "$rc"
    fi
    echo "✗ rclone: provisioning stopped — this command failed with status $rc:"
    echo "    $cmd"
    echo "  That is a failure this script does not diagnose specifically. The"
    echo "  messages above show how far it got; nothing after it ran."
    provision_failed
}

# Whether fd 9 is the regular file at LOCK_PATH itself, with one link: what a
# root run checks before it changes that file's owner. python3 is needed for
# the config classification below anyway.
lock_fd_is_lock_path() {
    [ "$(python3 -I -c '
import os, stat, sys
a = os.fstat(9)
b = os.lstat(sys.argv[1])
print("same" if stat.S_ISREG(b.st_mode) and b.st_nlink == 1
      and (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) else "differ")
' "$LOCK_PATH" 2>/dev/null || true)" = "same" ]
}

hand_lock_to_captua_user() {
    if ! lock_fd_is_lock_path; then
        echo "  ⚠ the run lock $LOCK_PATH was not handed to $CAPTUA_USER: the file"
        echo "    open as the lock could not be confirmed to be the single regular"
        echo "    file at that path. A run as $CAPTUA_USER may be unable to open it."
        return 0
    fi
    if ! chown "$CAPTUA_USER:$CAPTUA_USER" /dev/fd/9 || ! chmod 0600 /dev/fd/9; then
        echo "  ⚠ the run lock $LOCK_PATH could not be handed to $CAPTUA_USER"
        echo "    (owner $CAPTUA_USER, mode 0600). A run as $CAPTUA_USER may be unable"
        echo "    to open it."
    fi
}

print_key_instructions() {
    echo "  To enable it, an operator needs three values issued for THIS unit:"
    echo "    KEY_ID    the scoped B2 application key id"
    echo "    APP_KEY   its application key"
    echo "    BUCKET    the unit's bucket, one per institution"
    echo ""
    echo "  The key must be scoped to that one bucket with writeFiles and"
    echo "  listFiles ONLY — no readFiles, no deleteFiles — so that a stolen"
    echo "  appliance can neither erase nor download the archive."
    echo ""
    echo "  Restoring freed files needs a SECOND key, optional at provisioning:"
    echo "    READ_KEY_ID   a B2 application key id scoped to the same bucket"
    echo "                  and to this unit's tenant prefix, with listFiles"
    echo "                  and readFiles ONLY"
    echo "    READ_APP_KEY  its application key"
    echo "  It is written as the [$RCLONE_READ_REMOTE_NAME] remote beside [$RCLONE_REMOTE_NAME],"
    echo "  and must be a different key from the upload key. It is read from"
    echo "  the key file only, never from the environment."
    echo ""
    echo "  Sending capture manifests to Fisqua needs this unit's Fisqua token,"
    echo "  also optional:"
    echo "    FISQUA_TOKEN  the token Fisqua issued for this unit: exactly 64"
    echo "                  lowercase hexadecimal characters"
    echo "  It is written to offsite.env as CAPTUA_FISQUA_TOKEN and is read from"
    echo "  the key file only. It needs a tenant and a Fisqua environment:"
    echo "  --fisqua-env production calls https://<tenant>.fisqua.org, and"
    echo "  --fisqua-env staging calls https://<tenant>.staging.fisqua.org."
    echo ""
    echo "  Put them in a file only root can read, and point this script at it:"
    echo "    sudo install -m 0600 /dev/null /root/captua-offsite-key"
    echo "    sudo sh -c 'cat > /root/captua-offsite-key' <<'END'"
    echo "    KEY_ID=..."
    echo "    APP_KEY=..."
    echo "    BUCKET=..."
    echo "    READ_KEY_ID=..."
    echo "    READ_APP_KEY=..."
    echo "    FISQUA_TOKEN=..."
    echo "    END"
    echo "    sudo CAPTUA_OFFSITE_KEY_FILE=/root/captua-offsite-key \\"
    echo "        $SCRIPT_DIR/provision-rclone.sh \\"
    echo "        --tenant <prefix> --dump-recipient age1... \\"
    echo "        --fisqua-env production"
    echo ""
    echo "  --tenant is the prefix this unit's objects are keyed under, and"
    echo "  --dump-recipient the age PUBLIC key its catalogue dumps are"
    echo "  encrypted to. Neither is a secret; the private age key stays off"
    echo "  the unit. Both are kept on later runs that do not give them, and"
    echo "  so are --fisqua-env and the Fisqua token."
    echo ""
    echo "  Do NOT pass the key as 'sudo CAPTUA_B2_APP_KEY=... ./provision-rclone.sh'."
    echo "  An assignment written in front of sudo is part of SUDO's argv, not"
    echo "  the shell's environment, and any local user can read it out of"
    echo "  /proc/<pid>/cmdline for as long as the command runs. Only the path"
    echo "  above goes on the command line; the key itself never does."
}

# The read key, when supplied, on a path that records no upload remote. A read
# remote is only ever recorded beside the upload remote whose objects it reads.
read_key_unused() {   # read_key_unused <why>
    [ "$HAVE_READ_KEY" -eq 1 ] || return 0
    echo "  ⚠ The read key supplied was NOT used: $1."
    echo "    A read remote is written only beside an upload remote this run"
    echo "    records, since it reads the objects that remote uploaded."
    RUN_READ_CRED="not written: $1"
}
