# shellcheck shell=bash
# Part of scripts/rollback-update.sh: step 1, the dump to restore, and step
# 1b, what the code's move depends on, the kept copy of this script among
# it.
# rollback-update.sh loads it with `.` from beside itself (the checkout's
# scripts/, or the state directory for the kept copy), where these lines
# stand in the run, before anything is stopped or moved. Not run on its
# own.
#
# Version: 0.5.0

# ---------------------------------------------------------------------------
# 1. Work out which dump to restore.
#
#    update.sh names each dump it publishes after the commit it is bound to,
#    the version whose database it holds:
#      pre-update-<YYYYmmdd-HHMMSS>[-stopped].for-<commit>.sql.gz
#    (<commit> is a commit, or crossed-merge). With no dump named, the one
#    restored is the newest of the dumps bound to the commit pre-update-SHA
#    names and the dumps whose names carry no binding (from before that
#    naming, selected as they always were). A dump bound to another commit,
#    or with a malformed binding, is never taken by default, and with no
#    pre-update-SHA no bound dump is.
# ---------------------------------------------------------------------------
# dump_binding <path>: the commit <path>'s name binds it to; "none" for a
# name with no binding, "malformed" for a binding that is not a commit.
dump_binding() {
    local n b
    n="$(basename "$1")"
    case "$n" in
        *.for-*.sql.gz)
            b="${n##*.for-}"; b="${b%.sql.gz}"
            if printf '%s\n' "$b" | grep -Eqx '[0-9a-f]{40,64}|crossed-merge'; then
                printf '%s' "$b"
            else
                printf malformed
            fi ;;
        *) printf none ;;
    esac
}
# BIND_WANT: the commit pre-update-SHA names, resolved to its full id in
# this checkout (git rev-parse --verify <sha>^{commit}), since bindings name
# full ids and the record may hold an abbreviated one; crossed-merge as it
# is. Empty when there is no pre-update-SHA or it cannot be resolved, and
# then no bound dump is selected by default (BIND_WHY says why).
BIND_RAW="$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null || true)"
BIND_WANT=""
BIND_WHY=""
if [ "$BIND_RAW" = crossed-merge ]; then
    BIND_WANT=crossed-merge
elif [ -n "$BIND_RAW" ]; then
    BIND_WANT="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse --verify --quiet "$BIND_RAW^{commit}" 2>/dev/null || true)"
    if [ -z "$BIND_WANT" ]; then
        BIND_WHY="pre-update-SHA ($BIND_RAW) could not be resolved to a commit in $PROJECT_ROOT, so no backup bound to a commit is selected by default"
    fi
fi
# default_dump: the dump selected when none is named (above).
default_dump() {
    local want="$BIND_WANT" f b
    # Filenames are our own fixed timestamped pattern; ls -t sorting is safe.
    # shellcheck disable=SC2012
    ls -1t "$BACKUP_DIR"/pre-update-*.sql.gz 2>/dev/null | while IFS= read -r f; do
        b="$(dump_binding "$f")"
        if [ "$b" = none ] || { [ -n "$want" ] && [ "$b" = "$want" ]; }; then
            printf '%s\n' "$f"
            break
        fi
    done
}
if [ -n "$DUMP_ARG" ]; then
    if [ -f "$DUMP_ARG" ]; then
        DUMP_FILE="$DUMP_ARG"
    elif [ -f "$BACKUP_DIR/$DUMP_ARG" ]; then
        DUMP_FILE="$BACKUP_DIR/$DUMP_ARG"
    else
        echo "✗ Named backup not found: $DUMP_ARG"
        echo "  Available backups in $BACKUP_DIR:"
        ls -1t "$BACKUP_DIR"/pre-update-*.sql.gz 2>/dev/null || echo "    (none)"
        exit 1
    fi
else
    DUMP_FILE="$(default_dump)"
    if [ -n "$BIND_WHY" ]; then
        echo "⚠ $BIND_WHY."
    fi
    if [ -z "$DUMP_FILE" ]; then
        echo "✗ No backups found in $BACKUP_DIR that belong to the recorded commit"
        echo "  ($(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null | grep . || echo "no pre-update-SHA")) or predate the binding of backups to commits."
        echo "  Nothing to roll back to. Aborting (nothing changed)."
        exit 1
    fi
fi

case "$DUMP_FILE" in
    *.partial)
        echo "✗ $DUMP_FILE is a partial backup and is never restored. Nothing has"
        echo "  been changed."
        exit 1 ;;
