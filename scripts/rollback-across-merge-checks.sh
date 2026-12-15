# rollback-across-merge-checks.sh: part of rollback-across-merge.sh, which
# loads it with `.`; it is not run on its own. It holds the durable state
# writes (state_write and the rest), the backend's health and the frontend
# image, the start guard's drop-in, the crossing's identities and the
# exchange, the checks on the old checkout, the database settings and their
# checks, and the crossing record's parser. rollback-across-merge.sh loads
# it once it holds the update locks, before the first phase.
#
# Version: 0.5.0

# Durable state (state_write, state_remove, state_sync, state_publish), as
# update.sh writes it.
# ---- verbatim from scripts/update.sh:339-426 (this release) ----
STATE_PY='
import os, sys
op, mode, path = sys.argv[1], int(sys.argv[2], 8), sys.argv[3]
d = os.path.dirname(path) or "."
def fsync_dir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
if op == "write":
    data = sys.argv[4].encode()
    # <path>.tmp: one update or rollback runs at a time (the lock), so a
    # file left there is a stale one, removed; anything else there (a
    # directory) fails the write.
    tmp = path + ".tmp"
    if os.path.lexists(tmp) and not os.path.isdir(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(fd, mode)
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    os.rename(tmp, path)
elif op == "remove":
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
elif op == "sync":
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
elif op == "publish":
    # <path> renamed to argv[4], in the same directory; logged as the name
    # it now has.
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    os.rename(path, sys.argv[4])
    path = sys.argv[4]
else:
    sys.exit("unknown operation " + op)
# Test only: CAPTUA_TEST_FSYNC_FAIL=<text> (DTK_ too) fails a write or a
# sync, after its rename, at the directory fsync, when the file holds
# <text>; with CAPTUA_TEST_FSYNC_FAIL_MARK=<file>, only once, while <file>
# does not exist (it is then created).
fail_text = os.environ.get("CAPTUA_TEST_FSYNC_FAIL") or os.environ.get("DTK_TEST_FSYNC_FAIL")
if fail_text and op in ("write", "sync"):
    try:
        with open(path, errors="replace") as f:
            held = f.read()
    except OSError:
        held = ""
    mark = os.environ.get("CAPTUA_TEST_FSYNC_FAIL_MARK") or os.environ.get("DTK_TEST_FSYNC_FAIL_MARK")
    if fail_text in held and not (mark and os.path.exists(mark)):
        if mark:
            open(mark, "w").close()
        sys.exit("test: the directory fsync failed")
fsync_dir(d)
fsync_dir(os.path.dirname(os.path.abspath(d)))
log = os.environ.get("CAPTUA_TEST_DURABLE_LOG") or os.environ.get("DTK_TEST_DURABLE_LOG")
if log:
    with open(log, "a") as f:
        f.write("durable %s %s\n" % (op, path))
'
state_write() {
    python3 -c "$STATE_PY" write "$1" "$2" "$3"
}
state_remove() {
    python3 -c "$STATE_PY" remove 0 "$1"
}
state_sync() {
    python3 -c "$STATE_PY" sync 0 "$1"
}
state_publish() {
    python3 -c "$STATE_PY" publish 0 "$1" "$2"
}
# ---- end of the verbatim copy ----

# ---- verbatim from scripts/update.sh:520-540 (this release) ----
# Is the unit serving? The service active AND the backend answering /health.
# is-active alone is not enough: a backend that refuses to start (a schema
# not at head, assert_schema_at_head in backend app/main.py) exits and is
# started again under Restart=on-failure, and the unit reads as active for
# part of every attempt. ExecStartPost (check-stack-health.sh) keeps the unit
# "activating" until the containers are up, so is-active covers the db and
# frontend; /health covers the backend, which answers only once its startup
# checks have passed.
backend_healthy() {
    systemctl is-active --quiet dtk 2>/dev/null || return 1
    curl -fsS --max-time 5 http://127.0.0.1:8000/health 2>/dev/null | grep -q '"status": *"ok"'
}

# Immutable image id of the running frontend container; empty on any error.
frontend_image_id() {
    local cid
    cid="$($COMPOSE ps -q frontend 2>/dev/null | head -n 1)" || return 1
    [ -n "$cid" ] || return 1
    docker container inspect --format '{{.Image}}' "$cid" 2>/dev/null
}

# ---- end of the verbatim copy ----

# ---- verbatim from scripts/update.sh:1390-1429 (this release) ----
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
# ---- end of the verbatim copy ----

# ---- verbatim from scripts/update.sh:1654-1693 (this release) ----
# Is the new backend fully stopped? The unit inactive or failed with no main
# process, and no uvicorn left for it (stop.sh, the unit's ExecStop, finds the
# backend by "uvicorn app.main:app" and SIGTERMs it, then SIGKILLs it after
# 2s). The bracket keeps pgrep from matching a command line that merely
# contains the pattern.
backend_fully_stopped() {
    local state pid
    state="$(systemctl show dtk -p ActiveState --value 2>/dev/null)"
    case "$state" in inactive|failed) ;; *) return 1 ;; esac
    pid="$(systemctl show dtk -p MainPID --value 2>/dev/null)"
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

