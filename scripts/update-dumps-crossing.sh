# shellcheck shell=bash
# Part of scripts/update.sh: the dumps and their binding to a commit, the
# health checks, the install from a crossing, the settling of a finished
# rollback across the merge, and the checks that refuse a run before
# anything changes (the rename record, the crossing, the
# unresolved-deployment record).
# update.sh loads it with `.` from beside itself, where these lines stand in
# the run, before the pull and the rename phase move anything. Not run on
# its own.
#
# Version: 0.5.0

# The dumps, and their binding to a commit. A dump this script publishes is
# named
#   pre-update-<YYYYmmdd-HHMMSS>[-stopped].for-<commit>.sql.gz
# where <commit> is the restore commit: the deployed version whose database
# the dump holds (RESTORE_SHA), or the literal crossed-merge for a crossed
# install's dumps. The name is the binding, and it appears with the dump in
# one durable rename (take_dump), so no dump is selectable without it.
# rollback-update.sh selects a dump by default only when it is bound to the
# commit pre-update-SHA names, or when its name carries no binding at all
# (a dump from before this release, selected as before); a dump bound to
# another commit, or with a malformed binding, is not selected by default.
# dump_name <stamp> <commit>: the path of a dump taken at <stamp> for
# <commit>.
dump_name() {
    printf '%s' "$BACKUP_DIR/pre-update-$1.for-$2.sql.gz"
}

# take_dump <dump>: pg_dump into <dump>'s unselectable name, <dump>.partial
# (rollback-update.sh selects only backups/pre-update-*.sql.gz, as does the
# pruning here), verified (pg_dump's exit status through write_dump, then
# the size check: a failed pg_dump can still leave a valid gzip of ~20
# bytes), and only then published under <dump> by one durable rename. A dump
# that fails any check is removed. Sets DUMP_TAKEN_BYTES. Non-zero, with a
# message, on failure.
partial_name() { printf '%s' "$1.partial"; }
take_dump() {
    local dump="$1" partial
    partial="$(partial_name "$1")"
    DUMP_TAKEN_BYTES=0
    if ! write_dump "$partial" $COMPOSE exec -T db pg_dump -U "$DATABASE_USER" -d "$DATABASE_NAME"; then
        echo "✗ pg_dump failed; the partial backup is not kept."
        state_remove "$partial" 2>/dev/null || echo "  ⚠ Could not remove $partial; it is not a name a rollback selects."
        return 1
    fi
    DUMP_TAKEN_BYTES="$(wc -c < "$partial" | tr -d ' ')"
    if [ "${DUMP_TAKEN_BYTES:-0}" -lt 100 ]; then
        echo "✗ Backup looks empty (${DUMP_TAKEN_BYTES} bytes) — pg_dump likely failed."
        state_remove "$partial" 2>/dev/null || echo "  ⚠ Could not remove $partial; it is not a name a rollback selects."
        return 1
    fi
    if ! state_publish "$partial" "$dump"; then
        echo "✗ Could not publish the backup as $dump."
        state_remove "$partial" 2>/dev/null || true
        return 1
    fi
}

# prune_dumps: keep the newest $KEEP_DUMPS dumps, and, however many dumps
# there are and whatever their dates, the newest one bound to the commit
# pre-update-SHA names: the dump the default rollback takes.
prune_dumps() {
    local want="" keep="" old
    want="$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null || true)"
    if printf '%s\n' "$want" | grep -Eqx '[0-9a-f]{40,64}|crossed-merge'; then
        # shellcheck disable=SC2012
        keep="$(ls -1t "$BACKUP_DIR"/pre-update-*.for-"$want".sql.gz 2>/dev/null | head -n 1 || true)"
    fi
    # Filenames are our own fixed timestamped pattern; ls -t sorting is safe here.
    # shellcheck disable=SC2012
    ls -1t "$BACKUP_DIR"/pre-update-*.sql.gz 2>/dev/null | tail -n +$((KEEP_DUMPS + 1)) | while read -r old; do
        if [ "$old" = "$keep" ]; then
            echo "    keeping $old: the newest backup bound to $want, which pre-update-SHA names"
            continue
        fi
        echo "    removing $old"
        rm -f "$old"
    done
}

# A partial dump left by an earlier run (cut off mid-dump) is no backup:
# every backups/pre-update-*.sql.gz.partial is removed here, under the lock
# and before anything else. One that cannot be removed stops the run with
# nothing changed. A symlinked backups directory is left alone here;
# secure_backup_dir refuses it before any dump is taken.
prune_partial_dumps() {
    local f
    [ -d "$BACKUP_DIR" ] && [ ! -L "$BACKUP_DIR" ] || return 0
    for f in "$BACKUP_DIR"/pre-update-*.sql.gz.partial; do
        { [ -e "$f" ] || [ -L "$f" ]; } || continue
        if ! state_remove "$f" 2>/dev/null; then
            echo "✗ Could not remove the partial backup $f, left by an earlier"
            echo "  update that was cut off. Nothing has been changed. Move it aside"
            echo "  (it is not a usable backup), then run this again."
            return 1
        fi
        echo "  Removed a partial backup left by an earlier update: $f"
    done
}
# A handed-over run: the previous update.sh did this before the pull.
if [ "$HANDOVER_IN" -ne 1 ]; then
    prune_partial_dumps || exit 1
fi

cd "$PROJECT_ROOT"

# Is the unit serving? The service active AND the backend answering /health.
# is-active alone is not enough: a backend that refuses to start (a schema
# not at head, assert_schema_at_head in backend app/main.py) exits and is
# started again under Restart=on-failure, and the unit reads as active for
# part of every attempt. ExecStartPost (check-stack-health.sh) keeps the unit
# "activating" until the containers are up, so is-active covers the db and
# frontend; /health covers the backend, which answers only once its startup
# checks have passed.
backend_healthy() {
    systemctl is-active --quiet "$SERVING_UNIT" 2>/dev/null || return 1
    curl -fsS --max-time 5 http://127.0.0.1:8000/health 2>/dev/null | grep -q '"status": *"ok"'
}

# Immutable image id of the running frontend container; empty on any error.
frontend_image_id() {
    local cid
    cid="$($COMPOSE ps -q frontend 2>/dev/null | head -n 1)" || return 1
    [ -n "$cid" ] || return 1
    docker container inspect --format '{{.Image}}' "$cid" 2>/dev/null
}

