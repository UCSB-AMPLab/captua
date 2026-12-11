#!/bin/bash
# The rename record and the work both directions of the move between the
# dtk names and the captua names share: update.sh's rename phase moves a
# unit to the captua names, and rollback-update.sh moves it back. Sourced,
# never run, after scripts/captua-names.sh; the sourcing script sets
# PROJECT_ROOT, COMPOSE, DATABASE_NAME, DATABASE_USER and RENAME_KILL_AT. The
# durable writes both scripts use (state_write and the others) are defined
# here, below the record's description.
#
# The record. One file, RENAME_RECORD, beside the directories the phase
# renames and never inside one of them, so that it is at the same path
# before, during and after the phase, whichever row a run stopped at. It is
# root's, 0600, written durably (state_write: a temporary file, fsync,
# rename, then the directory and the one above it fsynced). Its lines:
#   captua-rename 1
#   from <commit>        the version that ran before the phase
#   role <name>          the database's bootstrap role before the phase
#   origin <url>         the checkout's origin before the phase
#   enabled <units>      the old units that were enabled, comma-separated
#   active <units>       the old units that were active
#   file <path>          one line per old file or unit present before the phase
#   row <row> <state>    one line per row, in order: pending, started or done
#   install <step>       after the phase: installing, migrating, starting, done
#   dump <path>          at migrating: the dump taken with the backend stopped
#   envkb <KB>           the pixi environment's size before it was removed
#   envpth yes|no        whether it held system-packages.pth
#   envgphoto2 source|wheel|none
#                        its python-gphoto2: built from source (its WHEEL's
#                        Tag is a plain linux_ tag), the lock's wheel, or none
#   safedir root=0|1,owner=0|1
#                        which git configurations trusted the old checkout
#   paths <table>.<column>=<count>|skipped,...
#                        the stored paths the paths row rewrites, counted
#                        before its transaction (skipped: no such table)
#   memo removed         the paths row removed the backend's missing-records
#                        memo, which named manifests under the old directory
#   back <row> <state>   one line per reverse row (RENAME_BACK_ROWS), in
#                        order: pending, started or done; all of them, once
#                        the rollback has begun
#   backpaths <table>.<column>=<count>|skipped,...
#                        the stored paths the reverse paths row rewrites,
#                        counted before its transaction
#   backmemo removed     the reverse paths row removed the missing-records
#                        memo, which named manifests under the new directory
# The first write happens before the phase changes anything; every row is
# marked started before its work and done after it, so a power cut or a
# failure resumes at the first row not done, and a rollback reads which rows
# were done and what each found. A row that is not marked started, and finds
# both its old and its new names (or neither, where one is required),
# refuses, naming the row, and nothing further is changed; a row marked
# started finishes what it began.
#
# The way back. rollback-update.sh takes a unit from the captua names back
# to the dtk names through the reverse rows, in RENAME_BACK_ROWS's order,
# recorded on the same record's back lines with the same three states and
# the same rule for a row found mixed. A reverse row whose forward row is
# pending has nothing to reverse and is recorded done without work. The
# forward lines are kept as the phase left them; the reverse rows read them.
# The order is the forward one reversed, but for two moves: docker before
# state (the captua project's containers bind /var/lib/captua), and
# environment, systemd and files after checkout, which rollback-update.sh
# follows with the checkout of the version before, whose lockfile and
# install-system-helper.sh those rows use.
#   finish    captua disabled.
#   origin    the checkout's origin back to the record's origin line, when
#             the phase set it.
#   boot, kiosk
#             the boot toggle and the kiosk's login block back.
#   paths     the prefix /var/lib/captua/ replaced by /var/lib/dtk/ in the
#             four columns, in one transaction, as the role captua, and in
#             storage-override.json's projects_root; every value with the
#             new prefix, whether the phase rewrote it or this release's
#             backend wrote it.
#   database  the bootstrap role renamed back to the record's role line by
#             the temporary superuser's route, then DATABASE_USER in .env.
#   settings  the CAPTUA_ keys in .env and offsite.env back to DTK_, and the
#             new paths in their values back to the old ones.
#   volatile  the update page's files in /run under the new names removed.
#   docker    the captua project's containers removed.
#   state     /var/lib/captua, /var/log/captua and /etc/captua renamed back.
#             The record does not move.
#   checkout  /home/pi/captua renamed back, with git's safe.directory.
#   environment
#             the pixi environment installed again from the lockfile of the
#             version before, with the camera link and the gphoto2 build the
#             record's envpth and envgphoto2 lines name.
#   systemd, files
#             the units and installed files copied back under their old
#             names, the names in them mapped back; the new ones removed.
#   service   the old units enabled as the record's enabled line says.
#
# The names, units and checks both directions read, the rows' work and the
# reverse rows are in captua-rename-rows.sh, loaded with `.` at the end of
# this file from SCRIPT_DIR, the sourcing script's directory, which holds
# both files.
#
# Version: 0.4.0

