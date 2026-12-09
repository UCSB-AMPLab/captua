# rollback-across-merge-record.sh: part of rollback-across-merge.sh, which
# loads it with `.`; it is not run on its own. It holds this script's
# record (ACR_PY, acr_read, set_phase), the test failure points, refuse and
# across_cmd, the dump and database digests (DIGEST_PY, db_restore_check),
# where the two checkouts are (dirs_state), stop_and_guard, ways_out, the
# exit handler (on_exit), the crossing rule (rule_crossing) and what the
# done phase removes (finish_done, across_done_settle).
# rollback-across-merge.sh loads it before the first phase.
#
# Version: 0.5.0

# ---------------------------------------------------------------------------
# This script's record. A body is valid when its first line is exactly
# "captua-rollback-across-merge 1" and every other line is "<field>
# <value>", each of FIELDS exactly once and in that order, with at most one
# final newline:
#   step      stopping restoring exchanging reinstalling starting done
#   rule      crossing (the only rule this release has)
#   crossing  the crossing record's step at the first run
#   root      the checkout root's physical path; pre and post are
#             <root>.pre-merge and <root>.post-merge
#   rootid    the merged checkout's identity (UUID:inode:generation)
#   preid     the old checkout's identity
#   old       the old checkout's HEAD; merged, the merged checkout's
#   dump      the dump restored (absolute, bound to crossed-merge), or none
#   digest    the sha256 of the dump's SQL (dump_digest), or none with none
#   image     the old frontend image's id (sha256:<64 hex>)
#   flag      crossing (the crossing set the start flag) or rollback
#   dbname, dbuser, dbhost, dbport
#             the database the old version runs with, as the old checkout's
#             backend resolves it (db_resolve) with the merged checkout's
#             .env,
#             the one carry_env puts in place, read once, at the first run;
#             every restore, digest and resume uses them, and the .env at
#             the root is checked against them at every entry to restoring
#             and starting
#   envkeep   where carry_env keeps the old checkout's .env
#             (backups/env-before-rollback-<stamp>)
#   check <body>   0 when <body> is valid
#   fields <path>  <path>'s body, read and found valid, printed as it is
# ---------------------------------------------------------------------------
ACR_PY='
import re, sys
FIELDS = ["step", "rule", "crossing", "root", "rootid", "pre", "post", "preid",
          "old", "merged", "dump", "digest", "image", "flag",
          "dbname", "dbuser", "dbhost", "dbport", "envkeep"]