# ---------------------------------------------------------------------------
# Installing from a crossing. The bridge release's update.sh crosses a unit
# from the layout in which frontend/ and backend/ were repositories of their
# own to this one, and stops there: the new checkout at the root with HEAD
# at the target, the old one at <root>.pre-merge, the unresolved-deployment
# flag set (captua does not start), the service stopped, and the record
# CROSS_RECORD at step `crossed`. The record's identities (filesystem
# UUID:inode:generation) and its header and lines are the bridge's, read
# here with the bridge's rules (the same owner, mode and no-symlink checks).
#
# The crossed install carries its own phase in the record's `step` line,
# written durably (state_write) before each phase begins, with every other
# line kept as the bridge wrote it and the header unchanged:
#   crossed       as the bridge leaves it; nothing installed yet.
#   installing    the dumps, the pixi environment, the frontend image.
#   migrating     written before the migration starts, with a `dump <path>`
#                 line naming the verified dump taken with the backend
#                 stopped; the record's `target` line is the commit.
#   starting      written before the flag is cleared and the service
#                 started.
#   checkpointed  written once last-deployed-SHA names the target, on disk.
# The bridge refuses a record at any of the new steps and changes nothing:
# its reader ends on "names a step this script does not know"
# (scripts/update.sh:1268-1271 at 0f4b969), and it reads a record only for
# its own root, which, run from <root>.pre-merge, it is not.
#
# The rule: the phase record, bound to the verified dump and the commit, is
# the authority for recovery. Every exit and resume decision reads the
# record's step and last-deployed-SHA from disk, the exit trap included.
#   • A failure or a signal before migrating: the flag stays set, the
#     service stopped, the record at crossed or installing. The next run
#     installs again from the start, with new dumps.
#   • At migrating or starting (a failed or partial migration, a failed
#     start or health check, a signal): no automatic restore. The service
#     is stopped if it was started, the flag set again if it can be (a
#     failure is reported, not retried), the record kept at its step. The
#     next run refuses, printing the step, the dump, the commit and the ways
#     out: restore that dump by hand, or the rollback across the merge to
#     <root>.pre-merge (scripts/rollback-across-merge.sh).
#   • From the flag's removal to the checkpoint, a reboot can start the new
#     version: the flag is gone, and `starting` is not a systemd condition.
#     This is an accepted limit; the next update run refuses on the record
#     at starting, as above.
#   • Past the checkpoint (the record at checkpointed AND last-deployed-SHA
#     naming the target, both on disk): the healthy version is never
#     stopped. The run writes last-deployed-frontend, then removes the
#     record. A run that ends before the removal is finished by the next run
#     when the record is at checkpointed, last-deployed-SHA is the target,
#     the flag is absent, pre-update-SHA is crossed-merge and the backend is
#     healthy; anything else at checkpointed is refused. A death between
#     the last-deployed-SHA write and the checkpointed write counts as
#     starting.
# The crossed install writes no unresolved-deployment record: the crossing
# record is the only one. Its first act, before installing, is the literal
# crossed-merge in pre-update-SHA, on which rollback-update.sh refuses: the
# commit before is in the old layout, and a rollback to it would cross the
# merge. <root>.pre-merge is kept: it is the way back across the merge.
#
# A record at a bridge step (building, copying, exchanging, renaming,
# discarding, discarded) is the bridge's to settle, from <root>.pre-merge.
# ---------------------------------------------------------------------------
# Before the rename phase, rename_preflight reads these records under their
# old names too (scripts/captua-names.sh), and refuses a crossing record, or
# a rollback-across-merge record not at done: such a unit takes 0.3.1 first.
CROSS_RECORD="$UNRESOLVED_FLAG_DIR/crossing"
CROSSED=0
CROSS_ROOT=""
CROSS_ROOT_ID=""
CROSS_NEW=""
CROSS_NEW_ID=""
CROSS_PRE_DIR=""
CROSS_OLD=""
CROSS_TARGET=""
CROSS_FLAG=""
CROSS_DUMP=""

# crossing_physical <dir>: <dir>'s path with every symlink resolved.
crossing_physical() {
    ( cd "$1" 2>/dev/null && pwd -P ) || true
}

# crossing_id <path>: "<filesystem UUID>:<st_ino>:<generation>" when <path>
# is a real directory (lstat: a symlink is not one) on a filesystem with a
# UUID; empty otherwise, with a non-zero status (and nothing printed) for one
# mounted on its own (findmnt's mount point is not its parent's), or one
# whose inode generation cannot be read. The generation (FS_IOC_GETVERSION,
# which ext4 keeps per inode and changes when an inode number is used again)
# tells a directory from another that was later given the same inode number.
# (Test only: CROSS_GEN_READER=fake, set by the suite, reads generations from
# FAKE_GENERATIONS, and fails for the path FAKE_GEN_FAIL names.) The same
# function as the bridge's update.sh, which wrote the identities.
CROSS_GEN_READER="ioctl"
crossing_id() {
    local ino uuid
    ino="$(CROSS_GEN_READER="$CROSS_GEN_READER" python3 -c 'import ctypes, fcntl, os, stat, struct, sys
path = sys.argv[1]
try:
    st = os.lstat(path)
except OSError:
    sys.exit(0)
if not stat.S_ISDIR(st.st_mode):
    sys.exit(0)
if os.environ.get("CROSS_GEN_READER") == "fake":
    # Test only: the suite gives generations by path.
    gen = 1
    if os.environ.get("FAKE_GEN_FAIL") and os.path.realpath(os.environ["FAKE_GEN_FAIL"]) == os.path.realpath(path):
        sys.exit(0)
    for pair in os.environ.get("FAKE_GENERATIONS", "").split(";"):
        p, _, g = pair.rpartition("=")
        if p and p == os.path.realpath(path):
            gen = int(g)
else:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError:
        sys.exit(0)
    try:
        size = ctypes.sizeof(ctypes.c_long)
        FS_IOC_GETVERSION = (2 << 30) | (size << 16) | (ord("v") << 8) | 1
        buf = fcntl.ioctl(fd, FS_IOC_GETVERSION, bytes(size))
        st2 = os.fstat(fd)
    except OSError:
        sys.exit(0)
    finally:
        os.close(fd)
    if st2.st_ino != st.st_ino:
        sys.exit(0)
    gen = struct.unpack("I", buf[:4])[0]
print("%d:%d" % (st.st_ino, gen))' "$1")"
    [ -n "$ino" ] || return 1
    uuid="$(findmnt -n -o UUID -T "$1" 2>/dev/null || true)"
    [ -n "$uuid" ] || return 1
    # And on the filesystem mounted where its parent is, now: a copy of the
    # filesystem (the same UUID and inodes) mounted at the path is not it.
    [ "$(findmnt -n -o TARGET -T "$1" 2>/dev/null)" = "$(findmnt -n -o TARGET -T "$(dirname "$1")" 2>/dev/null)" ] || return 1
    crossing_id_wellformed "$uuid:$ino" || return 1
    echo "$uuid:$ino"
}