esac
# Sanity: the dump must be non-trivial (an empty pg_dump gzips to ~20 bytes).
DUMP_BYTES="$(wc -c < "$DUMP_FILE" | tr -d ' ')"
if [ "${DUMP_BYTES:-0}" -lt 100 ]; then
    echo "✗ Backup looks empty (${DUMP_BYTES} bytes): $DUMP_FILE"
    echo "  Refusing to restore from a broken backup. Aborting (nothing changed)."
    exit 1
fi

# The command a second run is told to use. This form is right when the
# checkout has not been replaced (no commit recorded, so no code move); 1b
# replaces it with the kept copy once there is one.
RESUME_CMD="$(printf '%q' "$PROJECT_ROOT/scripts/rollback-update.sh")"
if [ "$ASSUME_YES" -eq 1 ]; then
    RESUME_CMD="$RESUME_CMD --yes"
fi
RESUME_CMD="$RESUME_CMD $(printf '%q' "$DUMP_FILE")"

# The recorded commit has four states, not two. An absent record is a
# legitimate older backup: the code rollback is skipped and the operator is told
# so before she confirms. A record that is present but unreadable, or present
# and empty, is a BROKEN record, and reading it as absent would let the
# database be replaced with no code rollback attempted at all -- the old
# database under newer code that this script exists to undo. update.sh
# classifies its own records the same four ways (NEH-218).
#
# Whitespace is stripped rather than trusted: a stray newline or space in the
# record makes every git lookup below fail on a sha that looks correct in the
# message.
TARGET_SHA=""
if [ ! -e "$SHA_FILE" ]; then
    TARGET_RECORD_STATE=absent
elif ! TARGET_SHA="$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null)"; then
    TARGET_RECORD_STATE=unreadable
elif [ -z "$TARGET_SHA" ]; then
    TARGET_RECORD_STATE=empty
else
    TARGET_RECORD_STATE=present
fi

# The recorded code-rollback commit is written by the MOST RECENT update,
# next to the newest dump. Selecting an older retained dump breaks that
# correspondence — say so before the operator confirms.
NEWEST_DUMP="$(default_dump)"
if [ -n "$TARGET_SHA" ] && [ -n "$DUMP_ARG" ] && [ "$DUMP_FILE" != "$NEWEST_DUMP" ]; then
    echo "⚠  The recorded code-rollback commit ($TARGET_SHA) was written by the"
    echo "   most recent update, but you selected an OLDER dump. The restored"
    echo "   database may not correspond to that code version."
    echo ""
fi
DUMP_ARG_BINDING="$(dump_binding "$DUMP_FILE")"
if [ -n "$DUMP_ARG" ] && [ "$DUMP_ARG_BINDING" != none ] && [ "$DUMP_ARG_BINDING" != "$BIND_WANT" ]; then
    echo "⚠  The dump you named was taken for $DUMP_ARG_BINDING (its name says so), and"
    echo "   the code will be returned to ${TARGET_SHA:-nothing (no commit is recorded)}."
    echo "   The restored database may not correspond to that code version."
    echo ""