STEPS = {"stopping", "restoring", "exchanging", "reinstalling", "starting", "done"}
ID = re.compile(r"[^:\s]+:[0-9]+:[0-9]+\Z")
SHA = re.compile(r"[0-9a-f]{40,64}\Z")
def parse(text):
    if text.endswith("\n"):
        text = text[:-1]
    lines = text.split("\n")
    if lines[0] != "captua-rollback-across-merge 1":
        raise ValueError("its first line is not captua-rollback-across-merge 1")
    if len(lines) != len(FIELDS) + 1:
        raise ValueError("it has %d fields, not %d" % (len(lines) - 1, len(FIELDS)))
    v = {}
    for key, line in zip(FIELDS, lines[1:]):
        k, sep, value = line.partition(" ")
        if k != key or not sep or not value or "\r" in value or " " in value:
            raise ValueError("the line %r is not the field %s with a value" % (line, key))
        v[key] = value
    if v["step"] not in STEPS:
        raise ValueError("the step %r is not one this script knows" % v["step"])
    if v["rule"] != "crossing":
        raise ValueError("its rule is not crossing")
    if v["crossing"] not in ("crossed", "installing", "migrating", "starting"):
        raise ValueError("its crossing step is not one this script runs on")
    if not v["root"].startswith("/") or v["pre"] != v["root"] + ".pre-merge" or v["post"] != v["root"] + ".post-merge":
        raise ValueError("its pre or post path is not the root'"'"'s")
    if not ID.match(v["rootid"]) or not ID.match(v["preid"]):
        raise ValueError("an identity is not a UUID:inode:generation")
    if not SHA.match(v["old"]) or not SHA.match(v["merged"]):
        raise ValueError("a commit is not a full id")
    if (v["dump"] == "none") != (v["digest"] == "none"):
        raise ValueError("its dump and digest do not go together")
    if v["dump"] != "none" and (not v["dump"].startswith("/") or not re.fullmatch(r"[0-9a-f]{64}", v["digest"])):
        raise ValueError("its dump is not an absolute path with a sha256 digest")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", v["image"]):
        raise ValueError("its image is not a full image id")
    if v["flag"] not in ("crossing", "rollback"):
        raise ValueError("its flag is not crossing or rollback")
    if v["dbhost"] not in ("localhost", "127.0.0.1"):
        raise ValueError("its database host is not local")
    if not re.fullmatch(r"[0-9]{1,5}", v["dbport"]):
        raise ValueError("its database port is not a number")
    if not v["envkeep"].startswith("/") or not re.fullmatch(r"env-before-rollback-[0-9]{8}-[0-9]{6}", v["envkeep"].rsplit("/", 1)[-1]):
        raise ValueError("its .env backup is not an absolute env-before-rollback-<stamp> path")
    return v
try:
    if sys.argv[1] == "check":
        parse(sys.argv[2])
    elif sys.argv[1] == "fields":
        with open(sys.argv[2], encoding="utf-8") as f:
            body = f.read()
        parse(body)
        sys.stdout.write(body)
    else:
        sys.exit("unknown operation")
except (OSError, ValueError, UnicodeError) as e:
    sys.exit(str(e))
'
A_STEP=""; A_RULE=""; A_CROSSING=""; A_ROOT=""; A_ROOTID=""; A_PRE=""; A_POST=""
A_PREID=""; A_OLD=""; A_MERGED=""; A_DUMP=""; A_DIGEST=""; A_IMAGE=""; A_FLAG=""
A_DBNAME=""; A_DBUSER=""; A_DBHOST=""; A_DBPORT=""; A_ENVKEEP=""
RECORD_WRITTEN=0
RUN_OK=0

# acr_record_ok: ACR_RECORD and its directory pass the crossing record's
# checks (CROSS_PY_CHECK, from the bridge).
acr_record_ok() {
    python3 -c "$CROSS_PY_CHECK"'
dir_ok(os.path.dirname(sys.argv[1]), False)
file_ok(sys.argv[1])' "$ACR_RECORD"
}

# acr_read: the record from disk, checked and parsed, into the A_* values.
# Non-zero, with the reason in ACR_ERR, when it cannot be read so.
ACR_ERR=""
acr_read() {
    local body k v
    if ! ACR_ERR="$(acr_record_ok 2>&1)"; then
        return 1
    fi
    if ! body="$(python3 -c "$ACR_PY" fields "$ACR_RECORD" 2>&1)"; then
        ACR_ERR="$body"; return 1
    fi
    while IFS=' ' read -r k v; do
        case "$k" in
            step) A_STEP="$v" ;; rule) A_RULE="$v" ;; crossing) A_CROSSING="$v" ;;
            root) A_ROOT="$v" ;; rootid) A_ROOTID="$v" ;; pre) A_PRE="$v" ;; post) A_POST="$v" ;;
            preid) A_PREID="$v" ;; old) A_OLD="$v" ;; merged) A_MERGED="$v" ;; dump) A_DUMP="$v" ;;
            digest) A_DIGEST="$v" ;; image) A_IMAGE="$v" ;; flag) A_FLAG="$v" ;;
            dbname) A_DBNAME="$v" ;; dbuser) A_DBUSER="$v" ;; dbhost) A_DBHOST="$v" ;; dbport) A_DBPORT="$v" ;;
            envkeep) A_ENVKEEP="$v" ;;
        esac
    done <<< "$body"
}

# acr_disk_step: the step the record on disk names, absent when there is
# no record, unreadable when it cannot be read.
acr_disk_step() {
    local out
    if crossing_absent "$ACR_RECORD"; then echo absent; return 0; fi
    if out="$(python3 -c "$CROSS_PY_CHECK"'
dir_ok(os.path.dirname(sys.argv[1]), False)
file_ok(sys.argv[1])' "$ACR_RECORD" 2>/dev/null && python3 -c "$ACR_PY" fields "$ACR_RECORD" 2>/dev/null)"; then
        printf '%s\n' "$out" | sed -n 's/^step //p'
    else
        echo unreadable
    fi
}