# crossing_id_wellformed <id>: <id> has the three parts of an identity, a
# UUID, an inode number and a generation; empty is not one.
crossing_id_wellformed() {
    printf '%s\n' "$1" | grep -Eqx '[^:[:space:]]+:[0-9]+:[0-9]+'
}

# crossing_id_is <path> <id>: <path> has exactly identity <id>. Both sides
# must be read and well formed: an identity that cannot be read, or an empty
# recorded one, never matches, not even another empty one.
crossing_id_is() {
    local id
    crossing_id_wellformed "$2" || return 1
    id="$(crossing_id "$1")" || return 1
    [ "$id" = "$2" ]
}

# crossing_absent <path>: nothing at all is at <path>, not even a symlink.
crossing_absent() {
    [ ! -e "$1" ] && [ ! -L "$1" ]
}

# crossing_head <dir>: the HEAD of the repository whose .git is <dir>/.git
# (never one found further up); empty when there is none.
crossing_head() {
    [ -d "$1/.git" ] && [ ! -L "$1/.git" ] || return 0
    run_as_repo_owner git --git-dir="$1/.git" rev-parse --verify --quiet HEAD 2>/dev/null || true
}

# The record's directory and file, checked with lstat: a real directory
# owned by the user this script runs as, mode 0700; a regular file of that
# owner, mode 0600.
CROSS_PY_CHECK='
import os, stat, sys
def dir_ok(d, make):
    if make and not os.path.lexists(d):
        os.mkdir(d, 0o700)
        os.chmod(d, 0o700)
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700:
        sys.exit("%s must be a directory (not a symlink) owned by uid %d with mode 0700" % (d, os.geteuid()))
def file_ok(f):
    st = os.lstat(f)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o600:
        sys.exit("%s must be a regular file (not a symlink) owned by uid %d with mode 0600" % (f, os.geteuid()))
'
crossing_record_ok() {
    python3 -c "$CROSS_PY_CHECK"'
dir_ok(os.path.dirname(sys.argv[1]), False)
file_ok(sys.argv[1])' "$CROSS_RECORD"
}

# crossing_record_remove: remove the record, checked first as the reader
# checks it, durably.
crossing_record_remove() {
    if ! crossing_absent "$CROSS_RECORD"; then
        crossing_record_ok >/dev/null || return 1
    fi
    state_remove "$CROSS_RECORD"
}

# crossing_field <field>: the value of a record line.
crossing_field() {
    sed -n "s/^$1 //p" "$CROSS_RECORD" 2>/dev/null | head -n 1
}

# CROSS_PY_BODY: the parser the record is rewritten through. A record body
# (with or without one final newline) is valid when its first line is
# exactly "captua-crossing 6" and every
# other line is "<field> <value>", each field at most once, from the
# bridge's fields (step root rootid new newid pre old target flag service)
# and this script's dump; step is one of the steps this script or the
# bridge writes; root, rootid, new, newid, pre, old, target and flag are
# all there, new is <root>.new, pre is <root>.pre-merge, both identities
# are UUID:inode:generation, flag is crossing; a dump is an absolute path.
#   check <body>                   0 when <body> is valid
#   phase <path> <step> [<dump>]   <path>'s body, read and found valid, with
#                                  step set to <step> and, with <dump>, the
#                                  dump line set; printed only when the new
#                                  body is valid too. Fields keep the
#                                  bridge's order, the dump line last.
CROSS_PY_BODY='
import re, sys
FIELDS = ["step", "root", "rootid", "new", "newid", "pre", "old", "target", "flag", "service", "dump"]
STEPS = {"building", "copying", "exchanging", "renaming", "discarding", "discarded",
         "crossed", "installing", "migrating", "starting", "checkpointed"}