# The durable writes, shared by update.sh and rollback-update.sh (which runs
# from a copy of itself, beside which this file is kept). Each one leaves,
# after a power cut, either the old file or the new one, on disk, before the
# step it guards begins:
#   state_write <mode> <path> <content>
#               a fresh temporary file, <path>.tmp, created exclusively
#               with <mode>, written, fsynced, renamed over <path>; then
#               the directory, and the directory above it, fsynced.
#   state_remove <path>
#               <path> unlinked (absent is fine), then the directories
#               fsynced.
#   state_sync <path>
#               a file written some other way fsynced, with its directories.
#   state_publish <from> <to>
#               <from> fsynced and renamed to <to> in the same directory,
#               then the directories fsynced: how a verified dump becomes
#               selectable (update.sh's take_dump).
# Non-zero on any failure.
# (Test only: with CAPTUA_TEST_DURABLE_LOG or DTK_TEST_DURABLE_LOG set, each
# call appends "durable <write|remove|sync|publish> <path>" to that file once
# its fsyncs are done, so the suites can check the order against the steps;
# CAPTUA_TEST_FSYNC_FAIL, in the code, fails one at its directory fsync.)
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

RENAME_RECORD="/var/lib/captua-rename"
RENAME_ROWS="service docker checkout environment state volatile settings database paths systemd files kiosk boot origin finish"
RENAME_BACK_ROWS="finish origin boot kiosk paths database settings volatile docker state checkout environment systemd files service"
RENAME_TMP_ROLE="captua_rename_tmp"
RENAME_AT=""
RENAME_FROM=""
RENAME_ROLE=""
RENAME_ORIGIN_OLD=""
RENAME_ENABLED=""
RENAME_ACTIVE=""
RENAME_FILES=""
RENAME_INSTALL=""
RENAME_DUMP=""
# What the pixi environment held before the environment row removes it, and
# which git configurations trusted the checkout's old path, recorded before
# the rows change them (see the record's lines above).
RENAME_ENV_KB=""
RENAME_ENV_PTH=""
RENAME_ENV_GPHOTO2=""
RENAME_SAFEDIR=""
RENAME_PATHS=""
RENAME_MEMO=""
RENAME_BACK_PATHS=""
RENAME_BACK_MEMO=""