# set_phase <step>: the record at <step>, durably, built from the A_*
# values and checked before it is written (and its directory made, 0700,
# when it is missing). Non-zero with nothing written when any of that
# fails, so the step it guards does not begin.
set_phase() {
    local step="$1" body out log
    body="$(printf 'captua-rollback-across-merge 1\nstep %s\nrule %s\ncrossing %s\nroot %s\nrootid %s\npre %s\npost %s\npreid %s\nold %s\nmerged %s\ndump %s\ndigest %s\nimage %s\nflag %s\ndbname %s\ndbuser %s\ndbhost %s\ndbport %s\nenvkeep %s\n' \
        "$step" "$A_RULE" "$A_CROSSING" "$A_ROOT" "$A_ROOTID" "$A_PRE" "$A_POST" "$A_PREID" \
        "$A_OLD" "$A_MERGED" "$A_DUMP" "$A_DIGEST" "$A_IMAGE" "$A_FLAG" \
        "$A_DBNAME" "$A_DBUSER" "$A_DBHOST" "$A_DBPORT" "$A_ENVKEEP")"$'\n'
    if ! out="$(python3 -c "$ACR_PY" check "$body" 2>&1)"; then
        echo "✗ The record built for phase $step is not valid ($out); nothing is written."
        return 1
    fi
    if ! out="$(python3 -c "$CROSS_PY_CHECK"'
dir_ok(os.path.dirname(sys.argv[1]), True)
if os.path.lexists(sys.argv[1]):
    file_ok(sys.argv[1])' "$ACR_RECORD" 2>&1)"; then
        echo "✗ The record cannot be written: $out"
        return 1
    fi
    if ! state_write 600 "$ACR_RECORD" "$body"; then
        echo "✗ Could not write $ACR_RECORD at phase $step."
        return 1
    fi
    RECORD_WRITTEN=1
    A_STEP="$step"
    log="$(captua_env TEST_DURABLE_LOG)"
    [ -z "$log" ] || printf 'phase %s\n' "$step" >> "$log"
    fail_point "$step"
    if [ "$KILL_AT" = "term:$step" ]; then
        kill -TERM $$
    fi
    return 0
}

fail_point() {
    if [ "$FAIL_AT" = "$1" ]; then
        echo "✗ Test only: failing at $1 (DTK_ACROSS_FAIL_AT)."
        exit 1
    fi
}

# refuse <line>...: print the lines and end the run, changing nothing.
refuse() {
    local line
    for line in "$@"; do echo "$line"; done
    echo "  Nothing has been changed."
    exit 1
}

# across_cmd: this script where it is now, with the options that carry a
# decision.
# The merged checkout is found by its identity: at the root until the
# exchange, at <root>.pre-merge until the rename, at <root>.post-merge after.
across_cmd() {
    local s="$SCRIPT_DIR/rollback-across-merge.sh" d
    if [ -n "$A_ROOTID" ]; then
        for d in "$A_POST" "$A_ROOT" "$A_PRE"; do
            if crossing_id_is "$d" "$A_ROOTID"; then
                s="$d/scripts/rollback-across-merge.sh"
                break
            fi
        done
    fi
    printf 'sudo %s%s' "$s" "$([ "$ACCEPT_LOST_STEMS" -eq 1 ] && echo ' --accept-lost-stems')"
}

# gitlinks_at <dir> <commit>: frontend and backend are gitlinks (160000)
# in <commit>'s tree, read from <dir>'s repository.
gitlinks_at() {
    local tree
    tree="$(run_as_repo_owner git --git-dir="$1/.git" ls-tree "$2" -- frontend backend 2>/dev/null)" || return 1
    [ "$(printf '%s\n' "$tree" | awk '$1 == "160000" && $2 == "commit" { print $4 }' | sort | tr '\n' ' ')" = "backend frontend " ]
}
# folders_at <dir> <commit>: frontend and backend are trees in <commit>.
folders_at() {
    local tree
    tree="$(run_as_repo_owner git --git-dir="$1/.git" ls-tree "$2" -- frontend backend 2>/dev/null)" || return 1
    [ "$(printf '%s\n' "$tree" | awk '$1 == "040000" && $2 == "tree" { print $4 }' | sort | tr '\n' ' ')" = "backend frontend " ]
}