ID = re.compile(r"[^:\s]+:[0-9]+:[0-9]+\Z")
def parse(text):
    # One final newline is optional: the bridge writes its record without
    # one (its body passes through a command substitution), and this
    # script writes one.
    if text.endswith("\n"):
        text = text[:-1]
    lines = text.split("\n")
    if lines[0] != "captua-crossing 6":
        raise ValueError("its first line is not captua-crossing 6")
    order, values = [], {}
    for line in lines[1:]:
        key, sep, value = line.partition(" ")
        if not sep or key not in FIELDS or key in values or not value or "\r" in value:
            raise ValueError("a line is not a known field with a value: %r" % line)
        order.append(key)
        values[key] = value
    for key in ("step", "root", "rootid", "new", "newid", "pre", "old", "target", "flag"):
        if key not in values:
            raise ValueError("the field %s is missing" % key)
    if values["step"] not in STEPS:
        raise ValueError("the step %r is not one this script knows" % values["step"])
    if values["new"] != values["root"] + ".new" or values["pre"] != values["root"] + ".pre-merge":
        raise ValueError("its new or pre path is not the root'"'"'s")
    if not ID.match(values["rootid"]) or not ID.match(values["newid"]):
        raise ValueError("an identity is not a UUID:inode:generation")
    if values["flag"] != "crossing":
        raise ValueError("its flag is not crossing")
    if "dump" in values and not values["dump"].startswith("/"):
        raise ValueError("its dump is not an absolute path")
    return order, values
def render(order, values):
    keys = [k for k in order if k != "dump"] + (["dump"] if "dump" in values else [])
    return "captua-crossing 6\n" + "".join("%s %s\n" % (k, values[k]) for k in keys)
try:
    if sys.argv[1] == "check":
        parse(sys.argv[2])
    elif sys.argv[1] == "phase":
        with open(sys.argv[2], encoding="utf-8") as f:
            order, values = parse(f.read())
        values["step"] = sys.argv[3]
        if len(sys.argv) > 4 and sys.argv[4]:
            values["dump"] = sys.argv[4]
            if "dump" not in order:
                order.append("dump")
        body = render(order, values)
        parse(body)
        sys.stdout.write(body)
    else:
        sys.exit("unknown operation")
except (OSError, ValueError, UnicodeError) as e:
    sys.exit(str(e))
'

# crossing_set_phase <step> [dump]: the record at <step>, durably. The new
# body is built only from the record's own fields, read and validated
# (CROSS_PY_BODY phase), with step set to <step> and, with <dump>, the dump
# line set; it is checked again as a variable (CROSS_PY_BODY check) before
# it is written. Any read, parse or check that fails writes nothing and
# returns non-zero, so the step it guards does not begin.
# (Test only: with CAPTUA_TEST_DURABLE_LOG set, "phase <step>[ dump <dump>]"
# is appended to it after the write. With CAPTUA_UPDATE_KILL_AT=term:<step>,
# this function sends this script SIGTERM right after the durable write of
# <step>, before its caller's next statement.)
CHECKPOINT_WRITE_OK=0
crossing_set_phase() {
    local step="$1" dump="${2:-}" body out log
    if ! out="$(crossing_record_ok 2>&1)"; then
        echo "✗ The crossing record cannot be rewritten: $out"
        return 1
    fi
    # The body ends with a newline, which a command substitution would
    # strip: a marker after it keeps it.
    if ! body="$(python3 -c "$CROSS_PY_BODY" phase "$CROSS_RECORD" "$step" "$dump" 2>&1 && printf x)"; then
        echo "✗ The crossing record $CROSS_RECORD cannot be read and rewritten at step"
        echo "  $step: ${body%x}. It is left as it is."
        return 1
    fi
    body="${body%x}"
    if ! out="$(python3 -c "$CROSS_PY_BODY" check "$body" 2>&1)"; then
        echo "✗ The record built for step $step is not valid ($out); nothing is written."
        return 1
    fi
    if ! state_write 600 "$CROSS_RECORD" "$body"; then
        echo "✗ Could not write the crossing record $CROSS_RECORD at step $step."
        return 1
    fi
    [ "$step" != checkpointed ] || CHECKPOINT_WRITE_OK=1
    log="$(captua_env TEST_DURABLE_LOG)"
    [ -z "$log" ] || printf 'phase %s%s\n' "$step" "${2:+ dump $2}" >> "$log"
    if [ "$KILL_AT" = "term:$step" ]; then
        kill -TERM $$
    fi
    return 0
}

# crossing_refuse <line>...: print the lines and end the run, changing
# nothing.
crossing_refuse() {
    local line
    for line in "$@"; do echo "$line"; done
    echo "  Nothing has been changed; the crossing record ($CROSS_RECORD) is kept."
    exit 1
}

# crossing_unresolved <step>: the refusal for a record at migrating or
# starting (see the rule above).
crossing_unresolved() {
    echo "✗ The install of the crossed checkout ($CROSS_TARGET) stopped before its"
    echo "  success checkpoint (step: $1), so this update will not run."
    if [ "$1" = migrating ]; then
        echo "  The migration had begun: the database may be migrated or partly migrated."
    else
        echo "  The new version was started, or was about to be, and may have saved data."
    fi
    echo "  The backup taken with the backend stopped, before the migration, is:"
    echo "      ${CROSS_DUMP:-(not recorded)}"
    echo "  bound to crossed-merge: the database of $CROSS_OLD, the version before the"
    echo "  crossing. The code is $CROSS_TARGET."
    echo "  The ways out:"
    echo "    • restore that backup by hand (the database only; the code stays on"
    echo "      $CROSS_TARGET), then install again;"
    echo "    • roll back across the merge, to the previous checkout kept at"
    echo "      $CROSS_PRE_DIR:"
    echo "          sudo $SCRIPT_DIR/rollback-across-merge.sh"
    echo "  Nothing has been changed; the crossing record ($CROSS_RECORD) is kept."
    exit 1
}

# crossing_check: the rules above, up to the choice between an ordinary
# update and a crossed install (CROSSED=1). Every other outcome ends the run.
crossing_check() {
    local out step deployed sentinel img
    crossing_absent "$CROSS_RECORD" && return 0
    if ! out="$(crossing_record_ok 2>&1)"; then
        crossing_refuse "✗ The crossing record cannot be used: $out"
    fi
    if [ "$(head -n 1 "$CROSS_RECORD" 2>/dev/null)" != "captua-crossing 6" ]; then
        crossing_refuse "✗ $CROSS_RECORD is a crossing record this script cannot use: its first" \
            "  line is not 'captua-crossing 6'. See: sudo cat $CROSS_RECORD"
    fi
    CROSS_ROOT="$(crossing_field root)"
    CROSS_ROOT_ID="$(crossing_field rootid)"
    CROSS_NEW="$(crossing_field new)"
    CROSS_NEW_ID="$(crossing_field newid)"
    CROSS_PRE_DIR="$(crossing_field pre)"
    CROSS_OLD="$(crossing_field old)"
    CROSS_TARGET="$(crossing_field target)"
    CROSS_FLAG="$(crossing_field flag)"
    CROSS_DUMP="$(crossing_field dump)"
    step="$(crossing_field step)"
    if [ "$RESOLVE_FORWARD" -eq 1 ]; then
        crossing_refuse "✗ --resolve-forward does not apply while a crossing record exists" \
            "  ($CROSS_RECORD, step: $step)."
    fi
    case "$step" in
        crossed|installing|migrating|starting|checkpointed) ;;
        building|copying|exchanging|renaming|discarding|discarded)
            crossing_refuse "✗ An update that crosses this unit to the merged layout was stopped" \
                "  part-way (step: $step), so this update will not run. The bridge's" \
                "  update.sh, in the previous checkout, settles it:" \
                "      sudo ${CROSS_PRE_DIR:-$PROJECT_ROOT.pre-merge}/scripts/update.sh" ;;
        *)
            crossing_refuse "✗ $CROSS_RECORD names a step this script does not know ('$step')." ;;
    esac
    if [ -z "$CROSS_ROOT" ] || [ "$CROSS_ROOT" != "$(crossing_physical "$PROJECT_ROOT")" ] \
            || [ -L "$PROJECT_ROOT" ] \
            || [ "$CROSS_NEW" != "$CROSS_ROOT.new" ] || [ "$CROSS_PRE_DIR" != "$CROSS_ROOT.pre-merge" ] \
            || [ -z "$CROSS_OLD" ] || [ -z "$CROSS_TARGET" ] \
            || ! crossing_id_wellformed "$CROSS_ROOT_ID" || ! crossing_id_wellformed "$CROSS_NEW_ID"; then
        crossing_refuse "✗ $CROSS_RECORD is a crossing record this script cannot use for" \
            "  $PROJECT_ROOT: its root, new or pre paths are not this checkout's, or an" \
            "  identity is empty or not a UUID:inode:generation (step: $step). See:" \
            "      sudo cat $CROSS_RECORD"
    fi
    crossing_id_is "$CROSS_ROOT" "$CROSS_NEW_ID" \
        || crossing_refuse "✗ $CROSS_ROOT is not the new checkout the crossing made (its identity" \
            "  is $(crossing_id "$CROSS_ROOT" || echo unreadable), the record says $CROSS_NEW_ID; step: $step)."
    [ "$(crossing_head "$CROSS_ROOT")" = "$CROSS_TARGET" ] \
        || crossing_refuse "✗ $CROSS_ROOT is not at the crossing's target $CROSS_TARGET (HEAD is" \
            "  $(crossing_head "$CROSS_ROOT" | grep . || echo unreadable); step: $step)."
    crossing_absent "$CROSS_NEW" \
        || crossing_refuse "✗ $CROSS_NEW exists, and a completed crossing leaves none (step: $step)."
    crossing_id_is "$CROSS_PRE_DIR" "$CROSS_ROOT_ID" \
        || crossing_refuse "✗ $CROSS_PRE_DIR is not the previous checkout the crossing kept: it is" \
            "  missing, not a real directory, or its identity is not $CROSS_ROOT_ID (step: $step)."
    [ "$(crossing_head "$CROSS_PRE_DIR")" = "$CROSS_OLD" ] \
        || crossing_refuse "✗ $CROSS_PRE_DIR is not at the previous commit $CROSS_OLD (HEAD is" \
            "  $(crossing_head "$CROSS_PRE_DIR" | grep . || echo unreadable); step: $step)."
    [ "$CROSS_FLAG" = crossing ] \
        || crossing_refuse "✗ The crossing record does not say the crossing set the start flag" \
            "  (flag: ${CROSS_FLAG:-none}; step: $step)."
    case "$step" in
        migrating|starting) crossing_unresolved "$step" ;;
        checkpointed)
            deployed="$(tr -d '[:space:]' < "$LAST_DEPLOYED_SHA_FILE" 2>/dev/null || true)"
            sentinel="$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null || true)"
            # The checkpoint counts only once it is durable: the record
            # synced, with its directory, before anything is finished.
            if ! state_sync "$CROSS_RECORD"; then
                crossing_refuse "✗ The crossing record is at step: checkpointed, but it" \
                    "  could not be made durable (the fsync of $CROSS_RECORD or its" \
                    "  directory failed), so the checkpoint is not trusted. The previous" \
                    "  checkout is kept at $CROSS_PRE_DIR."
            fi
            if [ "$deployed" = "$CROSS_TARGET" ] && crossing_absent "$UNRESOLVED_FLAG" \
                    && [ "$sentinel" = crossed-merge ] && backend_healthy; then
                echo "→ The install of $CROSS_TARGET stopped after its checkpoint (step: checkpointed):"
                echo "  it answered /health and was recorded as deployed. Recording its frontend"
                echo "  image, then removing the crossing record..."
                # Every record the success path writes, before the crossing
                # record goes: last-deployed-frontend naming the running
                # image. The record is removed only once it does: an image
                # that cannot be read (a failed lookup, or no frontend
                # container: captua can answer /health with the frontend
                # container gone, since check-stack-health.sh checks it at
                # startup only) stops the run with the crossing record kept,
                # and a later run completes it.
                img="$(frontend_image_id || true)"
                if [ -z "$img" ]; then
                    echo "✗ The running frontend image could not be read, so it cannot be"
                    echo "  recorded in $LAST_DEPLOYED_FRONTEND_FILE. The unit runs $CROSS_TARGET;"
                    echo "  the crossing record is kept. Check the frontend container"
                    echo "  (docker compose ps), then run this again."
                    exit 1
                fi
                if ! state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $CROSS_TARGET"$'\n'"image: $img"$'\n'; then
                    echo "✗ Could not write $LAST_DEPLOYED_FRONTEND_FILE. The unit runs"
                    echo "  $CROSS_TARGET; the crossing record is kept. Run this again."
                    exit 1
                fi
                if ! crossing_record_remove; then
                    echo "✗ Could not remove $CROSS_RECORD. The unit runs $CROSS_TARGET; run this"
                    echo "  again."
                    exit 1
                fi
                echo "  ✓ Done. The unit runs $CROSS_TARGET; the previous checkout is kept at"
                echo "    $CROSS_PRE_DIR."
                exit 0
            fi
            crossing_refuse "✗ The crossing record is at step: checkpointed, but the install is not" \
                "  in the state a checkpoint leaves: last-deployed-SHA ${deployed:-none} (the target is" \
                "  $CROSS_TARGET), the start flag $(crossing_absent "$UNRESOLVED_FLAG" && echo absent || echo present)," \
                "  pre-update-SHA ${sentinel:-none}, the backend $(backend_healthy && echo healthy || echo 'not healthy')." \
                "  The previous checkout is kept at $CROSS_PRE_DIR." ;;
    esac
    # crossed or installing: the install runs, from the start.
    if [ -e "$UNRESOLVED_FILE" ] || [ -L "$UNRESOLVED_FILE" ]; then
        echo "✗ $UNRESOLVED_FILE exists beside the crossing record (step: $step), so this"
        echo "  update will not run. It recorded:"
        sed -e '/^rollback-command:/d' -e 's/^/      /' "$UNRESOLVED_FILE" 2>/dev/null || echo "      (the record could not be read)"
        echo "  The crossed install writes no such record; it is not this install's."
        echo "  The previous checkout, before the merge, is kept at $CROSS_PRE_DIR."
        echo "  Nothing has been changed; the crossing record ($CROSS_RECORD) is kept."
        exit 1
    fi
    if crossing_absent "$UNRESOLVED_FLAG"; then
        crossing_refuse "✗ The crossing record is at step: $step, but the start flag" \
            "  ($UNRESOLVED_FLAG) is missing."
    fi
    CROSSED=1
}
# A rollback across the merge (rollback-across-merge.sh) that stopped
# part-way keeps its record in /etc/captua until it is resolved; while it
# exists this script refuses before anything changes, whatever else it
# finds. The rollback script is in the merged checkout: here, or at
# <root>.post-merge once the checkouts have been exchanged.
# A record at done is finished business, removed here in the states
# across_done_settle names (below), and this run goes on.
# ---------------------------------------------------------------------------
# A rollback across the merge left at done. rollback-across-merge.sh writes
# its record at done once the old version answers /health and is recorded as
# deployed, then removes, each durably and in this order, the crossing
# record it undid, the crossed-merge sentinel (pre-update-SHA) and the
# record itself. A record at done is finished business: across_done_settle
# finishes what done left, in done's order, in either of two states, and
# returns 0 then (ACROSS_DONE_STATE a or b), or when there is no record or it
# is not at done; it returns 1, the record kept and the reason in
# ACROSS_DONE_ERR, otherwise:
#   (a) The old checkout (the record's preid) at the record's root, at its
#       old commit; last-deployed-SHA that commit; captua healthy; and no
#       crossing record, or the one this rollback undid (its newid the
#       record's rootid, its target the record's merged). That crossing
#       record, then the sentinel when it reads crossed-merge, then the
#       record are removed.
#   (b) A crossing record at crossed whose rootid is the record's preid,
#       whose old is the record's old and whose pre is the record's pre,
#       with that checkout there at that commit, and last-deployed-SHA the
#       old commit: the bridge has crossed again from the checkout the
#       rollback restored, and that crossing is not this rollback's to
#       remove; the record is removed. This depends on the bridge leaving
#       last-deployed-SHA as it was while it crosses: 0f4b969:scripts/
#       update.sh ends a crossing with exit 3 at line 3511, before any write
#       of it, and writes it only at line 2921 (--resolve-forward) and line
#       4164 (an update that completes).
# The files it reads and removes are named here, once, for the three
# scripts that carry this block (update.sh, rollback-update.sh,
# rollback-across-merge.sh). The records are read with rollback-across-
# merge.sh's checks (no symlinks, this user's, 0600 in a 0700 directory, the
# exact header and fields). It uses crossing_id_is, crossing_head,
# crossing_absent, backend_healthy and state_remove.
# ---------------------------------------------------------------------------
# Before the rename phase, rename_preflight reads these records under their
# old names too (scripts/captua-names.sh), and refuses a crossing record, or
# a rollback-across-merge record not at done: such a unit takes 0.3.1 first.
ACROSS_RECORD="/etc/captua/rollback-across-merge"
ACROSS_CROSS_RECORD="/etc/captua/crossing"
ACROSS_DEPLOYED_FILE="/var/lib/captua/backups/last-deployed-SHA"
ACROSS_SENTINEL_FILE="/var/lib/captua/backups/pre-update-SHA"
ACROSS_DONE_PY='
import os, re, stat, sys
def ok_file(f):
    d = os.path.dirname(f)
    sd, sf = os.lstat(d), os.lstat(f)
    if not stat.S_ISDIR(sd.st_mode) or sd.st_uid != os.geteuid() or stat.S_IMODE(sd.st_mode) != 0o700:
        sys.exit("%s must be a directory (not a symlink) owned by uid %d with mode 0700" % (d, os.geteuid()))
    if not stat.S_ISREG(sf.st_mode) or sf.st_uid != os.geteuid() or stat.S_IMODE(sf.st_mode) != 0o600:
        sys.exit("%s must be a regular file (not a symlink) owned by uid %d with mode 0600" % (f, os.geteuid()))