# The drop-in that keeps dtk from starting while the flag exists. Written
# idempotently, root's, with a daemon-reload only when it changed.
ensure_unresolved_dropin() {
    local want
    want="$(printf '%s\n' \
        "# Written by scripts/update.sh. While $UNRESOLVED_FLAG exists an update" \
        "# was left unresolved (see $UNRESOLVED_FILE) and dtk must not start." \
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
# ---- end of the verbatim copy ----

# Identities, the record directory's checks and the exchange: the bridge
# release's own code, with which it wrote the crossing record's identities
# and made the first exchange.
# ---- verbatim from 0f4b969:scripts/update.sh:841-963 ----
# crossing_physical <dir>: <dir>'s path with every symlink resolved.
crossing_physical() {
    ( cd "$1" 2>/dev/null && pwd -P ) || true
}

# crossing_id <path>: "<filesystem UUID>:<st_ino>:<generation>" when <path>
# is a real
# directory (lstat: a symlink is not one) on a filesystem with a UUID; empty
# otherwise, with a non-zero status (and nothing printed) for one mounted on its own (findmnt's mount point is
# not its parent's), or one whose inode generation cannot be read. The
# generation (FS_IOC_GETVERSION, which ext4 keeps per inode and changes when
# an inode number is used again) tells a directory from another that was
# later given the same inode number. (Test only: CROSS_GEN_READER=fake, set
# by the suite, reads generations from FAKE_GENERATIONS, and fails for the
# path FAKE_GEN_FAIL names.) Not st_dev: a device's number can change across a
# reboot (a USB disk found as sdb instead of sda); its filesystem's UUID and
# an inode's number do not.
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

# crossing_sync: flush the filesystems to disk (`sync -f` is GNU-only), so
# that nothing the record goes on to say has happened is lost to a power
# cut. Its status is checked at every call.
crossing_sync() {
    python3 -c 'import os; os.sync()' || { echo "✗ Could not flush the filesystems to disk."; return 1; }
}

# The record's directory and file, checked with lstat: a real directory
# owned by the user this script runs as, mode 0700; a regular file of that
# owner, mode 0600. crossing_record_dir_ok makes the directory, 0700, when
# it is missing.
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
# ---- end of the verbatim copy ----

# ---- verbatim from 0f4b969:scripts/update.sh:1554-1590 ----
# crossing_exchange <a> <b>: exchange two directories in one rename(2), so
# that at every instant each path names a complete directory: Linux
# renameat2(RENAME_EXCHANGE) through libc (or the raw system call where libc
# has no wrapper); renamex_np(RENAME_SWAP) on macOS, for the test suite. Its
# exit status is not evidence either way: crossing_after_exchange reads the
# directories. (Test only: KILL_AT=cross-exchange-helper kills it with
# SIGKILL just after a successful exchange.)
crossing_exchange() {
    KILL_AT="$KILL_AT" python3 -c '
import ctypes, os, signal, sys
a, b = os.fsencode(sys.argv[1]), os.fsencode(sys.argv[2])
libc = ctypes.CDLL(None, use_errno=True)
if sys.platform.startswith("linux"):
    AT_FDCWD, RENAME_EXCHANGE = -100, 2
    if hasattr(libc, "renameat2"):
        f = libc.renameat2
        f.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        r = f(AT_FDCWD, a, AT_FDCWD, b, RENAME_EXCHANGE)
    else:
        nr = {"aarch64": 276, "x86_64": 316, "armv7l": 382, "armv6l": 382}.get(os.uname().machine)
        if nr is None:
            sys.exit("renameat2: no system call number for " + os.uname().machine)
        f = libc.syscall
        f.argtypes = [ctypes.c_long, ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        r = f(nr, AT_FDCWD, a, AT_FDCWD, b, RENAME_EXCHANGE)
elif sys.platform == "darwin":
    f = libc.renamex_np
    f.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
    r = f(a, b, 2)
else:
    sys.exit("no atomic exchange of directories on " + sys.platform)
if r != 0:
    sys.exit("exchange failed: " + os.strerror(ctypes.get_errno()))
if os.environ.get("KILL_AT") == "cross-exchange-helper":
    os.kill(os.getpid(), signal.SIGKILL)
' "$1" "$2"
}
# ---- end of the verbatim copy ----

# The bridge's clean-checkout checks. They read PROJECT_ROOT; the old
# checkout's are run with it set to that checkout, in a subshell
# (old_checkout_clean).
# ---- verbatim from 0f4b969:scripts/update.sh:661-732 ----
# gitlinks_match_head <repo-dir> [checked-out]: 0 when every submodule's
# entry in the index equals the gitlink in HEAD's tree and, with
# "checked-out", the commit checked out in the submodule equals it too
# (recursively); 1 when one differs; 2 when something could not be read.
# `git submodule status` is no substitute: it compares the submodule with the
# index, so a gitlink staged to another commit, with the submodule on that
# commit, reads as on its pin. `diff --cached --ignore-submodules=all` does
# not see a staged gitlink at all.
gitlinks_match_head() {
    local dir="$1" mode="${2:-}" tree line sha path idx cur rc
    tree="$(run_as_repo_owner git -C "$dir" ls-tree -r HEAD 2>/dev/null)" || return 2
    while IFS= read -r line; do
        [ "${line%% *}" = 160000 ] || continue
        sha="$(printf '%s' "${line%%$'\t'*}" | awk '{print $3}')"
        path="${line#*$'\t'}"
        idx="$(run_as_repo_owner git -C "$dir" ls-files -s -- "$path" 2>/dev/null | awk '{print $2}')" || return 2
        [ "$idx" = "$sha" ] || return 1
        if [ "$mode" = checked-out ]; then
            [ -e "$dir/$path/.git" ] || return 1
            cur="$(run_as_repo_owner git -C "$dir/$path" rev-parse HEAD 2>/dev/null)" || return 2
            [ "$cur" = "$sha" ] || return 1
            rc=0
            gitlinks_match_head "$dir/$path" checked-out || rc=$?
            [ "$rc" -eq 0 ] || return "$rc"
        fi
    done <<< "$tree"
    return 0
}

# flagged_index_entries: print "<tag> <path>" for every index entry marked
# assume-unchanged (a lowercase tag in `git ls-files -v`) or skip-worktree
# (S), in the superproject and in every submodule, recursively; submodule
# paths are given from the superproject. Exit 2 when a listing failed. git
# does not report changes to such an entry, so tracked_files_modified cannot
# see them; rollback-update.sh refuses the same flags in its own preflight.
flagged_index_entries() {
    local super subs
    super="$(run_as_repo_owner git -C "$PROJECT_ROOT" ls-files -v 2>/dev/null)" || return 2
    # git's output is held first, so a failed listing fails the foreach
    # rather than the sed that prefixes the paths; nothing is written.
    subs="$(run_as_repo_owner git -C "$PROJECT_ROOT" submodule foreach --quiet --recursive \
        'out="$(git ls-files -v)" || exit 1; printf "%s\n" "$out" | sed "s|^\(.\) |\1 $displaypath/|"' 2>/dev/null)" || return 2
    printf '%s\n%s\n' "$super" "$subs" | grep '^[a-zS] '
    return 0
}

# Tracked files modified anywhere in the checkout? 0 clean, 1 modified,
# anything else a read that failed (treated as modified). Superproject files
# with submodules ignored, then each submodule's own files: a submodule that is
# merely on a different commit is what an interrupted update leaves, and the
# restore moves it; a modified file inside it is someone's work, and the
# restore will not discard it. The same refusal rollback-update.sh makes.
tracked_files_modified() {
    local rc=0 subs sub
    # Working tree against HEAD, then the index against HEAD: `diff HEAD`
    # alone misses a change that is staged and then undone in the file.
    run_as_repo_owner git -C "$PROJECT_ROOT" diff HEAD --quiet --ignore-submodules=all 2>/dev/null || rc=$?
    [ "$rc" -eq 0 ] || return "$rc"
    run_as_repo_owner git -C "$PROJECT_ROOT" diff --cached HEAD --quiet --ignore-submodules=all 2>/dev/null || rc=$?
    [ "$rc" -eq 0 ] || return "$rc"
    # A gitlink staged to a commit other than HEAD's is a staged change as
    # well, which the line above does not see.
    gitlinks_match_head "$PROJECT_ROOT" || return $?
    subs="$(run_as_repo_owner git -C "$PROJECT_ROOT" submodule foreach --quiet --recursive 'printf "%s\n" "$displaypath"' 2>/dev/null)" || return 2
    for sub in $subs; do
        run_as_repo_owner git -C "$PROJECT_ROOT/$sub" diff HEAD --quiet 2>/dev/null || rc=$?
        [ "$rc" -eq 0 ] || return "$rc"
        run_as_repo_owner git -C "$PROJECT_ROOT/$sub" diff --cached HEAD --quiet 2>/dev/null || rc=$?
        [ "$rc" -eq 0 ] || return "$rc"
    done
    return 0
}
# ---- end of the verbatim copy ----

# old_checkout_clean <dir>: the old checkout at <dir> is the code that will
# run: every submodule initialised and on the commit the superproject pins
# (no gitlink staged to another), no entry marked assume-unchanged or
# skip-worktree, no tracked file modified or staged. Non-zero, the reason in
# CLEAN_ERR, otherwise; a check that cannot be read counts as failed.
CLEAN_ERR=""
old_checkout_clean() {
    local dir="$1" rc=0 flagged
    ( PROJECT_ROOT="$dir"; gitlinks_match_head "$dir" checked-out ) || rc=$?
    if [ "$rc" -eq 1 ]; then
        CLEAN_ERR="a submodule of $dir is not initialised or not on the commit its superproject pins, or a gitlink is staged to another (git -C $dir submodule status)"
        return 1
    elif [ "$rc" -ne 0 ]; then
        CLEAN_ERR="the submodules of $dir and their pins could not be read"
        return 1
    fi
    if ! flagged="$( PROJECT_ROOT="$dir"; flagged_index_entries )"; then
        CLEAN_ERR="the index of $dir could not be read"
        return 1
    fi
    if [ -n "$flagged" ]; then
        CLEAN_ERR="$dir has index entries marked assume-unchanged or skip-worktree: $(printf '%s' "$flagged" | tr '\n' ' ')"
        return 1
    fi
    ( PROJECT_ROOT="$dir"; tracked_files_modified ) || rc=$?
    if [ "$rc" -ne 0 ]; then
        CLEAN_ERR="$dir has modified or staged tracked files, or they could not be read (git -C $dir status)"
        return 1
    fi
}
# old_dir: where the old checkout is now, by the record's identities.
old_dir() {
    if crossing_id_is "$A_ROOT" "$A_PREID"; then echo "$A_ROOT"; else echo "$A_PRE"; fi
}
refuse_unless_clean() {
    local d
    d="$(old_dir)"
    old_checkout_clean "$d" \
        || refuse "✗ The checkout before the merge, at $d, is not the code that would run:" \
            "  $CLEAN_ERR."
}

# The database settings are the old checkout's backend's own: its settings
# module (app.core.config, the Settings class the service builds) run with
# its own pixi environment, in its backend directory, with the environment
# the service has (dtk.service sets PATH, and HOME is the user's), reading
# <env file> where the service reads ../.env, and the other files it reads
# as they are. SETTINGS_PY prints the four values as JSON, with the
# projects root and the data directory (for the stem guard); settings_json
# <checkout> <env file> prints that JSON, or fails, the reason printed, when
# the environment cannot run it; db_resolve <checkout> <env file> prints
# "<name> <user> <host> <port>" from it, or fails when a value is empty or
# holds whitespace (the record cannot hold either).
# PROBE_FIELDS: the settings the probe returns, as "<output key>:<Settings
# field>" pairs. SETTINGS_PY prints exactly these keys, and db_literal_check
# checks exactly these fields, so the two cannot name different settings.
PROBE_FIELDS="name:DATABASE_NAME user:DATABASE_USER host:DATABASE_HOST port:DATABASE_PORT projects_root:PROJECTS_ROOT data_dir:DATA_DIR"
SETTINGS_PY='
import json, sys
sys.path.insert(0, ".")
from app.core.config import ENV_FILES, Settings
s = Settings(_env_file=(sys.argv[1],) + tuple(ENV_FILES[1:]))
pairs = [p.split(":", 1) for p in sys.argv[2].split()]
print(json.dumps({key: getattr(s, field) for key, field in pairs}))
'
settings_json() {
    local c="$1" env="$2" py out
    py="$c/backend/.pixi/envs/default/bin/python"
    if [ ! -x "$py" ]; then
        echo "the old checkout's environment has no python ($py)"
        return 1
    fi
    # The paths go to sh as arguments, never to env: env would take a path
    # holding "=" for a variable.
    # The old checkout's Python writes no bytecode here: -B and PYTHONDONTWRITEBYTECODE=1.
    if ! out="$( run_as_user env -i HOME="$DTK_USER_HOME" PYTHONDONTWRITEBYTECODE=1 \
            PATH="$DTK_USER_HOME/.pixi/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
            /bin/sh -c 'cd "$1" && exec "$2" -B -c "$3" "$4" "$5"' sh "$c/backend" "$py" "$SETTINGS_PY" "$env" "$PROBE_FIELDS" 2>&1 )"; then
        echo "the old checkout's settings module could not be run: $(printf '%s' "$out" | tail -n 1)"
        return 1
    fi
    printf '%s\n' "$out" | tail -n 1
}
db_resolve() {
    local out
    out="$(settings_json "$1" "$2")" || { echo "$out"; return 1; }
    printf '%s' "$out" | python3 -c '
import json, re, sys
try:
    v = json.loads(sys.stdin.read())
    vals = [str(v[k]) for k in ("name", "user", "host", "port")]
except Exception as e:
    sys.exit("the old checkout'"'"'s settings printed no four values: %s" % e)
for x in vals:
    if x == "" or re.search(r"\s", x):
        sys.exit("a database setting is empty or holds whitespace: %r" % x)
print(" ".join(vals))'
}
# Literal values only. The probe runs under env -i, and the service has
# variables of its own (USER, set by systemd, for one), so a value that
# python-dotenv would interpolate (${...}) can resolve otherwise in the
# service than in the probe. db_literal_check <checkout> <env file> fails,
# the name and the file printed, when any file the backend reads (the .env
# the service will read, then ENV_FILES[1:]) binds one of the probe's
# settings, under any name the settings reader takes for it, to a value
# holding a "$", a newline or a carriage return. The bindings are read whole,
# by the old checkout's own python-dotenv in its pixi environment (the
# environment the probe runs in), with dotenv_values(path, interpolate=False):
# a quoted value over several lines is one value, as the backend reads it.
# A name matches without regard to case, as the settings reader matches it.
# The names come from the old checkout's app/core/config.py, read as written
# with ast (not imported: importing builds Settings, which such a value can
# break before the check could name it), for each field PROBE_FIELDS lists,
# by the naming rule of that module: a field declared with
# validation_alias=_names("X") is read as NEW_PREFIX+X and OLD_PREFIX+X (the
# module's own constants, CAPTUA_ and DTK_), one with
# validation_alias=AliasChoices("A", "B") as A and B, one with no alias
# under its own name; a field it cannot find, or an alias in any other form,
# fails the check, and so does an environment that cannot run python-dotenv.
LITERAL_NAMES_PY='
import ast, re, sys
cfg, env, fields = sys.argv[1], sys.argv[2], [p.split(":", 1)[1] for p in sys.argv[3].split()]
def fail(msg):
    sys.exit("the names the old checkout%ss backend reads cannot be read from %s: %s" % (chr(39), cfg, msg))
try:
    tree = ast.parse(open(cfg, encoding="utf-8").read())
except (OSError, SyntaxError) as e:
    fail(e)
consts, env_files, klass = {}, None, None
for node in tree.body:
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        name = node.targets[0].id
        if name in ("NEW_PREFIX", "OLD_PREFIX", "ENV_FILES"):
            try:
                consts[name] = ast.literal_eval(node.value)
            except ValueError:
                fail("%s is not a literal" % name)
    elif isinstance(node, ast.ClassDef) and node.name == "Settings":
        klass = node
env_files = consts.get("ENV_FILES")
if not isinstance(env_files, (tuple, list)) or not all(isinstance(x, str) for x in env_files):
    fail("no ENV_FILES of literal paths")
if klass is None:
    fail("no class Settings")
decl = {}
for node in klass.body:
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        decl[node.target.id] = node.value
    elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        decl[node.targets[0].id] = node.value
names = []
for field in fields:
    if field not in decl:
        fail("no field %s in Settings" % field)
    value, alias = decl[field], None
    if isinstance(value, ast.Call):
        for kw in value.keywords:
            if kw.arg in ("validation_alias", "alias"):
                alias = kw.value
    if alias is None:
        names.append(field)
    elif isinstance(alias, ast.Call) and isinstance(alias.func, ast.Name) and alias.func.id == "_names" \
            and len(alias.args) == 1 and isinstance(alias.args[0], ast.Constant) and isinstance(alias.args[0].value, str):
        if not isinstance(consts.get("NEW_PREFIX"), str) or not isinstance(consts.get("OLD_PREFIX"), str):
            fail("_names without literal NEW_PREFIX and OLD_PREFIX")
        names += [consts["NEW_PREFIX"] + alias.args[0].value, consts["OLD_PREFIX"] + alias.args[0].value]
    elif isinstance(alias, ast.Call) and isinstance(alias.func, ast.Name) and alias.func.id == "AliasChoices" \
            and alias.args and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in alias.args):
        names += [a.value for a in alias.args]
    elif isinstance(alias, ast.Constant) and isinstance(alias.value, str):
        names.append(alias.value)
    else:
        fail("the alias of %s is in a form this check does not read" % field)
import json
print(json.dumps({"names": names, "files": [env] + list(env_files[1:])}))
'
LITERAL_VALUES_PY='
import json, sys
from dotenv import dotenv_values
spec = json.loads(sys.argv[1])
names = {n.lower() for n in spec["names"]}
for f in spec["files"]:
    try:
        open(f, "rb").close()
    except OSError:
        continue
    for key, value in dotenv_values(f, interpolate=False).items():
        if key.lower() in names and value is not None and ("$" in value or "\n" in value or "\r" in value):
            sys.exit("%s in %s is bound to %r, which holds a $, a newline or a carriage return: the settings the old version runs with must be literal values on one line" % (key, f, value))
'
db_literal_check() {
    local c="$1" env="$2" spec py out
    spec="$(python3 -c "$LITERAL_NAMES_PY" "$c/backend/app/core/config.py" "$env" "$PROBE_FIELDS" 2>&1)" \
        || { echo "$spec"; return 1; }
    py="$c/backend/.pixi/envs/default/bin/python"
    if [ ! -x "$py" ]; then
        echo "the old checkout's environment has no python ($py) to read its env files with"
        return 1
    fi
    # The paths go to sh as arguments, never to env (see settings_json).
    # The old checkout's Python writes no bytecode here: -B and PYTHONDONTWRITEBYTECODE=1.
    if ! out="$( run_as_user env -i HOME="$DTK_USER_HOME" PYTHONDONTWRITEBYTECODE=1 \
            PATH="$DTK_USER_HOME/.pixi/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
            /bin/sh -c 'cd "$1" && exec "$2" -B -c "$3" "$4"' sh "$c/backend" "$py" "$LITERAL_VALUES_PY" "$spec" 2>&1 )"; then
        echo "$(printf '%s' "$out" | tail -n 1)"
        return 1
    fi
}