# DIGEST_PY: two digests of a dump's SQL. Reads a file (gzip) or standard
# input (plain).
#   dump <path>   <path> is a regular file (not a symlink) in the backups
#                 directory, named pre-update-<stamp>[-stopped].for-crossed-merge.sql.gz,
#                 of at least 100 bytes, a whole gzip stream; its digest:
#                 the sha256 of its SQL with what differs between two dumps
#                 of the same database left out, comment lines (pg_dump's
#                 header) and the \restrict and \unrestrict lines, whose key
#                 newer pg_dump draws afresh on every run. It says the file
#                 is unchanged.
#   data <path>   <path> checked as for dump; its data digest: the sha256 of
#                 every COPY block (its "COPY ... FROM stdin;" line through
#                 "\.") and every "SELECT pg_catalog.setval(" line, in file
#                 order. It says what the database holds, and is the same for
#                 a dump and a plain pg_dump of the database it was loaded
#                 into: a reload writes some schema definitions back in
#                 another, equivalent form (a CHECK over ANY(ARRAY[...])), so
#                 the schema is not compared, and a plain pg_dump writes the
#                 tables in the dump's order (a data-only one may not).
#                 It accounts for every table, or refuses: the COPY headers
#                 it recognises must be as many as the lines that begin
#                 "CREATE TABLE ", every setval line must end with ");", and
#                 a large object (lo_create, lo_open, lowrite), a function or
#                 procedure, or a carriage return byte refuses, naming the
#                 rule. The check covers dumps of Captua's own schema, which
#                 its migrations create with fixed names and no functions or
#                 large objects; anything else is refused, not skipped.
#   stdin         the digest of standard input, as for dump
#   data-stdin    the data digest of standard input, as for data
DIGEST_PY='
import gzip, hashlib, os, re, stat, sys, zlib
SKIP = re.compile(rb"^(--|\\(un)?restrict\b)")
def digest(f):
    h = hashlib.sha256()
    for line in f:
        if not SKIP.match(line):
            h.update(line)
    return h.hexdigest()
class Refused(Exception):
    pass
UNCOVERED = re.compile(rb"lo_create\(|lo_open\(|lowrite\(")
ROUTINE = re.compile(rb"^CREATE (OR REPLACE )?(FUNCTION|PROCEDURE) ")
def data_digest(f):
    h = hashlib.sha256()
    in_copy = False
    tables = headers = 0
    for line in f:
        if b"\r" in line:
            raise Refused("it holds a carriage return byte, which the check does not cover")
        if UNCOVERED.search(line):
            raise Refused("it holds a large object (lo_create, lo_open or lowrite), which the check does not cover")
        if ROUTINE.match(line):
            raise Refused("it defines a function or procedure, which the check does not cover")
        if line.startswith(b"CREATE TABLE "):
            tables += 1
        if in_copy:
            h.update(line)
            if line == b"\\.\n":
                in_copy = False
        elif line.startswith(b"COPY ") and line.endswith(b" FROM stdin;\n"):
            h.update(line)
            in_copy = True
            headers += 1
        elif line.startswith(b"SELECT pg_catalog.setval("):
            if not line.endswith(b");\n"):
                raise Refused("a setval line does not end with \x29; on its line, which the check does not cover")
            h.update(line)
    if in_copy:
        raise ValueError("a COPY block is not closed")
    if headers != tables:
        raise Refused("%d lines begin CREATE TABLE and %d COPY headers are recognised: not every table is accounted for" % (tables, headers))
    return h.hexdigest()