# names_of <kind>: "<old>|<new>" for each name of that kind; absolute paths
# only with --abs.
names_of() {
    local entry rest
    for entry in "${CAPTUA_NAMES[@]}"; do
        [ "${entry%%|*}" = "$1" ] || continue
        rest="${entry#*|}"
        if [ "${2:-}" = --abs ]; then
            case "$rest" in /*) ;; *) continue ;; esac
        fi
        printf '%s\n' "$rest"
    done
}

# rename_path_map: the path names.
rename_path_map() {
    names_of path
}

# rename_new_path <path>: <path> with an old directory prefix (a path name)
# replaced by its new one; unchanged when it has none.
rename_new_path() {
    local pair o n
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        case "$1" in
            "$o") printf '%s' "$n"; return 0 ;;
            "$o"/*) printf '%s' "$n${1#"$o"}"; return 0 ;;
        esac
    done < <(rename_path_map)
    printf '%s' "$1"
}

rename_absent() { [ ! -e "$1" ] && [ ! -L "$1" ]; }

# rename_old_path <path>: <path> with a new directory prefix replaced by its
# old one; unchanged when it has none.
rename_old_path() {
    local pair o n
    while IFS= read -r pair; do
        o="${pair%%|*}"; n="${pair#*|}"
        case "$1" in
            "$n") printf '%s' "$o"; return 0 ;;
            "$n"/*) printf '%s' "$o${1#"$n"}"; return 0 ;;
        esac
    done < <(rename_path_map)
    printf '%s' "$1"
}

rename_present() { [ -e "$1" ] || [ -L "$1" ]; }

# RENAME_PY: the phase's file work, each durable.
#   rename <old> <new>        os.rename on one filesystem, then both
#                             directories fsynced; refused across two.
#   samefs <old> <new>        0 when <old> and <new>'s directory share one.
#   copymap <old> <new>       <new> written with <old>'s text through the
#                             map on stdin ("old|new" lines), <old>'s mode
#                             and owner; a directory copied file by file.
#   install <src> <new> <mode> <checkout> <template>
#                             <new> written from <src>, with the checkout's
#                             path in the templates (<template>) replaced by
#                             <checkout>, root's.
#   sub <file> <from> <to>    <from> replaced by <to> in <file>, in place,
#                             through a temporary file: its mode and owner kept.
#   env check|apply <file>... the DTK_ settings to CAPTUA_, and the paths
#                             in their values through the map on stdin;
#                             back-check|back-apply the CAPTUA_ ones to DTK_.
#   envset <file> <key> <value>  <key>'s value set.
RENAME_PY='
import os, re, shutil, stat, sys
def fsync_dir(p):
    fd = os.open(p, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
def write(path, data, mode, uid, gid):
    tmp = path + ".rename-tmp"
    if os.path.lexists(tmp):
        os.unlink(tmp)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        os.fchmod(fd, mode)
        try:
            os.fchown(fd, uid, gid)
        except PermissionError:
            pass
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.rename(tmp, path)
    fsync_dir(os.path.dirname(path) or ".")
def mapped(text, pairs):
    for old, new, whole in pairs:
        if whole:
            text = re.sub(re.escape(old) + r"(?![A-Za-z0-9_.-])", lambda m: new, text)
        else:
            text = text.replace(old, new)
    return text
def read_pairs():
    pairs = []
    for line in sys.stdin.read().splitlines():
        old, sep, rest = line.partition("|")
        new, _, flag = rest.partition("|")
        if sep and old:
            pairs.append((old, new, flag == "whole"))
    pairs.sort(key=lambda p: -len(p[0]))
    return pairs
op = sys.argv[1]
if op == "samefs":
    # Test only: CAPTUA_TEST_OTHER_FS=<path> reads <path> as on another filesystem.
    if os.environ.get("CAPTUA_TEST_OTHER_FS") and os.environ["CAPTUA_TEST_OTHER_FS"] == sys.argv[2]:
        sys.exit(1)
    a = os.lstat(sys.argv[2]).st_dev
    b = os.stat(os.path.dirname(sys.argv[3])).st_dev
    sys.exit(0 if a == b else 1)
elif op == "rename":
    old, new = sys.argv[2], sys.argv[3]
    if os.lstat(old).st_dev != os.stat(os.path.dirname(new)).st_dev:
        sys.exit("%s and %s are on different filesystems" % (old, os.path.dirname(new)))
    os.rename(old, new)
    fsync_dir(os.path.dirname(new))
    if os.path.dirname(old) != os.path.dirname(new):
        fsync_dir(os.path.dirname(old))
elif op == "copymap":
    old, new = sys.argv[2], sys.argv[3]
    pairs = read_pairs()
    def one(src, dst):
        st = os.lstat(src)
        if stat.S_ISLNK(st.st_mode):
            target = mapped(os.readlink(src), pairs)
            if os.path.lexists(dst):
                os.unlink(dst)
            os.symlink(target, dst)
            return
        with open(src, "rb") as f:
            data = f.read()
        try:
            data = mapped(data.decode("utf-8"), pairs).encode("utf-8")
        except UnicodeDecodeError:
            pass
        write(dst, data, stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid)
    if os.path.isdir(old) and not os.path.islink(old):
        st = os.stat(old)
        os.makedirs(new, exist_ok=True)
        os.chmod(new, stat.S_IMODE(st.st_mode))
        for name in sorted(os.listdir(old)):
            one(os.path.join(old, name), os.path.join(new, mapped(name, pairs)))
        fsync_dir(new)
    else:
        one(old, new)
elif op == "install":
    src, new, mode, checkout, template = sys.argv[2], sys.argv[3], int(sys.argv[4], 8), sys.argv[5], sys.argv[6]
    with open(src, encoding="utf-8") as f:
        text = f.read().replace(template, checkout)
    os.makedirs(os.path.dirname(new), exist_ok=True)
    write(new, text.encode("utf-8"), mode, 0, 0)
elif op == "sub":
    path, frm, to = sys.argv[2], sys.argv[3], sys.argv[4]
    st = os.stat(path)
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if frm in text:
        write(path, text.replace(frm, to).encode("utf-8"), stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid)
elif op == "datadir":
    # Every line that is not a comment and holds the text DATA_DIR must be
    # one of the accepted forms, character for character; any other is
    # printed as "<file>, line <n>". A file that cannot be read exits 2.
    forms = set()
    for d in (sys.argv[2], sys.argv[3]):
        for v in (d, d + "/"):
            for q in ("", chr(39), chr(34)):
                for key in ("CAPTUA_DATA_DIR", "DTK_DATA_DIR"):
                    for ex in ("", "export "):
                        forms.add(ex + key + "=" + q + v + q)
    for path in sys.argv[4:]:
        # Skipped only when it is verifiably absent (no such file, or a
        # parent that is not a directory); any other error from lstat is a
        # failure. Test only: CAPTUA_TEST_LSTAT_EIO=<path> makes lstat of
        # <path> raise EIO.
        try:
            if os.environ.get("CAPTUA_TEST_LSTAT_EIO") == path:
                raise OSError(5, "Input/output error", path)
            os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            sys.stderr.write("%s could not be read (%s)\n" % (path, e.strerror or e.__class__.__name__))
            sys.exit(2)
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except (OSError, UnicodeError) as e:
            sys.stderr.write("%s could not be read (%s)\n" % (path, e.__class__.__name__))
            sys.exit(2)
        for n, line in enumerate(text.split("\n"), 1):
            if line.lstrip().startswith("#") or "DATA_DIR" not in line:
                continue
            if line not in forms:
                print("%s, line %d" % (path, n))
elif op == "jsonprefix":
    # The <key> of <file>, a path, with the directory prefix <old> replaced by <new>
    # (exactly <old>, or <old>/...); written as the backend writes it, mode
    # and owner kept.
    import json
    path, key, old, new = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
    st = os.stat(path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    v = data.get(key)
    if isinstance(v, str) and (v == old or v.startswith(old + "/")):
        data[key] = new + v[len(old):]
        write(path, json.dumps(data, indent=2).encode("utf-8"), stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid)
elif op in ("env", "envset"):
    LINE = re.compile(r"^(\s*(?:export\s+)?)([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
    if op == "envset":
        path, key, value = sys.argv[2], sys.argv[3], sys.argv[4]
        st = os.stat(path)
        out, seen = [], False
        for line in open(path, encoding="utf-8").read().split("\n"):
            m = LINE.match(line)
            if m and m.group(2) == key:
                line = "%s%s=%s" % (m.group(1), key, value)
                seen = True
            out.append(line)
        if not seen:
            if out and out[-1] == "":
                out[-1:] = ["%s=%s" % (key, value), ""]
            else:
                out.append("%s=%s" % (key, value))
        write(path, "\n".join(out).encode("utf-8"), stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid)
        sys.exit(0)
    mode, files = sys.argv[2], sys.argv[3:]
    # check|apply: DTK_ keys to CAPTUA_; back-check|back-apply: the reverse.
    src, dst = "DTK_", "CAPTUA_"
    if mode.startswith("back-"):
        mode, src, dst = mode[5:], "CAPTUA_", "DTK_"
    prefixes = read_pairs()
    def value_of(v):
        for old, new, _ in prefixes:
            v = re.sub(re.escape(old) + r"(?=$|[/\"\x27\s:])", new, v)
        return v
    # The value a shell gives the line: the text inside one pair of matching
    # quotes, or a bare word. Anything else is not read here (None).
    BARE = re.compile(r"[^\s\x27\"#$\\`;&|<>()]*\Z")
    def effective(v):
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\x27\"" and v[0] not in v[1:-1] \
                and (v[0] == "\x27" or not re.search(r"[$`\\]", v[1:-1])):
            return v[1:-1]
        if BARE.match(v):
            return v
        return None
    conflicts, todo, plans = [], False, []
    for path in files:
        if not os.path.exists(path):
            continue
        lines = open(path, encoding="utf-8").read().split("\n")
        keys = {}
        for line in lines:
            m = LINE.match(line)
            if m:
                keys.setdefault(m.group(2), effective(value_of(m.group(3))))
        out = []
        for line in lines:
            m = LINE.match(line)
            if not m:
                out.append(line)
                continue
            lead, key, value = m.groups()
            new_value = value_of(value)
            if key.startswith(src):
                todo = True
                new_key = dst + key[len(src):]
                if new_key in keys:
                    mine = effective(new_value)
                    if mine is None or keys[new_key] is None or keys[new_key] != mine:
                        conflicts.append("%s (in %s: %s and %s differ)" % (new_key, path, key, new_key))
                    continue
                out.append("%s%s=%s" % (lead, new_key, new_value))
                continue
            if new_value != value:
                todo = True
            out.append("%s%s=%s" % (lead, key, new_value))
        plans.append((path, "\n".join(out)))
    if conflicts:
        print("; ".join(conflicts))
        sys.exit(3)
    if mode == "check":
        print("todo" if todo else "done")
        sys.exit(0)
    for path, text in plans:
        st = os.stat(path)
        write(path, text.encode("utf-8"), stat.S_IMODE(st.st_mode), st.st_uid, st.st_gid)
else:
    sys.exit("unknown operation " + op)
'
rename_py() { python3 -c "$RENAME_PY" "$@"; }

# rename_record_ok: the record is a regular file (lstat: not a symlink) of
# this user, mode 0600.
rename_record_ok() {
    python3 -c '
import os, stat, sys
st = os.lstat(sys.argv[1])
sys.exit(0 if stat.S_ISREG(st.st_mode) and st.st_uid == os.geteuid() and stat.S_IMODE(st.st_mode) == 0o600 else 1)' "$RENAME_RECORD" 2>/dev/null
}
rename_row_state() {
    local v="RENAME_ROW_$1"
    printf '%s' "${!v:-pending}"
}
rename_back_row() {
    local v="RENAME_BACK_$1"
    printf '%s' "${!v:-pending}"
}
# rename_read: the record, which exists, read into the RENAME_ variables;
# non-zero, with the reason printed, when it is not one this script reads.
rename_read() {
    local key rest
    if ! rename_record_ok || [ "$(head -n 1 "$RENAME_RECORD" 2>/dev/null)" != "captua-rename 1" ]; then
        echo "✗ $RENAME_RECORD, the record of the move to the captua names, is not one"
        echo "  this script reads (a regular file of this user, mode 0600, whose first"
        echo "  line is 'captua-rename 1'). Nothing has been changed. See:"
        echo "      sudo cat $RENAME_RECORD"
        return 1
    fi
    RENAME_FILES=""
    while IFS=' ' read -r key rest; do
        case "$key" in
            from) RENAME_FROM="$rest" ;;
            role) RENAME_ROLE="$rest" ;;
            origin) RENAME_ORIGIN_OLD="$rest" ;;
            enabled) RENAME_ENABLED="$rest" ;;
            active) RENAME_ACTIVE="$rest" ;;
            file) RENAME_FILES="$RENAME_FILES$rest"$'\n' ;;
            row)
                case " $RENAME_ROWS " in *" ${rest%% *} "*) ;; *) continue ;; esac
                printf -v "RENAME_ROW_${rest%% *}" '%s' "${rest#* }" ;;
            back)
                case " $RENAME_BACK_ROWS " in *" ${rest%% *} "*) ;; *) continue ;; esac
                printf -v "RENAME_BACK_${rest%% *}" '%s' "${rest#* }" ;;
            install) RENAME_INSTALL="$rest" ;;
            dump) RENAME_DUMP="$rest" ;;
            envkb) RENAME_ENV_KB="$rest" ;;
            envpth) RENAME_ENV_PTH="$rest" ;;
            envgphoto2) RENAME_ENV_GPHOTO2="$rest" ;;
            safedir) RENAME_SAFEDIR="$rest" ;;
            paths) RENAME_PATHS="$rest" ;;
            memo) RENAME_MEMO="$rest" ;;
            backpaths) RENAME_BACK_PATHS="$rest" ;;
            backmemo) RENAME_BACK_MEMO="$rest" ;;
        esac
    done < <(tail -n +2 "$RENAME_RECORD")
}
# rename_back_begun: a reverse row is not pending.
rename_back_begun() {
    local row
    for row in $RENAME_BACK_ROWS; do
        [ "$(rename_back_row "$row")" = pending ] || return 0
    done
    return 1
}

rename_render() {
    local row f
    echo "captua-rename 1"
    echo "from ${RENAME_FROM:--}"
    echo "role ${RENAME_ROLE:--}"
    echo "origin ${RENAME_ORIGIN_OLD:--}"
    echo "enabled ${RENAME_ENABLED:--}"
    echo "active ${RENAME_ACTIVE:--}"
    printf '%s' "$RENAME_FILES" | while IFS= read -r f; do
        [ -z "$f" ] || echo "file $f"
    done
    for row in $RENAME_ROWS; do
        echo "row $row $(rename_row_state "$row")"
    done
    [ -z "$RENAME_INSTALL" ] || echo "install $RENAME_INSTALL"
    [ -z "$RENAME_DUMP" ] || echo "dump $RENAME_DUMP"
    [ -z "$RENAME_ENV_KB" ] || echo "envkb $RENAME_ENV_KB"
    [ -z "$RENAME_ENV_PTH" ] || echo "envpth $RENAME_ENV_PTH"
    [ -z "$RENAME_ENV_GPHOTO2" ] || echo "envgphoto2 $RENAME_ENV_GPHOTO2"
    [ -z "$RENAME_SAFEDIR" ] || echo "safedir $RENAME_SAFEDIR"
    [ -z "$RENAME_PATHS" ] || echo "paths $RENAME_PATHS"
    [ -z "$RENAME_MEMO" ] || echo "memo $RENAME_MEMO"
    if rename_back_begun; then
        for row in $RENAME_BACK_ROWS; do
            echo "back $row $(rename_back_row "$row")"
        done
    fi
    [ -z "$RENAME_BACK_PATHS" ] || echo "backpaths $RENAME_BACK_PATHS"
    [ -z "$RENAME_BACK_MEMO" ] || echo "backmemo $RENAME_BACK_MEMO"
}

# rename_write: the record as the variables say, durably. Non-zero on
# failure; every caller stops there.
rename_write() {
    if ! state_write 600 "$RENAME_RECORD" "$(rename_render)"$'\n'; then
        echo "✗ Could not write $RENAME_RECORD, the record of the move to the captua names."
        return 1
    fi
    if rename_past_service; then RENAME_CHANGED=1; fi
}

# rename_past_service: a row after the service row has begun. Until then
# (the service row stops and disables the old units, and starting them again
# undoes it) a failure goes the way an update that changed nothing goes; from
# the docker row on, the version before cannot run again without the rows
# reversed, and a failure is the rename recovery's (renamed_on_exit).
rename_past_service() {
    local row
    for row in $RENAME_ROWS; do
        [ "$row" != service ] || continue
        [ "$(rename_row_state "$row")" = pending ] || return 0
    done
    [ -n "$RENAME_INSTALL" ]
}

rename_set_row() {
    local was
    was="$(rename_row_state "$1")"
    printf -v "RENAME_ROW_$1" '%s' "$2"
    if ! rename_write; then
        # Not on record: the run's recovery is decided by what it had written.
        printf -v "RENAME_ROW_$1" '%s' "$was"
        return 1
    fi
}
rename_set_back() {
    local was
    was="$(rename_back_row "$1")"
    printf -v "RENAME_BACK_$1" '%s' "$2"
    if ! rename_write; then
        printf -v "RENAME_BACK_$1" '%s' "$was"
        return 1
    fi
}

# rename_set_install <step> [dump]: the install's step after the phase.
rename_set_install() {
    RENAME_INSTALL="$1"
    [ -z "${2:-}" ] || RENAME_DUMP="$2"
    rename_write
}

rename_kill_point() {
    if [ "$RENAME_KILL_AT" = "$1" ]; then
        kill -KILL $$
    fi
}

# ── Detection: each prints done, todo, or "mixed: <why>". ──────────────────
# rename_pair_state <old> <new> <required> <started>: one name.
rename_pair_state() {
    if rename_present "$1" && rename_present "$2"; then
        if [ "$4" = started ]; then echo todo; else echo "mixed: both $1 and $2 exist"; fi
    elif rename_present "$1"; then
        echo todo
    elif rename_present "$2"; then
        echo done
    elif [ "$3" = required ]; then
        echo "mixed: neither $1 nor $2 exists"
    else
        echo done
    fi
}

# rename_pairs_state <started> <required-old>...: the state of every pair on
# stdin ("old|new"), the worst one.
rename_pairs_state() {
    local started="$1" pair st req out=done
    shift
    while IFS= read -r pair; do
        [ -n "$pair" ] || continue
        req=optional
        case " $* " in *" ${pair%%|*} "*) req=required ;; esac
        st="$(rename_pair_state "${pair%%|*}" "${pair#*|}" "$req" "$started")"
        case "$st" in
            mixed:*) echo "$st"; return 0 ;;
            todo) out=todo ;;
        esac
    done
    echo "$out"
}

rename_state_pairs() {
    names_of path | while IFS= read -r pair; do
        case "${pair%%|*}" in
            "$(captua_name_old /var/lib/captua)"|"$(captua_name_old /var/log/captua)"|"$(captua_name_old /etc/captua)") printf '%s\n' "$pair" ;;
        esac
    done
}

rename_docker() {
    # "old-project new-project old-image new-image"
    local p i
    p="$(names_of docker | sed -n 's/^name: \([^|]*\)|name: \(.*\)$/\1 \2/p' | head -n 1)"
    i="$(names_of docker | grep -v '^name: ' | head -n 1)"
    printf '%s %s %s\n' "$p" "${i%%|*}" "${i#*|}"
}

rename_psql() {   # rename_psql <user> <sql>
    $COMPOSE exec -T db psql -v ON_ERROR_STOP=1 -U "$1" -d "$DATABASE_NAME" -Atc "$2"
}

rename_oid10() {   # prints "<user it answered as> <bootstrap role>"
    local u r
    for u in "$@"; do
        [ -n "$u" ] && [ "$u" != - ] || continue
        if r="$(rename_psql "$u" 'SELECT rolname FROM pg_authid WHERE oid = 10' 2>/dev/null)" && [ -n "$r" ]; then
            printf '%s %s\n' "$u" "$r"
            return 0
        fi
    done
    return 1
}

# rename_sql_quote <text>: <text> as an SQL string literal.
rename_sql_quote() {
    printf "'%s'" "$(printf '%s' "$1" | sed "s/'/''/g")"
}

# rename_paths_sql update|count <old prefix> <new prefix> <table>...: the
# paths row's SQL, for the tables the unit's schema has (record_images,
# colour_card_shots). A value matches only when it begins with exactly <old
# prefix>, compared as text with left(), never LIKE, whose % and _ are
# wildcards; NULL never matches. update replaces that prefix, one statement
# per column, in one transaction, printing "<table>.<column>=<rows>" for
# each; run twice, the second run changes nothing. count prints the number
# of values that begin with <old prefix>, in every column together. overflow
# prints "<table>.<column>=<rows>" for the values that begin with <old
# prefix> and would pass their column's length limit once rewritten.
rename_paths_sql() {
    local mode="$1" from="$2" to="$3" old new t c cols
    old="$(rename_sql_quote "$from")"; new="$(rename_sql_quote "$to")"
    shift 3
    echo "-- captua-rename paths $mode"
    [ "$mode" != update ] || echo "BEGIN;"
    [ "$mode" != count ] || printf 'SELECT 0'
    for t in "$@"; do
        case "$t" in
            record_images) cols="file_path thumbnail_path" ;;
            colour_card_shots) cols="file_path preview_path" ;;
            *) continue ;;
        esac
        for c in $cols; do
            if [ "$mode" = update ]; then
                echo "-- column $t $c $from $to"
                echo "WITH c AS (UPDATE $t SET $c = $new || substr($c, length($old) + 1) WHERE left($c, length($old)) = $old RETURNING 1) SELECT '$t.$c=' || count(*) FROM c;"
            elif [ "$mode" = overflow ]; then
                echo "-- column $t $c $from $to"
                echo "SELECT '$t.$c=' || count(*) FROM $t WHERE left($c, length($old)) = $old AND length($c) - length($old) + length($new) > coalesce((SELECT character_maximum_length FROM information_schema.columns WHERE table_schema = 'public' AND table_name = '$t' AND column_name = '$c'), 2147483647);"
            else
                printf ' + (SELECT count(*) FROM %s WHERE left(%s, length(%s)) = %s)' "$t" "$c" "$old" "$old"
            fi
        done
    done
    case "$mode" in
        update) echo "COMMIT;" ;;
        count) echo ";" ;;
    esac
}

# rename_db_psql old|new: psql in the database container, SQL on stdin. old:
# the container of the old compose project, as the role this run read from
# .env; new: the captua project's, as DATABASE_USER.
# rename_old_db: the running container of the old project's db, from the
# listing alone, before any query: printed when there is one; status 3 when
# the listing answered and lists none, 4 when the listing failed.
rename_old_db() {
    local cid old_p
    read -r old_p _ < <(rename_docker)
    cid="$(docker ps -q --filter "label=com.docker.compose.project=$old_p" --filter "label=com.docker.compose.service=db" 2>/dev/null)" || return 4
    cid="${cid%%$'\n'*}"
    [ -n "$cid" ] || return 3
    printf '%s' "$cid"
}

RENAME_OLD_DB=""

rename_db_psql() {
    if [ "$1" = old ]; then
        [ -n "$RENAME_OLD_DB" ] || return 2
        docker exec -i "$RENAME_OLD_DB" psql -v ON_ERROR_STOP=1 -qAt -U "$DATABASE_USER" -d "$DATABASE_NAME"
    else
        $COMPOSE exec -T db psql -v ON_ERROR_STOP=1 -qAt -U "$DATABASE_USER" -d "$DATABASE_NAME"
    fi
}

# rename_paths_tables old|new: the tables of the paths row that the schema has.
rename_paths_tables() {
    local out
    out="$(echo "SELECT to_regclass('public.record_images') IS NOT NULL, to_regclass('public.colour_card_shots') IS NOT NULL;" \
        | rename_db_psql "$1")" || return $?
    case "$out" in t\|*) printf 'record_images ' ;; esac
    case "$out" in *\|t) printf 'colour_card_shots' ;; esac
    echo
}

# rename_checkout_paths_count before|row [<prefix>]: the stored values under
# the old checkout path (or <prefix>). before: from the old stack's database,
# when it runs (exit 3 when it does not); row: from the captua project's.
rename_checkout_paths_count() {
    local side=old tables rc prefix="${2:-$(captua_name_old /home/pi/captua)/}"
    [ "$1" = before ] || side=new
    if [ "$side" = old ]; then
        [ "$(rename_row_state database)" != done ] || return 3
        rc=0; RENAME_OLD_DB="$(rename_old_db)" || rc=$?
        [ "$rc" -eq 0 ] || return "$rc"
    fi
    tables="$(rename_paths_tables "$side")" || return 5
    # shellcheck disable=SC2086
    rename_paths_sql count "$prefix" - $tables | rename_db_psql "$side" || return 5
}

# rename_paths_overflow before|row [<from> <to>]: "<table>.<column>: <rows>"
# for each column holding values that would not fit once rewritten from the
# old data directory's prefix to the new one's (or <from> to <to>); exit
# statuses as rename_checkout_paths_count: 3 the database row done or no old
# database running (from the listing), 4 the listing failed, 5 a query
# failed.
rename_paths_overflow() {
    local side=old tables out rc from="${2:-$(captua_name_old /var/lib/captua)/}" to="${3:-/var/lib/captua/}"
    [ "$1" = before ] || side=new
    if [ "$side" = old ]; then
        [ "$(rename_row_state database)" != done ] || return 3
        rc=0; RENAME_OLD_DB="$(rename_old_db)" || rc=$?
        [ "$rc" -eq 0 ] || return "$rc"
    fi
    tables="$(rename_paths_tables "$side")" || return 5
    # shellcheck disable=SC2086
    out="$(rename_paths_sql overflow "$from" "$to" $tables | rename_db_psql "$side")" || return 5
    printf '%s\n' "$out" | awk -F= '$2 != "" && $2 != 0 { print $1 ": " $2 }'
}
# ── The rows both directions run. ──────────────────────────────────────────
# rename_forget_units <unit>...: units whose files the systemd row removed,
# cleared from systemd's memory once it has reloaded: the secrets oneshot's
# remaining state stopped (nothing of it runs), then any failed state reset.
# A failure leaves only a listing, and is ignored.
rename_forget_units() {
    local u
    for u in "$@"; do
        case "$u" in *-secrets.service) systemctl stop "$u" >/dev/null 2>&1 || true ;; esac
        systemctl reset-failed "$u" >/dev/null 2>&1 || true
    done
}
# shellcheck source=captua-rename-rows.sh
. "$SCRIPT_DIR/captua-rename-rows.sh"