FIELDS = ["step", "rule", "crossing", "root", "rootid", "pre", "post", "preid",
          "old", "merged", "dump", "digest", "image", "flag",
          "dbname", "dbuser", "dbhost", "dbport", "envkeep"]
ID = re.compile(r"[^:\s]+:[0-9]+:[0-9]+\Z")
SHA = re.compile(r"[0-9a-f]{40,64}\Z")
rec, cross = sys.argv[1], sys.argv[2]
try:
    ok_file(rec)
    text = open(rec, encoding="utf-8").read()
    if text.endswith("\n"):
        text = text[:-1]
    lines = text.split("\n")
    if lines[0] != "captua-rollback-across-merge 1" or len(lines) != len(FIELDS) + 1:
        sys.exit("%s is not a rollback record this script reads" % rec)
    v = {}
    for key, line in zip(FIELDS, lines[1:]):
        k, sep, value = line.partition(" ")
        if k != key or not sep or not value or " " in value or "\r" in value:
            sys.exit("%s: the line %r is not the field %s" % (rec, line, key))
        v[key] = value
    if v["step"] != "done":
        print("notdone")
        sys.exit(0)
    if not ID.match(v["preid"]) or not ID.match(v["rootid"]) or not SHA.match(v["old"]) \
            or not SHA.match(v["merged"]) or v["pre"] != v["root"] + ".pre-merge":
        sys.exit("%s names no valid checkouts" % rec)
    out = [v["root"], v["pre"], v["preid"], v["old"], v["rootid"], v["merged"]]
    if os.path.lexists(cross):
        ok_file(cross)
        ctext = open(cross, encoding="utf-8").read()
        if ctext.endswith("\n"):
            ctext = ctext[:-1]
        clines = ctext.split("\n")
        if clines[0] != "captua-crossing 6":
            sys.exit("%s is not a crossing record this script reads" % cross)
        c = {}
        for line in clines[1:]:
            k, sep, value = line.partition(" ")
            if sep and k not in c:
                c[k] = value
        out += ["crossing"] + [c.get(k) or "-" for k in ("step", "rootid", "old", "pre", "newid", "target")]
    else:
        out += ["nocrossing", "-", "-", "-", "-", "-", "-"]
    print(" ".join(out))