try:
    if sys.argv[1] in ("dump", "data"):
        p, backups = sys.argv[2], sys.argv[3]
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode):
            sys.exit("%s is not a regular file" % p)
        if os.path.dirname(p) != backups or not re.fullmatch(r"pre-update-[0-9]{8}-[0-9]{6}(-stopped)?\.for-crossed-merge\.sql\.gz", os.path.basename(p)):
            sys.exit("%s is not a backup bound to crossed-merge in %s" % (p, backups))
        if st.st_size < 100:
            sys.exit("%s holds %d bytes: an empty backup" % (p, st.st_size))
        with gzip.open(p, "rb") as f:
            print(digest(f) if sys.argv[1] == "dump" else data_digest(f))
    elif sys.argv[1] == "stdin":
        print(digest(sys.stdin.buffer))
    elif sys.argv[1] == "data-stdin":
        print(data_digest(sys.stdin.buffer))
    else:
        sys.exit("unknown operation")
except Refused as e:
    sys.exit("%s is refused: %s" % (sys.argv[2] if sys.argv[1] == "data" else "the database\x27s dump", e))
except (OSError, EOFError, zlib.error, gzip.BadGzipFile, ValueError) as e:
    sys.exit("%s cannot be read whole: %s" % (sys.argv[2] if sys.argv[1] in ("dump", "data") else "standard input", e))
'
# dump_digest <dump>: verified, its digest on stdout; the reason otherwise.
dump_digest() {
    python3 -c "$DIGEST_PY" dump "$1" "$BACKUP_DIR" 2>&1
}
# dump_data_digest <dump>: verified as for dump_digest, its data digest on
# stdout; the reason otherwise.
dump_data_digest() {
    python3 -c "$DIGEST_PY" data "$1" "$BACKUP_DIR" 2>&1
}
# db_ready: the db container up and answering (the maintenance database).
db_ready() {
    local i
    $COMPOSE up -d db >/dev/null 2>&1 || return 1
    for i in $(seq 1 30); do
        $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d postgres >/dev/null 2>&1 && return 0
        sleep 2
    done
    return 1
}
# db_data_digest: the data digest of a fresh pg_dump of the database, taken
# with the command the unit's dumps are taken with (update.sh's take_dump);
# when the extractor refuses, its reason on stdout and non-zero.
db_data_digest() {
    ( set -o pipefail
      $COMPOSE exec -T db pg_dump -U "$DATABASE_USER" -d "$DATABASE_NAME" | python3 -c "$DIGEST_PY" data-stdin 2>&1 )
}
# db_restore_check <dump> [<digest>]: 0 when the database holds the dump's
# data (its data digest is the dump's, DIGEST_PY data), and the dump still
# has <digest> (dump_digest, the record's) when one is given; otherwise 1,
# with both data digests, or the reason one could not be read, on stdout.
db_restore_check() {
    local now want file
    if [ -n "${2:-}" ] && { ! file="$(dump_digest "$1")" || [ "$file" != "$2" ]; }; then
        echo "the dump is not as it was: $1 ($file, recorded $2)"
        return 1
    fi
    if ! want="$(dump_data_digest "$1")"; then
        echo "the dump's data cannot be checked: $want"
        return 1
    fi
    if ! now="$(db_data_digest 2>/dev/null)"; then
        echo "the database's data cannot be checked: ${now:-pg_dump failed}"
        return 1
    fi
    if [ "$now" != "$want" ]; then
        echo "the database's data digest is $now, the dump's $want"
        return 1
    fi
}


# image_wellformed <id>: a full image id.
image_wellformed() {
    printf '%s\n' "$1" | grep -Eqx 'sha256:[0-9a-f]{64}'
}