fi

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
# ---------------------------------------------------------------------------
# 1b. What the code rollback depends on that can be answered without doing
#     anything: who git runs as, whether git can read the checkout as that
#     user, whether the recorded commit is present, whether the checkout is in
#     a state the move can start from, and what the target's own update.sh
#     does.
#
#     None of these predicts whether the checkout will succeed. A prediction
#     (a read-tree dry run, an enumeration of the target's pins, a ref
#     pinning the target) can diverge from the act. Moving the code first and
#     undoing the move on failure restores less than the snapshot it works
#     from: no index, no working files, no off-pin submodule heads, no
#     guarantee the objects it needs are still reachable offline.
#
#     What is asked instead is the one thing the repository can answer now and
#     that makes both problems go away: is the tree clean and on its pins? From
#     that state the move is a checkout and a submodule sync that either
#     complete, or stop with the target still local, the dump still on disk and
#     a copy of this script outside the tree to finish with. Nothing is put
#     back, because backward was never the direction the operator asked for.
# ---------------------------------------------------------------------------
TARGET_UPDATE_PULLS=unknown
case "$TARGET_RECORD_STATE" in
    unreadable)
        echo "✗ $SHA_FILE exists but could not be read."
        echo "  It names the commit the code would be returned to. Restoring the"
        echo "  database without it would leave the old data under the newer code."
        echo "  Check its permissions, or name a dump whose record is readable."
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1 ;;
    empty)
        echo "✗ $SHA_FILE exists but is empty."
        echo "  The last update did not finish writing it, so there is no commit to"
        echo "  return the code to, and restoring the database alone would leave"
        echo "  the old data under the newer code."
        echo "  The commit you want is probably in: sudo -u $CAPTUA_USER git -C $PROJECT_ROOT reflog"
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1 ;;
esac
if [ -n "$TARGET_SHA" ]; then
    # Who git runs as. An identity sudo will not accept fails every git call
    # in step 3 the same way, so it is named here instead of surfacing later
    # as a commit that appears to be missing.
    if ! sudo -u "$CAPTUA_USER" true 2>/dev/null; then
        echo "✗ Cannot run commands as '$CAPTUA_USER', the owner of $PROJECT_ROOT."
        echo "  Every git step of the rollback runs as that user, so the code"
        echo "  cannot be returned to $TARGET_SHA."
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1
    fi

    # Whether the checkout is readable AS that user, asked separately from the
    # commit lookup because the two have different remedies: git declines a
    # repository it considers dubiously owned with an error, not with a
    # missing object.
    if ! sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" \
            git -C "$PROJECT_ROOT" rev-parse --git-dir >/dev/null 2>&1; then
        echo "✗ git cannot read the checkout at $PROJECT_ROOT as '$CAPTUA_USER'."
        echo "  This says why:"
        echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT status"
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1
    fi

    # Whether the recorded commit is here to be checked out. On a unit that
    # never fetched it -- an SD card written from an image, a checkout replaced
    # by hand -- there is nothing to return the code to, and restoring the dump
    # would leave the database older than the code running over it.
    # Resolved to the full id, not only checked for presence: update.sh writes
    # the full `rev-parse HEAD`, but a record edited by hand may hold an
    # abbreviation, and the post-move check compares HEAD against this value
    # byte for byte -- an abbreviation would pass here and then fail that
    # check on every run, including every resume.
    if ! TARGET_FULL="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" \
            git -C "$PROJECT_ROOT" rev-parse --verify --quiet "$TARGET_SHA^{commit}" 2>/dev/null)" \
            || [ -z "$TARGET_FULL" ]; then
        echo "✗ Recorded commit $TARGET_SHA is not present in $PROJECT_ROOT."
        echo "  The backup was taken at that commit, so restoring it under the"
        echo "  code now checked out would leave the two disagreeing and the"
        echo "  backend refusing to start."
        echo "  Fetch it and run this script again:"
        echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT fetch --all"
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1
    fi
    TARGET_SHA="$TARGET_FULL"

    # Both paths this script writes under $STATE_DIR have to be files or
    # absent. A directory at either would make the copy below land inside it
    # with a clean exit, and the marker read below return nothing.
    for path in "$ROLLBACK_SCRIPT_COPY" "$ROLLBACK_MARKER"; do
        if [ -d "$path" ] || [ -d "$path.tmp" ]; then
            echo "✗ A directory is in the way at $path (or its .tmp)."
            echo "  This script needs that path for a file. Move the directory aside and"
            echo "  run this again."
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
    done

    # A copy of this script outside the checkout. Step 3 replaces scripts/
    # with the target's, and a target can predate this script altogether
    # (f50aa4f has no scripts/rollback-update.sh) or carry an older one that
    # would be the thing "run this again" ran. Not re-copied when this IS the
    # copy -- and only when the copy is a regular file: a symlink at that
    # path pointing into the checkout would satisfy -ef and then vanish with
    # the checkout, so it is replaced like anything else. Written to a
    # temporary name and renamed, which replaces a symlink rather than
    # writing through it. A failed copy is a refusal, with the appliance
    # still running: without it, every "run this again" below would name a
    # file the checkout may have removed.
    if [ "$THIS_SCRIPT" -ef "$ROLLBACK_SCRIPT_COPY" ] && [ -f "$ROLLBACK_SCRIPT_COPY" ] && [ ! -L "$ROLLBACK_SCRIPT_COPY" ]; then
        :
    elif kept_copy_write "$THIS_SCRIPT"; then
        :
    else
        echo "✗ Could not copy this script to $ROLLBACK_SCRIPT_COPY."
        echo "  The rollback replaces scripts/ along with the rest of the checkout, so"
        echo "  a copy outside it is the only thing a second run can be sure to find."
        echo "  Check that $STATE_DIR is writable, then run this again."
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1
    fi
    # Quoted word by word, so a dump path with a space survives being pasted.
    RESUME_CMD="$(printf '%q' "$ROLLBACK_SCRIPT_COPY") --project-root=$(printf '%q' "$PROJECT_ROOT")"
    if [ "$ASSUME_YES" -eq 1 ]; then
        RESUME_CMD="$RESUME_CMD --yes"
    fi
    RESUME_CMD="$RESUME_CMD $(printf '%q' "$DUMP_FILE")"

    # Whether a previous run was interrupted part-way through moving the code
    # to this same commit. If so, a tree between the two versions is what an
    # interrupted checkout leaves -- git writes the index and the working tree
    # before it updates the branch, so a stale lock on the branch fails the
    # checkout with the files already moved (verified) -- and the state check
    # below would refuse exactly the state this run exists to finish. A marker
    # naming a DIFFERENT commit is a different situation, and not one this
    # script resolves on its own.
    RESUMING=0
    if [ -e "$ROLLBACK_MARKER" ]; then
        MARKER_TARGET="$(sed -n 's/^target: //p' "$ROLLBACK_MARKER" 2>/dev/null | head -n 1)"
        if [ -n "$MARKER_TARGET" ] && [ "$MARKER_TARGET" = "$TARGET_SHA" ]; then
            RESUMING=1
            echo "⚠  A previous rollback to $TARGET_SHA was interrupted while moving the"
            echo "   code. This run finishes that move; the checkout is expected to be"
            echo "   part-way there."
            echo ""
        else
            echo "✗ $ROLLBACK_MARKER records an interrupted rollback to"
            echo "  '${MARKER_TARGET:-an unreadable commit}', but this run would move the code"
            echo "  to $TARGET_SHA. Finish that one first, with the dump it was restoring;"
            echo "  or, once the checkout is clean, remove the marker:"
            echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT status"
            echo "      sudo rm $ROLLBACK_MARKER"
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
    fi

    # Whether the tree is in a state the move can start from: no tracked file
    # modified in the superproject or in a submodule, nothing staged, every
    # submodule initialised and at the commit the index pins. Refused rather
    # than preserved or worked around, because the only things this script
    # does to the checkout are `checkout` and `submodule update`, and what
    # those do to local state depends on what the state is. On its pull path
    # update.sh copies modified files aside under
    # $STATE_DIR/local-mods-<timestamp>/ and resets, so a unit arriving from
    # an update usually passes; one updated with --no-pull, or carrying a
    # staged edit whose file matches HEAD (which that inventory does not see),
    # may not, and is told what to clear.
    #
    # Three outcomes from tree_clean, not two: 0 is clean, 1 is dirty and
    # anything else is a read that failed, which is a refusal and not a pass.
    if [ "$RESUMING" -ne 1 ]; then
        TREE_STATUS=0
        tree_clean || TREE_STATUS=$?
        case "$TREE_STATUS" in
            0) ;;
            1)
                echo "✗ The checkout at $PROJECT_ROOT has local changes, and moving the code"
                echo "  would mean deciding what happens to them, which this script does not"
                echo "  do. To see them:"
                echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT status"
                echo "  Commit them, or copy them aside and discard them, then run this again."
                if sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" submodule status --recursive 2>/dev/null | grep -q '^+'; then
                    echo "  A submodule is not on the commit the superproject pins, which is what"
                    echo "  an update whose code restore stopped part-way leaves. That is not"
                    echo "  someone's work: put the submodules on their pins and run this again:"
                    echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT submodule update --init --recursive"
                fi
                echo "  (An update that pulled will have saved its own under"
                echo "   $STATE_DIR/local-mods-<timestamp>/ before resetting; check there"
                echo "   before discarding anything.)"
                echo "  Aborting with nothing changed — the database is untouched."
                exit 1 ;;
            *)
                echo "✗ Could not read the state of the checkout at $PROJECT_ROOT (git diff"
                echo "  exited $TREE_STATUS). This says why:"
                echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT status"
                echo "  Aborting with nothing changed — the database is untouched."
                exit 1 ;;
        esac
        # An entry marked assume-unchanged or skip-worktree is invisible to
        # both diffs by design, and a checkout keeps such an entry when the
        # two commits agree on that path -- so a file modified under either
        # bit would survive the move with the restore run over it. Refused,
        # in the superproject and in every submodule; the bits are set only
        # by hand, and clearing them is one command.
        # Two reads, each with its own exit status, and no pipe inside the
        # foreach: a `| sed` there would have reported sed's status and turned
        # a failed listing into an empty one. `submodule foreach` stops on the
        # first non-zero command and exits non-zero itself. The tag is any
        # lowercase letter (assume-unchanged, whatever the base tag) or S.
        if ! FLAGGED_SUPER="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" ls-files -v 2>/dev/null)"; then
            echo "✗ Could not list the index at $PROJECT_ROOT."
            echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT ls-files -v"
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
        if ! FLAGGED_SUBS="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" submodule foreach --quiet --recursive 'git ls-files -v' 2>/dev/null)"; then
            echo "✗ Could not list the index of every submodule under $PROJECT_ROOT."
            echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT submodule foreach git ls-files -v"
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
        FLAGGED="$(printf '%s\n%s\n' "$FLAGGED_SUPER" "$FLAGGED_SUBS")"
        FLAG_STATUS=0
        printf '%s\n' "$FLAGGED" | grep -q '^[a-zS] ' || FLAG_STATUS=$?
        case "$FLAG_STATUS" in
            0)
                echo "✗ These index entries are marked assume-unchanged (lowercase tag) or"
                echo "  skip-worktree (S), so git does not report changes to them and the move"
                echo "  could carry a modified file across unseen:"
                printf '%s\n' "$FLAGGED" | grep '^[a-zS] ' | sed 's/^/      /'
                echo "  A path with no directory prefix belongs to the superproject; a path"
                echo "  from a submodule is relative to that submodule. Clear the bit in the"
                echo "  repository that owns the file, then run this again:"
                echo "      sudo -u $CAPTUA_USER git -C <that repository> update-index --no-assume-unchanged --no-skip-worktree <file>"
                echo "  Aborting with nothing changed — the database is untouched."
                exit 1 ;;
            1) ;;
            *)
                echo "✗ Could not check the index entries at $PROJECT_ROOT (grep exited $FLAG_STATUS)."
                echo "  Aborting with nothing changed — the database is untouched."
                exit 1 ;;
        esac
        # An uninitialised submodule is not something diff reports -- there is
        # no checkout to compare -- and `submodule update` can be configured
        # to skip one, after which the post-move check in step 3 would find it
        # still uninitialised and stop with the appliance down. Asked here, with
        # the appliance up. The read is kept apart from the grep so a failed
        # read is a refusal and not an empty list.
        if ! SUB_STATUS="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" submodule status --recursive 2>/dev/null)"; then
            echo "✗ Could not read the submodule state of $PROJECT_ROOT. This says why:"
            echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT submodule status --recursive"
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
        UNINIT_STATUS=1
        if [ -n "$SUB_STATUS" ]; then
            UNINIT_STATUS=0
            printf '%s\n' "$SUB_STATUS" | grep -q '^-' || UNINIT_STATUS=$?
        fi
        if [ "$UNINIT_STATUS" -ne 0 ] && [ "$UNINIT_STATUS" -ne 1 ]; then
            echo "✗ Could not check the submodule state (grep exited $UNINIT_STATUS)."
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
        if [ "$UNINIT_STATUS" -eq 0 ]; then
            echo "✗ A submodule is not initialised:"
            printf '%s\n' "$SUB_STATUS" | grep '^-' | sed 's/^/      /'
            echo "  The move would leave it that way and then stop, with the appliance"
            echo "  down, because it is not at the commit the target pins. Initialise it:"
            echo "      sudo -u $CAPTUA_USER git -C $PROJECT_ROOT submodule update --init --recursive"
            echo "  Aborting with nothing changed — the database is untouched."
            exit 1
        fi
    fi

    # scripts/ lives in this repository, so a rollback replaces this script
    # and update.sh along with the application code. The copy on disk
    # afterwards is the target's own, and if the target predates the
    # self-pulling step (NEH-270) that copy does not fetch: it redeploys the
    # commit already checked out and prints "Update complete". An operator
    # reads that as an update. This script is the newer one at the moment it
    # runs, so it is the only thing in a position to say otherwise.
    #
    # Classified structurally rather than by text. The marker is the
    # target's own argument handling -- a `--no-pull)` case arm or a
    # DO_PULL assignment -- which exists only in an implementation that
    # pulls. Searching for "git pull" would match the operator instructions
    # in the header comment of versions that never pull at all.
    #
    # Every step is guarded. The answer is wanted under `set -e`, and failing
    # to reach it is not a reason to refuse the rollback. `git show` exits 128
    # when scripts/update.sh does not exist at that commit, which is a real
    # input on this repository, and a lookup that cannot answer falls through
    # to `unknown`, which prints the conservative recovery in step 3.
    # Three outcomes, not two. A grep that cannot run exits 2, and folding
    # that into "no" would state as a fact that the target does not fetch
    # on the strength of a failed test. 0 is yes, 1 is no, anything else is
    # unknown -- and unknown prints the same recovery as no, so the only
    # thing the distinction costs is a false claim.
    #
    # The markers allow for `export DO_PULL=1` and for a case arm with
    # alternatives (`--offline|--no-pull)`), both of which a line-anchored
    # pattern would miss. They are still spelling rather than structure: a
    # `DO_PULL=1` inside a heredoc comment would read as pulling. That is
    # the direction to be wrong in, so the `yes` branch in step 3 carries
    # the recovery too.
    if TARGET_UPDATE_SH="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" show "$TARGET_SHA:scripts/update.sh" 2>/dev/null)"; then
        TARGET_GREP_STATUS=0
        printf '%s\n' "$TARGET_UPDATE_SH" \
            | grep -qE '(^|[[:space:];&|(])DO_PULL=|--no-pull[^)]*\)' \
            || TARGET_GREP_STATUS=$?
        case "$TARGET_GREP_STATUS" in
            0) TARGET_UPDATE_PULLS=yes ;;
            1) TARGET_UPDATE_PULLS=no ;;
            *) TARGET_UPDATE_PULLS=unknown ;;
        esac
    fi