except (OSError, UnicodeError) as e:
    sys.exit(str(e))
'
ACROSS_DONE_ERR=""
ACROSS_DONE_STATE=""
across_done_settle() {
    local out root pre preid old rootid merged has step c_rootid c_old c_pre c_newid c_target deployed
    ACROSS_DONE_ERR=""; ACROSS_DONE_STATE=""
    crossing_absent "$ACROSS_RECORD" && return 0
    if ! out="$(python3 -c "$ACROSS_DONE_PY" "$ACROSS_RECORD" "$ACROSS_CROSS_RECORD" 2>&1)"; then
        ACROSS_DONE_ERR="$out"
        return 1
    fi
    [ "$out" != notdone ] || return 1
    read -r root pre preid old rootid merged has step c_rootid c_old c_pre c_newid c_target <<< "$out"
    deployed="$(tr -d '[:space:]' < "$ACROSS_DEPLOYED_FILE" 2>/dev/null || true)"
    if crossing_id_is "$root" "$preid" && [ "$(crossing_head "$root")" = "$old" ] \
            && [ "$deployed" = "$old" ] \
            && { [ "$has" = nocrossing ] || { [ "$c_newid" = "$rootid" ] && [ "$c_target" = "$merged" ]; }; } \
            && backend_healthy; then
        if [ "$has" = crossing ] && ! state_remove "$ACROSS_CROSS_RECORD"; then
            ACROSS_DONE_ERR="could not remove $ACROSS_CROSS_RECORD"
            return 1
        fi
        if [ "$(tr -d '[:space:]' < "$ACROSS_SENTINEL_FILE" 2>/dev/null)" = crossed-merge ] \
                && ! state_remove "$ACROSS_SENTINEL_FILE"; then
            ACROSS_DONE_ERR="could not remove $ACROSS_SENTINEL_FILE"
            return 1
        fi
        ACROSS_DONE_STATE=a
    elif [ "$has" = crossing ] && [ "$step" = crossed ] && [ "$c_rootid" = "$preid" ] \
            && [ "$c_old" = "$old" ] && [ "$c_pre" = "$pre" ] && crossing_id_is "$pre" "$preid" \
            && [ "$(crossing_head "$pre")" = "$old" ] && [ "$deployed" = "$old" ]; then
        ACROSS_DONE_STATE=b
    else
        ACROSS_DONE_ERR="the rollback record is at done, but the unit is in neither state that finishes it (see across_done_settle)"
        return 1
    fi
    if ! state_remove "$ACROSS_RECORD"; then
        ACROSS_DONE_ERR="could not remove $ACROSS_RECORD"
        ACROSS_DONE_STATE=""
        return 1
    fi
    echo "→ A rollback across the merge to $old had finished; what its done phase left is removed."
}
# A handed-over run skips the checks below, up to the banner: the previous
# update.sh made them before it pulled, and found no record that stops an
# update, and no crossing (a crossed install does not pull, so it never hands
# over).
# The rename phase's record (see rename_load): whether this unit still has
# its old names, and whether an install after the phase is under way. A
# stopped install refuses here (rename_check).
rename_load
rename_reexec_accept
rename_check
[ "$HANDOVER_IN" -eq 1 ] || across_done_settle || true
if [ "$HANDOVER_IN" -ne 1 ] && { [ -e "$ACROSS_RECORD" ] || [ -L "$ACROSS_RECORD" ]; }; then
    across="$SCRIPT_DIR/rollback-across-merge.sh"
    [ ! -f "$(crossing_physical "$PROJECT_ROOT").post-merge/scripts/rollback-across-merge.sh" ] \
        || across="$(crossing_physical "$PROJECT_ROOT").post-merge/scripts/rollback-across-merge.sh"
    echo "✗ A rollback across the merge stopped part-way ($ACROSS_RECORD, phase:"
    echo "  $(sed -n 's/^step //p' "$ACROSS_RECORD" 2>/dev/null | head -n 1 | grep . || echo unreadable)), so this update will not run. That script resolves it:"
    echo "      sudo $across --resume-after-restore"
    echo "  Run without --resume-after-restore, it prints the phase, the backup and"
    echo "  the ways out."
    [ -z "$ACROSS_DONE_ERR" ] || echo "  ($ACROSS_DONE_ERR.)"
    echo "  Nothing has been changed."
    exit 1