# dirs_state: where the two checkouts are, by identity and HEAD:
#   before     the merged checkout at <root>, the old one at .pre-merge,
#              no .post-merge
#   exchanged  the old one at <root>, the merged one at .pre-merge, no
#              .post-merge
#   renamed    the old one at <root>, no .pre-merge, the merged one at
#              .post-merge
#   other      anything else
dirs_state() {
    if crossing_id_is "$A_ROOT" "$A_ROOTID" && [ "$(crossing_head "$A_ROOT")" = "$A_MERGED" ] \
            && crossing_id_is "$A_PRE" "$A_PREID" && [ "$(crossing_head "$A_PRE")" = "$A_OLD" ] \
            && crossing_absent "$A_POST"; then
        echo before
    elif crossing_id_is "$A_ROOT" "$A_PREID" && [ "$(crossing_head "$A_ROOT")" = "$A_OLD" ] \
            && crossing_id_is "$A_PRE" "$A_ROOTID" && [ "$(crossing_head "$A_PRE")" = "$A_MERGED" ] \
            && crossing_absent "$A_POST"; then
        echo exchanged
    elif crossing_id_is "$A_ROOT" "$A_PREID" && [ "$(crossing_head "$A_ROOT")" = "$A_OLD" ] \
            && crossing_absent "$A_PRE" \
            && crossing_id_is "$A_POST" "$A_ROOTID" && [ "$(crossing_head "$A_POST")" = "$A_MERGED" ]; then
        echo renamed
    else
        echo other
    fi
}
# dirs_expected <step>: the dirs_state values a record at <step> allows.
dirs_expected() {
    case "$1" in
        stopping|restoring) echo "before" ;;
        exchanging) echo "before exchanged renamed" ;;
        reinstalling|starting|done) echo "renamed" ;;
    esac
}
dirs_refuse_unless() {  # dirs_refuse_unless <step>
    local st
    st="$(dirs_state)"
    case " $(dirs_expected "$1") " in
        *" $st "*) return 0 ;;
    esac
    refuse "✗ The checkouts are not where the rollback record ($ACR_RECORD, phase: $1)" \
        "  says they are: $A_ROOT, $A_PRE and $A_POST, by identity and HEAD (the merged" \
        "  checkout $A_ROOTID at $A_MERGED, the old one $A_PREID at $A_OLD)." \
        "  See: ls -la $(dirname "$A_ROOT")"
}

# stop_and_guard: the service stopped and the start flag set (with its
# drop-in), as every stop from restoring on leaves the unit. Prints one line
# for each; never fails.
stop_and_guard() {
    systemctl stop dtk 2>/dev/null
    if wait_backend_stopped; then
        $COMPOSE down --remove-orphans >/dev/null 2>&1
        echo "    • dtk service: STOPPED, with no backend process left running"
    else
        echo "    • dtk service: asked to stop, but the backend was still running after 60s (systemctl status dtk)"
    fi
    if crossing_absent "$UNRESOLVED_FLAG"; then
        if state_write 600 "$UNRESOLVED_FLAG" "" 2>/dev/null && ensure_unresolved_dropin >/dev/null 2>&1; then
            echo "    • start flag: set again ($UNRESOLVED_FLAG)"
        else
            echo "    • ⚠ Could not set the start flag $UNRESOLVED_FLAG again: dtk is NOT kept from starting on a reboot"
        fi
    else
        echo "    • start flag: $UNRESOLVED_FLAG, kept"
    fi
}

# ways_out <phase>: the refusal for a record at restoring, exchanging,
# reinstalling or starting.
ways_out() {
    echo "  The rollback record ($ACR_RECORD) is at phase: $1."
    if [ "$A_DUMP" = none ]; then
        echo "  No database restore is part of this rollback (the crossed install never"
        echo "  migrated); the database is as the crossing left it."
    else
        echo "  The database is to be the dump bound to crossed-merge, the database of"
        echo "  $A_OLD before the crossing:"
        echo "      $A_DUMP"
    fi
    echo "  The ways out:"
    echo "    • check the database and go on from this phase:"
    echo "          $(across_cmd) --resume-after-restore"
    if [ "$A_DUMP" != none ]; then
        echo "      It refuses unless the database is the dump's. If it is not (a load that"
        echo "      failed, or data saved since), restore that backup by hand first (the"
        echo "      database only), then run it."
    fi
}