# stem_settings <checkout> <env file>: PROJECTS_ROOT and CAPTUA_DATA_DIR, for
# the stem guard, as that checkout's backend resolves them; non-zero when
# they cannot be read.
stem_settings() {
    local out
    out="$(settings_json "$1" "$2")" || return 1
    PROJECTS_ROOT="$(printf '%s' "$out" | python3 -c 'import json, sys; print(json.load(sys.stdin).get("projects_root") or "")')" || return 1
    CAPTUA_DATA_DIR="$(printf '%s' "$out" | python3 -c 'import json, sys; print(json.load(sys.stdin).get("data_dir") or "/var/lib/dtk")')" || return 1
    unset DTK_DATA_DIR
}
use_recorded_db() {
    DATABASE_NAME="$A_DBNAME"; DATABASE_USER="$A_DBUSER"
}
# db_published_port <checkout> <env file>: the host port that checkout's
# Compose configuration, with that .env, publishes for the db container's
# 5432 on the loopback address; empty when it cannot be read.
db_published_port() {
    docker compose -f "$1/docker-compose.yml" -f "$1/docker-compose.pi.yml" --env-file "$2" \
            config --format json 2>/dev/null | python3 -c '
import json, sys
try:
    ports = json.load(sys.stdin)["services"]["db"].get("ports") or []
except Exception:
    sys.exit(0)
for p in ports:
    if isinstance(p, dict) and str(p.get("target")) == "5432" and p.get("host_ip", "") in ("127.0.0.1", "", "0.0.0.0") \
            and str(p.get("published", "")).isdigit():
        print(p["published"])
        break' 2>/dev/null || true
}
# db_env_check <what>: the old checkout's backend, with the .env now at the
# root, resolves the recorded database, and the old checkout's Compose
# configuration publishes the recorded port; non-zero, with a message,
# otherwise.
db_env_check() {
    local now old pub lit
    old="$(old_dir)"
    if ! lit="$(db_literal_check "$old" "$A_ROOT/.env" 2>&1)"; then
        echo "✗ $lit. Not $1."
        return 1
    fi
    now="$(db_resolve "$old" "$A_ROOT/.env" 2>&1)" || true
    if [ "$now" != "$A_DBNAME $A_DBUSER $A_DBHOST $A_DBPORT" ]; then
        echo "✗ The old checkout's backend, with the .env at $A_ROOT, resolves the database,"
        echo "  user, host and port '$now'; the rollback restores and checks"
        echo "  '$A_DBNAME $A_DBUSER $A_DBHOST $A_DBPORT'. Not $1 on another database."
        return 1
    fi
    pub="$(db_published_port "$old" "$A_ROOT/.env")"
    if [ "$pub" != "$A_DBPORT" ]; then
        echo "✗ The old checkout's Compose configuration publishes the db container on"
        echo "  ${pub:-a port that cannot be read}, not on $A_DBPORT, the port the backend uses. Not $1."
        return 1
    fi
}


# The crossing record's parser, as the crossed install reads the record.
# ---- verbatim from scripts/update.sh:757-814 (this release) ----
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
# ---- end of the verbatim copy ----