fi
[ "$HANDOVER_IN" -eq 1 ] || crossing_check

# An earlier update was left unresolved (see UNRESOLVED_FILE). Refuse before
# anything is fetched, built, stopped or written. The record's kinds:
#   started-failed  the new version was started and the update then failed;
#                   the database is migrated for it (the default for a record
#                   with no kind field)
#   restore-failed  the automatic database restore failed after the database
#                   had been dropped; only the rollback can repair it
#   restore-refused the automatic restore was refused before anything was
#                   dropped; the database is as the migration left it
#   migrated-not-restored
#                   a migration began and the code was not moved back (the
#                   restore failed, or the run was cut off)
record_field() {
    sed -n "s/^$1: //p" "$UNRESOLVED_FILE" 2>/dev/null | head -n 1
}
UNRESOLVED_KIND=""
# A crossed install (crossing_check, above) owns the flag: the crossing set
# it, and no record goes with it.
# So does the rename record, from the phase to the end of the install after it.
if [ "$HANDOVER_IN" -ne 1 ] && [ "$CROSSED" -ne 1 ] && ! { rename_present "$RENAME_RECORD" && [ "$RENAME_INSTALL" != done ]; } && ! { [ -e "$UNRESOLVED_FILE" ] || [ -L "$UNRESOLVED_FILE" ]; } && [ -e "$UNRESOLVED_FLAG" ]; then
    echo "✗ $UNRESOLVED_FLAG exists without its record, so this update will not run."
    echo "  An earlier update or rollback could not write $UNRESOLVED_FILE, or it"
    echo "  was removed by hand. While the flag exists systemd does not start captua."
    echo "  Find out which version the code is on and whether the database matches"
    echo "  it (that run's output, systemctl status captua) before going on. When"
    echo "  they agree, remove the flag and run this again:"
    echo "      sudo rm $UNRESOLVED_FLAG"
    exit 1