# on_exit: the end of a run that did not succeed, decided by the record on
# disk (see the rule at the top).
on_exit() {
    local rc=$? step
    trap '' HUP INT TERM PIPE
    [ "$RUN_OK" -eq 1 ] && return 0
    [ "$RECORD_WRITTEN" -eq 1 ] || exit "$rc"
    set +e
    step="$(acr_disk_step)"
    echo ""
    case "$step" in
        absent)
            echo "✗ The rollback ended after its record was removed. The unit runs $A_OLD."
            exit "$rc" ;;
        done)
            echo "✗ The rollback ended after $A_OLD was started, answered /health and was"
            echo "  recorded in $LAST_DEPLOYED_SHA_FILE. It is left running. The rollback"
            echo "  record ($ACR_RECORD) is at done: run this again to finish:"
            echo "      $(across_cmd)"
            exit "$rc" ;;
    esac
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo "  ROLLBACK ACROSS THE MERGE STOPPED (phase: $step)"
    echo "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!"
    echo ""
    echo "  State of the unit:"
    stop_and_guard
    case "$step" in
        stopping)
            echo "    • database and code: not changed"
            echo ""
            echo "  The next run starts again from stopping; run this again:"
            echo "      $(across_cmd)" ;;
        restoring|exchanging|reinstalling|starting)
            echo "    • code: $([ "$(dirs_state)" = before ] && echo "the merged checkout at $A_ROOT" || echo "the old checkout ($A_OLD) at $A_ROOT, the merged one beside it")"
            echo ""
            ways_out "$step" ;;
        *)
            echo "  ⚠ The rollback record cannot be read ($ACR_RECORD); see: sudo cat $ACR_RECORD" ;;
    esac
    echo ""
    exit "$rc"
}

# ---------------------------------------------------------------------------
# Rule checks for a first run. Each sets the A_* values or refuses.
# ---------------------------------------------------------------------------
# rule_crossing: rule 1.
rule_crossing() {
    local out body k v c_step c_root c_rootid c_new c_newid c_pre c_old c_target c_flag c_dump root
    if ! out="$(crossing_record_ok 2>&1)"; then
        refuse "✗ The crossing record cannot be used: $out"
    fi
    body="$(cat "$CROSS_RECORD" 2>/dev/null)" || refuse "✗ The crossing record $CROSS_RECORD cannot be read."
    if ! out="$(python3 -c "$CROSS_PY_BODY" check "$body" 2>&1)"; then
        refuse "✗ $CROSS_RECORD is a crossing record this script cannot use: $out." \
            "  See: sudo cat $CROSS_RECORD"
    fi
    while IFS=' ' read -r k v; do
        case "$k" in
            step) c_step="$v" ;; root) c_root="$v" ;; rootid) c_rootid="$v" ;; new) c_new="$v" ;;
            newid) c_newid="$v" ;; pre) c_pre="$v" ;; old) c_old="$v" ;; target) c_target="$v" ;;
            flag) c_flag="$v" ;; dump) c_dump="$v" ;;
        esac
    done <<< "$body"
    case "$c_step" in
        crossed|installing|migrating|starting) ;;
        checkpointed)
            refuse "✗ The crossing record is at step: checkpointed: the crossed install answered" \
                "  /health and recorded itself as deployed, so the crossing is complete." \
                "  There is no rollback across the merge after a completed crossing in this release." \
                "  Problems on the merged layout are fixed forward, with an update." ;;
        *)
            refuse "✗ The crossing record is at step: $c_step, a step of the bridge's crossing, not" \
                "  of a crossed install. The bridge's update.sh, in the previous checkout," \
                "  settles it:" \
                "      sudo ${c_pre:-$SELF_ROOT.pre-merge}/scripts/update.sh" ;;
    esac
    root="$(crossing_physical "$SELF_ROOT")"
    if [ "$c_root" != "$root" ] || [ -L "$SELF_ROOT" ]; then
        refuse "✗ The crossing record names the root $c_root; this script runs from $root (step: $c_step)."
    fi
    crossing_id_is "$c_root" "$c_newid" \
        || refuse "✗ $c_root is not the new checkout the crossing made: its identity is" \
            "  $(crossing_id "$c_root" || echo unreadable), the record says $c_newid (step: $c_step)."
    [ "$(crossing_head "$c_root")" = "$c_target" ] \
        || refuse "✗ $c_root is not at the crossing's target $c_target (HEAD is $(crossing_head "$c_root" | grep . || echo unreadable))."
    crossing_absent "$c_new" || refuse "✗ $c_new exists, and a completed crossing leaves none (step: $c_step)."
    crossing_id_is "$c_pre" "$c_rootid" \
        || refuse "✗ $c_pre is not the previous checkout the crossing kept: it is missing, not a" \
            "  real directory, or its identity is not $c_rootid (step: $c_step)."
    [ "$(crossing_head "$c_pre")" = "$c_old" ] \
        || refuse "✗ $c_pre is not at the previous commit $c_old (HEAD is $(crossing_head "$c_pre" | grep . || echo unreadable))."
    [ "$c_flag" = crossing ] && ! crossing_absent "$UNRESOLVED_FLAG" \
        || refuse "✗ The start flag the crossing set ($UNRESOLVED_FLAG) is missing (step: $c_step)."
    A_RULE=crossing; A_CROSSING="$c_step"; A_ROOT="$c_root"; A_ROOTID="$c_newid"
    A_PRE="$c_pre"; A_POST="$c_root.post-merge"; A_PREID="$c_rootid"
    A_OLD="$c_old"; A_MERGED="$c_target"; A_FLAG=crossing
    case "$c_step" in
        crossed|installing) A_DUMP=none ;;
        *)
            [ -n "${c_dump:-}" ] || refuse "✗ The crossing record is at step: $c_step and names no dump."
            A_DUMP="$c_dump" ;;
    esac
    # The old image: last-deployed-frontend is the old commit's until the
    # crossed install's checkpoint, which rule 1 never follows.
    local sha img
    sha="$(sed -n 's/^sha: //p' "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null | head -n 1)"
    img="$(sed -n 's/^image: //p' "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null | head -n 1)"
    if [ "$sha" != "$A_OLD" ] || ! image_wellformed "$img"; then
        refuse "✗ The old frontend image cannot be named: $LAST_DEPLOYED_FRONTEND_FILE does" \
            "  not name $A_OLD with a full image id (it reads sha '${sha:-none}', image '${img:-none}')."
    fi
    A_IMAGE="$img"
}