fi

# A record of an unresolved deployment is resolved only by restoring the code
# to the commit it names as the target and the database from the dump it
# names. Anything else would leave it standing over a unit that then runs,
# so it is refused here, with nothing changed.
if [ -e "$UNRESOLVED_FILE" ]; then
    REC_KIND="$(sed -n 's/^kind: //p' "$UNRESOLVED_FILE" 2>/dev/null | head -n 1)"
    if [ "$REC_KIND" = restore-failed ] || [ "$REC_KIND" = restore-refused ]; then
        REC_TARGET="$(sed -n 's/^code-commit: //p' "$UNRESOLVED_FILE" 2>/dev/null | head -n 1)"
        REC_DUMP="$(sed -n 's/^dump-to-restore: //p' "$UNRESOLVED_FILE" 2>/dev/null | head -n 1)"
    else
        REC_TARGET="$(sed -n 's/^restore-target: //p' "$UNRESOLVED_FILE" 2>/dev/null | head -n 1)"
        REC_DUMP="$(sed -n 's/^dump: //p' "$UNRESOLVED_FILE" 2>/dev/null | head -n 1)"
    fi
    REC_TARGET_FULL="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse --verify --quiet "${REC_TARGET:-none}^{commit}" 2>/dev/null || true)"
    REC_HEAD_NOW="$(sudo -u "$CAPTUA_USER" env HOME="$CAPTUA_USER_HOME" git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || true)"
    # With no commit to move to, the code must already be where the record
    # says: a database-only rollback cut off after its DROP resumes that way.
    if [ -z "$TARGET_SHA" ] && [ -n "$REC_TARGET_FULL" ] && [ "$REC_HEAD_NOW" = "$REC_TARGET_FULL" ]; then
        :
    elif [ -z "$TARGET_SHA" ] || [ -z "$REC_TARGET_FULL" ] || [ "$TARGET_SHA" != "$REC_TARGET_FULL" ]; then
        echo "✗ $UNRESOLVED_FILE records an unresolved update whose code has to"
        echo "  return to ${REC_TARGET:-(not recorded)}, but this rollback would return it to"
        echo "  ${TARGET_SHA:-nothing (no commit is recorded in $SHA_FILE)}."
        echo "  Restoring the database without the matching code would leave the two"
        echo "  disagreeing. Aborting with nothing changed — the database is untouched."
        exit 1
    fi
    if [ -z "$REC_DUMP" ] || ! [ "$DUMP_FILE" -ef "$REC_DUMP" ]; then
        echo "✗ $UNRESOLVED_FILE names the backup to restore:"
        echo "      ${REC_DUMP:-(not recorded)}"
        echo "  and this run would restore $DUMP_FILE. Run this again with that one."
        echo "  Aborting with nothing changed — the database is untouched."
        exit 1
    fi
fi