fi
if [ "$HANDOVER_IN" -ne 1 ] && { [ -e "$UNRESOLVED_FILE" ] || [ -L "$UNRESOLVED_FILE" ]; }; then
    UNRESOLVED_KIND="$(record_field kind)"
    [ -n "$UNRESOLVED_KIND" ] || UNRESOLVED_KIND=started-failed
fi
if [ -n "$UNRESOLVED_KIND" ] && [ "$RESOLVE_FORWARD" -ne 1 ]; then
    echo "✗ An earlier update was left unresolved, so this update will not run."
    echo ""
    if [ "$UNRESOLVED_KIND" = restore-refused ]; then
        echo "  That update failed after its migration, and the database restore was"
        echo "  refused ($(record_field refused-because)): nothing was dropped, and the"
        echo "  database is as the migration left it, while the code is back on"
        echo "  code-commit below. The unit was left stopped. It recorded, in"
        echo "  $UNRESOLVED_FILE:"
    elif [ "$UNRESOLVED_KIND" = restore-failed ] && [ "$(record_field recorded-by)" = rollback-update.sh ]; then
        echo "  A rollback dropped the database and did not finish loading its backup"
        echo "  (it failed or was cut off): the database may be empty or partly"
        echo "  restored. The unit was left stopped. It recorded, in"
        echo "  $UNRESOLVED_FILE:"
    elif [ "$UNRESOLVED_KIND" = restore-failed ]; then
        echo "  That update failed, and restoring the database from its backup then"
        echo "  failed too: the database may be empty or partly restored. The unit"
        echo "  was left stopped. It recorded, in $UNRESOLVED_FILE:"
    elif [ "$UNRESOLVED_KIND" = migrated-not-restored ]; then
        echo "  That update failed after its migration began (or was cut off during"
        echo "  it), and the code was not moved back: code-commit below is where the"
        echo "  checkout is. The database may be migrated or partly migrated. The unit"
        echo "  was left stopped. It recorded, in $UNRESOLVED_FILE:"
    else
        echo "  That update started the new version and then failed: the code is the"
        echo "  new version's, and the database is migrated for it."
        if [ -e "$UNRESOLVED_FLAG" ]; then
            echo "  The unit was left stopped."
        fi
        echo "  It recorded, in $UNRESOLVED_FILE:"
    fi
    sed 's/^/      /' "$UNRESOLVED_FILE" 2>/dev/null || echo "      (the record could not be read)"
    if [ ! -e "$UNRESOLVED_FLAG" ]; then
        echo "  ⚠ The unit was NOT kept stopped: there is no start flag"
        echo "    ($UNRESOLVED_FLAG), so captua may have run since, on a reboot or a"
        echo "    restart, and may have taken writes that a rollback would discard."
    fi
    rec_mtime="$(stat -c %Y "$UNRESOLVED_FILE" 2>/dev/null || stat -f %m "$UNRESOLVED_FILE" 2>/dev/null || echo "")"
    if [ -n "$rec_mtime" ]; then
        rec_age=$(( $(date +%s) - rec_mtime ))
        echo "  The record is $((rec_age / 3600))h $(((rec_age % 3600) / 60))m old."
        # From the second after the record: the failed version's own start
        # can share the second the record was written in.
        if rec_starts="$(journalctl -u captua --since "@$((rec_mtime + 1))" -o cat --no-pager 2>/dev/null)"; then
            if printf '%s\n' "$rec_starts" | grep -q 'Started captua[.]service'; then
                echo "  ⚠ captua HAS been started since it was written (journal): the unit may"
                echo "    have run on code and data that do not agree. Check before choosing."
            else
                echo "  captua has not been started since it was written (journal)."
            fi
        else
            echo "  Whether captua has been started since could not be read from the journal."
        fi
    fi
    echo ""
    if [ "$UNRESOLVED_KIND" = restore-failed ] || [ "$UNRESOLVED_KIND" = restore-refused ]; then
        echo "  The way forward is to restore the database from that backup, with:"
        echo "       $(record_field rollback-command)"
        echo "  It removes this record when it succeeds."
    else
        echo "  Two ways forward:"
        echo "  1. Return to the previous version, code and database:"
        echo "       $(record_field rollback-command)"
        echo "     It discards everything written since that backup. It removes this"
        echo "     record when it succeeds."
        echo "     (If the checkout has modified files, clear them first: the rollback"
        echo "     refuses a checkout with local changes.)"
        echo "  2. Keep the failed version, once whatever stopped it is fixed:"
        echo "       sudo $SCRIPT_DIR/update.sh --resolve-forward"
        echo "     It checks that the code is that version and that the database is at"
        echo "     its migration head, records it as deployed and starts it. To deploy"
        echo "     a fixed commit instead of starting this one, add --no-start, then"
        echo "     run update.sh as usual."
    fi
    exit 1
fi
if [ "$HANDOVER_IN" -ne 1 ] && [ "$RESOLVE_FORWARD" -eq 1 ] && [ -z "$UNRESOLVED_KIND" ]; then
    echo "✗ --resolve-forward: there is no unresolved update to resolve"
    echo "  ($UNRESOLVED_FILE does not exist)."
    exit 2
fi
if [ "$RESOLVE_FORWARD" -eq 1 ] && { [ "$UNRESOLVED_KIND" = restore-failed ] || [ "$UNRESOLVED_KIND" = restore-refused ]; }; then
    echo "✗ --resolve-forward cannot resolve this record (kind: $UNRESOLVED_KIND)."
    echo "  The database restore failed, so there is no version to keep. Restore"
    echo "  the database with:"
    echo "       $(record_field rollback-command)"
    exit 1
fi

if [ "$HANDOVER_IN" -ne 1 ]; then
    echo "=========================================="
    echo " Digitization Toolkit — Update"
    echo "=========================================="
    echo ""
fi

# ---------------------------------------------------------------------------
# 0. Safety net. A failure after the code has moved puts the previous
#    version back (step 0a records it). Before the service is stopped, the