# finish_done: the record at done: the crossing record this rollback undid
# (its newid is the merged checkout's identity), the sentinel when it reads
# crossed-merge, then this record, each removed durably, in that order.
finish_done() {
    local out c_newid
    if ! crossing_absent "$CROSS_RECORD"; then
        c_newid="$(sed -n 's/^newid //p' "$CROSS_RECORD" 2>/dev/null | head -n 1)"
        if [ "$c_newid" = "$A_ROOTID" ]; then
            if ! out="$(crossing_record_ok 2>&1)" || ! state_remove "$CROSS_RECORD"; then
                echo "✗ Could not remove the crossing record $CROSS_RECORD ${out:+($out)}. The unit"
                echo "  runs $A_OLD; run this again:"
                echo "      $(across_cmd)"
                exit 1
            fi
        fi
    fi
    fail_point uncrossed
    if [ "$(tr -d '[:space:]' < "$SHA_FILE" 2>/dev/null)" = crossed-merge ]; then
        if ! state_remove "$SHA_FILE"; then
            echo "✗ Could not remove $SHA_FILE (it reads crossed-merge). The unit runs $A_OLD;"
            echo "  run this again:"
            echo "      $(across_cmd)"
            exit 1
        fi
    fi
    fail_point cleared
    if ! state_remove "$ACR_RECORD"; then
        echo "✗ Could not remove $ACR_RECORD. The unit runs $A_OLD; run this again:"
        echo "      $(across_cmd)"
        exit 1
    fi
    RUN_OK=1
    echo ""
    echo "  ✓ Rolled back across the merge. The unit runs $A_OLD at $A_ROOT, with the"
    echo "    database $([ "$A_DUMP" = none ] && echo "as the crossing left it" || echo "of $A_DUMP")."
    echo "    The merged checkout is kept at $A_POST."
    exit 0
}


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
#       old commit; last-deployed-SHA that commit; dtk healthy; and no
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
ACROSS_RECORD="/etc/dtk/rollback-across-merge"
ACROSS_CROSS_RECORD="/etc/dtk/crossing"
ACROSS_DEPLOYED_FILE="/var/lib/dtk/backups/last-deployed-SHA"
ACROSS_SENTINEL_FILE="/var/lib/dtk/backups/pre-update-SHA"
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
