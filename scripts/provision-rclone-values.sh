# provision-rclone-values.sh: part of provision-rclone.sh, which loads it with
# `.` before it reads its options; it is not run on its own and holds only
# function definitions. It holds the usage text, the rclone version and
# checksum helpers, the bounded call, the rules every value is checked
# against, and offsite.env read and written (read_offsite_env,
# write_offsite_env), with the key file's values (key_file_value).
#
# Version: 0.5.0

usage() {
    echo "  Usage: provision-rclone.sh [--advisory] [--prefix DIR]"
    echo "                             [--config-path FILE]"
    echo "                             [--tenant NAME [--change-tenant]]"
    echo "                             [--dump-recipient AGE1_PUBLIC_KEY]"
    echo "                             [--fisqua-env production|staging]"
    echo "                             [--replace-credential]"
    echo "  Key material, for the write key, the optional read key and the"
    echo "  optional Fisqua token, comes from the file named by"
    echo "  CAPTUA_OFFSITE_KEY_FILE; run with no key material to see its format."
    echo "  --replace-credential, with complete key material only, moves the"
    echo "  rclone config this run inspects to <path>.replaced-<UTC time> and"
    echo "  writes a new one. The moved file holds the previous credential: it"
    echo "  is kept there, mode 0600, until someone removes it. A run that"
    echo "  fails before recording the new settings puts it back."
}

# An age private key, in either case. Checked wherever a value might be
# echoed, so that the one secret this script is most likely to be handed by
# mistake is never printed back to a terminal or a log.
#
# Two matchers, for two decisions. looks_like_age_secret is loose — the words
# alone — and decides only whether a value may be PRINTED: a refusal withholds
# anything that merely resembles a key. holds_age_secret_key decides whether a
# value is REFUSED: AGE-SECRET-KEY-1 followed by at least 8 bech32 characters,
# in either case. Not the full 58, so that a key truncated in the paste (44
# characters, say) is still refused rather than recorded and printed; and not
# the words alone, so that a tenant, bucket or path such as
# age-secret-key-test is not turned away.
looks_like_age_secret() { [[ "$1" =~ [Aa][Gg][Ee]-[Ss][Ee][Cc][Rr][Ee][Tt]-[Kk][Ee][Yy]- ]]; }

holds_age_secret_key() {
    [[ "$1" =~ [Aa][Gg][Ee]-[Ss][Ee][Cc][Rr][Ee][Tt]-[Kk][Ee][Yy]-1[qpzry9x8gf2tvdw0s3jn54khce6mua7lQPZRY9X8GF2TVDW0S3JN54KHCE6MUA7L]{8,} ]]
}

# Dotted numeric comparison, missing components read as 0. Avoids sort -V,
# which is not uniformly available, and avoids string comparison, under which
# "1.6" sorts after "1.10".
version_at_least() {
    local have="$1" want="$2" i h w
    local -a hp=() wp=()
    IFS=. read -r -a hp <<< "$have"
    IFS=. read -r -a wp <<< "$want"
    for i in 0 1 2; do
        h="${hp[i]:-0}"; w="${wp[i]:-0}"
        h="${h//[^0-9]/}"; w="${w//[^0-9]/}"
        if [ "${h:-0}" -gt "${w:-0}" ]; then return 0; fi
        if [ "${h:-0}" -lt "${w:-0}" ]; then return 1; fi
    done
    return 0
}

# "rclone v1.75.2" -> "1.75.2". Empty when the binary is missing, fails to
# run, or prints something unrecognisable — all of which read as "not new
# enough" below rather than as "fine". The version output is captured before
# being parsed, not piped through head: under `set -o pipefail` a producer
# killed by head's early exit would abort this whole script, turning a broken
# rclone into a failed provisioning run with no explanation.
rclone_version_of() {
    local bin="$1" out=""
    [ -x "$bin" ] || return 0
    out="$("$bin" version 2>/dev/null || true)"
    printf '%s\n' "$out" | sed -n '1s/^rclone v\([0-9][0-9.]*\).*/\1/p'
}

sha256_of() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "$1" | awk '{print $1}'
    else
        return 1
    fi
}

# dpkg's answer is the authoritative one on Debian; uname is the fallback for
# anything else this ever runs on. An architecture with no recorded checksum
# returns empty, and the caller refuses rather than installing unverified.
detect_rclone_target() {
    local a=""
    if command -v dpkg >/dev/null 2>&1; then
        a="$(dpkg --print-architecture 2>/dev/null || true)"
    fi
    [ -n "$a" ] || a="$(uname -m)"
    case "$a" in
        arm64|aarch64)      echo "linux-arm64" ;;
        armhf|armv7l|armv7) echo "linux-arm-v7" ;;
        amd64|x86_64)       echo "linux-amd64" ;;
        *)                  echo "" ;;
    esac
}

sha256_for_target() {
    case "$1" in
        linux-arm64)  echo "$RCLONE_SHA256_LINUX_ARM64" ;;
        linux-arm-v7) echo "$RCLONE_SHA256_LINUX_ARM_V7" ;;
        linux-amd64)  echo "$RCLONE_SHA256_LINUX_AMD64" ;;
        *)            echo "" ;;
    esac
}

# Only grep status 0 is a verified presence and only status 1 a verified
# absence. Status 2 is the check itself failing, and it must stand in for
# neither: a grep error reading as a verified absence is what let a file be
# promoted without its verification having run.
grep_status() {   # grep_status <grep args...> -> prints grep's exit status
    local st
    if grep "$@" >/dev/null 2>&1; then st=0; else st=$?; fi
    printf '%s\n' "$st"
}

bounded() {   # bounded <seconds> <command> [args...]
    local secs="$1"
    shift
    if [ -z "$TIMEOUT_BIN" ]; then
        return 125
    fi
    # -k: rclone may have a child of its own still running, so follow TERM
    # with KILL rather than waiting on a process that ignored it.
    "$TIMEOUT_BIN" -k 5 "$secs" "$@"
}

# B2 bucket names, per Backblaze's native API: 6 to 63 characters of letters,
# digits, hyphens and periods. Uppercase and periods are both permitted there.
# A check written from S3 convention rather than from B2's rules would reject
# `myBucket`, `bucket.name` and any name over 50 characters at provisioning,
# in an archive, with a message asserting a rule B2 does not have.
#
# What this check is FOR, since the class looks lax: catching an operator's
# typo or a character pasted invisibly out of the Backblaze console, and
# keeping the name safe for the two files it reaches. What it is NOT: a B2
# validator. It deliberately does not check period placement, adjacent
# periods, an IPv4-shaped name or the reserved "b2-" prefix. B2 enforces those
# itself, and the listing probe surfaces the refusal with B2's own message,
# which is more use than a second-hand copy of a rule that can change.
#
# One naming note, not a rule for this validator: B2's S3-compatible API is
# stricter than the native one and accepts lowercase only, so a bucket that
# will ever be served over the S3 endpoint should be named in lowercase.
valid_bucket()   { ! holds_age_secret_key "$1" && [[ "$1" =~ ^[A-Za-z0-9.-]{6,63}$ ]]; }

# B2 key ids and application keys: opaque secrets whose alphabet Backblaze
# does not specify, so the class is as wide as it can be while still excluding
# every character that could change the meaning of a file these values are
# written into. A narrower class — letters and digits only — would refuse a
# credential Backblaze's own documentation shows as an example
# (N2Zug0evLcHDlh_L0Z0AJhiGGdY, which has an underscore in it), at
# provisioning, in an archive.
#
# What the class prevents is config-file injection. These values are written
# into the rclone config, which is INI: $(...) is inert there because rclone
# parses it rather than executing it, but a newline, a '[' or a '#' would let
# a key add a second remote, redirect one, or truncate the file.
#
# The class is checked at all, although the alphabet is unspecified, because
# Backblaze warn that copying a highlighted key out of their console can
# carry hidden formatting characters, and that the symptom is an invalid-key error. Those
# characters do not match this class, so they are caught here with a message
# naming what happened — instead of becoming a backup that fails every thirty
# minutes looking like a credentials problem, which is the exact failure
# NEH-227 already lost a day to.
valid_b2_token() { ! holds_age_secret_key "$1" && [[ "$1" =~ ^[A-Za-z0-9_+/=-]+$ ]]; }

# An absolute path with no character that could change the meaning of a file
# this script writes.
valid_abs_path() { ! holds_age_secret_key "$1" && [[ "$1" =~ ^/[A-Za-z0-9._/+-]+$ ]]; }

valid_tenant() {
    local word
    holds_age_secret_key "$1" && return 1
    [ "${#1}" -le "$TENANT_MAX_LENGTH" ] || return 1
    for word in $TENANT_RESERVED; do
        [ "$1" != "$word" ] || return 1
    done
    [[ "$1" =~ ^[abcdefghijklmnopqrstuvwxyz][abcdefghijklmnopqrstuvwxyz0123456789]*(-[abcdefghijklmnopqrstuvwxyz0123456789]+)*$ ]]
}

bech32_step() {   # bech32_step <5-bit value>: one polymod round on BECH32_CHK
    local top=$(( BECH32_CHK >> 25 ))
    BECH32_CHK=$(( ((BECH32_CHK & 0x1ffffff) << 5) ^ $1 ))
    if (( top & 1 ));  then BECH32_CHK=$(( BECH32_CHK ^ 0x3b6a57b2 )); fi
    if (( top & 2 ));  then BECH32_CHK=$(( BECH32_CHK ^ 0x26508e6d )); fi
    if (( top & 4 ));  then BECH32_CHK=$(( BECH32_CHK ^ 0x1ea119fa )); fi
    if (( top & 8 ));  then BECH32_CHK=$(( BECH32_CHK ^ 0x3d4233dd )); fi
    if (( top & 16 )); then BECH32_CHK=$(( BECH32_CHK ^ 0x2a1462b3 )); fi
    return 0
}

valid_age_recipient() {
    local v="$1" lower rest c idx
    [ "${#v}" -eq 62 ] || return 1
    if [[ "$v" =~ [ABCDEFGHIJKLMNOPQRSTUVWXYZ] ]] && [[ "$v" =~ [abcdefghijklmnopqrstuvwxyz] ]]; then
        return 1
    fi
    lower="$(printf '%s' "$v" | LC_ALL=C tr 'ABCDEFGHIJKLMNOPQRSTUVWXYZ' 'abcdefghijklmnopqrstuvwxyz')"
    [[ "$lower" =~ ^age1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{58}$ ]] || return 1
    BECH32_CHK=1
    for idx in 3 3 3 0 1 7 5; do
        bech32_step "$idx"
    done
    rest="${lower:4}"
    while [ -n "$rest" ]; do
        c="${rest:0:1}"
        rest="${rest:1}"
        idx="${BECH32_CHARSET%%"$c"*}"
        bech32_step "${#idx}"
    done
    [ "$BECH32_CHK" -eq 1 ]
}

# CAPTUA_FISQUA_TOKEN, by Fisqua's rule: contract 1.2, section 9, issues each
# unit a token of 32 random bytes written as 64 lowercase hex characters.
# Exactly that, so a token with a character lost or gained in the paste, or
# one changed to upper case, is refused here rather than becoming a 401 in the
# backend's log. Hex lies inside the offsite.env value class, so the backstop
# in write_offsite_env and the whole-file reader apply to it unchanged.
#
# The digits and letters are spelled out rather than written as ranges, for
# the reason valid_tenant gives: a bracket range follows the locale's
# collation, and under some locales [a-f] admits upper case.
valid_fisqua_token() {
    [[ "$1" =~ ^[0123456789abcdef]{64}$ ]]
}

# CAPTUA_FISQUA_ENV: one of two words, spelled exactly.
valid_fisqua_env() { [ "$1" = production ] || [ "$1" = staging ]; }

# The refusal for a token. Never the value, wherever it came from.
reject_fisqua_token() {   # reject_fisqua_token <where it came from>
    echo "✗ rclone: refusing the Fisqua token $1."
    echo "    must match: $FISQUA_TOKEN_RULE"
    echo "  The value is not printed, because it is a secret. No credential"
    echo "  was written and $OFFSITE_ENV_PATH was not changed."
    echo "  If the token was copied out of a web page or a message, copy it"
    echo "  again as plain text: a hidden character or a trailing space is the"
    echo "  most likely cause of this message."
}

# The refusal for a recipient, which is not reject_value: when what was given
# is a private key, the value must not be printed.
reject_recipient() {   # reject_recipient <where it came from> <the value>
    if looks_like_age_secret "$2"; then
        echo "✗ rclone: refusing the catalogue dump recipient from $1: it is an"
        echo "  age PRIVATE key (AGE-SECRET-KEY-...), not the public recipient."
        echo "  The value is not printed, and it was not written to offsite.env."
        echo "  The unit holds only the public half (age1...), never the private"
        echo "  key. Pass the line age-keygen prints as 'Public key: age1...', or"
        echo "  the output of 'age-keygen -y' on the private key file. A value"
        echo "  typed on a command line is kept in the shell's history and is"
        echo "  visible to other users in the process table while the command"
        echo "  runs."
        return 0
    fi
    reject_value "catalogue dump recipient from $1" "$2" "$RECIPIENT_RULE"
}

# A remote specification, <remote>:<bucket>, as this script writes one: the
# name in the class config_remote_state will inspect, and a bucket. The
# backend does not parse CAPTUA_OFFSITE_READ_REMOTE beyond requiring it to be
# non-empty (offsite_free.py on backend/free-local-space); it appends the
# object key to it, so it must name the remote and bucket the uploads went to.
valid_remote_spec() {
    local name="${1%%:*}" bucket="${1#*:}"
    holds_age_secret_key "$1" && return 1
    case "$1" in *:*) ;; *) return 1 ;; esac
    [[ "$name" =~ ^[A-Za-z0-9_.-]+$ ]] && valid_bucket "$bucket"
}

# Never prints a value shaped like an age private key, whatever it was given
# as: a refusal is exactly where a pasted secret would otherwise be echoed.
reject_value() {   # reject_value <what it is> <the value> <the rule>
    echo "✗ rclone: refusing the $1."
    if looks_like_age_secret "$2"; then
        echo "    value: not printed: it is shaped like an age private key"
        echo "           (AGE-SECRET-KEY-...), which belongs nowhere on this unit"
    else
        echo "    value: $2"
    fi
    echo "    must match: $3"
    echo "  This is our check, not B2's: the value is written into files a"
    echo "  parser reads — the rclone config, and the offsite settings the"
    echo "  backend loads. No credential was written and $OFFSITE_ENV_PATH"
    echo "  was not changed."
}

read_offsite_env() {
    local content line key value st seen="" bytes stripped
    OFFSITE_STATUS="absent"
    OFFSITE_CFG=""; OFFSITE_REMOTE=""
    OFFSITE_TENANT_REC=""; OFFSITE_RECIPIENT_REC=""; OFFSITE_READ_REMOTE_REC=""
    OFFSITE_FISQUA_TOKEN_REC=""; OFFSITE_FISQUA_ENV_REC=""
    OFFSITE_BAD_LINE=""; OFFSITE_BAD_WHY=""
    [ -e "$OFFSITE_ENV_PATH" ] || return 0
    # `unreadable` is its own answer and not absence, and absence is what
    # authorises writing a credential: a failed read must never reach that
    # path. So cat's status is taken explicitly rather than swallowed by
    # `|| true`, and `if cmd; then` rather than `set +e`, because a condition
    # context is what suppresses the ERR trap while still yielding the status.
    if content="$(cat "$OFFSITE_ENV_PATH" 2>/dev/null)"; then
        st=0
    else
        st=$?
    fi
    if [ "$st" -ne 0 ]; then
        OFFSITE_STATUS="unreadable"
        return 0
    fi
    # The NUL check, before any line is looked at: $content cannot hold a NUL,
    # so the file's own byte count is compared against its byte count with
    # NULs removed. `grep -z`/`grep -U` would be shorter and are not portable
    # between GNU and BSD grep, and `wc -c` and `tr -d` are both already
    # required by this script's surroundings. wc pads its output, hence the
    # digit filter.
    if ! bytes="$(wc -c < "$OFFSITE_ENV_PATH" 2>/dev/null)"; then
        OFFSITE_STATUS="unreadable"
        return 0
    fi
    if ! stripped="$(LC_ALL=C tr -d '\000' < "$OFFSITE_ENV_PATH" 2>/dev/null | wc -c)"; then
        OFFSITE_STATUS="unreadable"
        return 0
    fi
    bytes="${bytes//[^0-9]/}"
    stripped="${stripped//[^0-9]/}"
    if [ -z "$bytes" ] || [ -z "$stripped" ]; then
        OFFSITE_STATUS="unreadable"
        return 0
    fi
    if [ "$bytes" -ne "$stripped" ]; then
        OFFSITE_STATUS="malformed"
        # Not the line itself: it holds a NUL, and this goes to a terminal.
        OFFSITE_BAD_LINE="(not printed: the line holds a NUL byte)"
        OFFSITE_BAD_WHY="the file contains a NUL byte, which this script never writes, and which the backend's parser and this one would read differently"
        return 0
    fi
    # Before any line is parsed or printed: a file holding an age private
    # key is refused whole, so that no message below can echo it. A malformed
    # line that only resembles one is withheld from the malformed message
    # instead (offsite_malformed).
    if holds_age_secret_key "$content"; then
        OFFSITE_STATUS="secret"
        return 0
    fi
    while IFS= read -r line; do
        case "$line" in
            "#"*) continue ;;
        esac
        if ! [[ "$line" =~ ^(CAPTUA_RCLONE_BIN|CAPTUA_RCLONE_CONFIG|CAPTUA_OFFSITE_REMOTE|CAPTUA_OFFSITE_READ_REMOTE|CAPTUA_OFFSITE_TENANT|CAPTUA_OFFSITE_DUMP_RECIPIENT|CAPTUA_FISQUA_TOKEN|CAPTUA_FISQUA_ENV)=[A-Za-z0-9._:/+-]*$ ]]; then
            OFFSITE_STATUS="malformed"
            OFFSITE_BAD_LINE="$line"
            if [ -z "$line" ]; then
                OFFSITE_BAD_WHY="an empty line, or an empty file"
            else
                OFFSITE_BAD_WHY="not a plain KEY=value in one of the eight keys this script writes"
            fi
            return 0
        fi
        key="${line%%=*}"
        value="${line#*=}"
        case " $seen " in
            *" $key "*)
                OFFSITE_STATUS="malformed"
                OFFSITE_BAD_LINE="$line"
                OFFSITE_BAD_WHY="a second declaration of $key"
                return 0
                ;;
        esac
        seen="$seen $key"
        case "$key" in
            CAPTUA_RCLONE_CONFIG)  OFFSITE_CFG="$value" ;;
            CAPTUA_OFFSITE_REMOTE) OFFSITE_REMOTE="$value" ;;
            CAPTUA_OFFSITE_READ_REMOTE)    OFFSITE_READ_REMOTE_REC="$value" ;;
            CAPTUA_OFFSITE_TENANT)         OFFSITE_TENANT_REC="$value" ;;
            CAPTUA_OFFSITE_DUMP_RECIPIENT) OFFSITE_RECIPIENT_REC="$value" ;;
            CAPTUA_FISQUA_TOKEN)           OFFSITE_FISQUA_TOKEN_REC="$value" ;;
            CAPTUA_FISQUA_ENV)             OFFSITE_FISQUA_ENV_REC="$value" ;;
        esac
    done <<< "$content"
    OFFSITE_STATUS="ok"
}

# The diagnosis for OFFSITE_STATUS=unreadable. The outcome is not a state of
# the unit — it is this script being unable to find out.
offsite_read_failed() {
    echo "✗ rclone: could not read $OFFSITE_ENV_PATH."
    echo "  The file is there and this script cannot read it, which is not the"
    echo "  same answer as there being no settings — and no settings is what"
    echo "  authorises writing a credential. Nothing was read, nothing was"
    echo "  written and nothing was changed."
    echo "  Check the file's mode and owner, and that the filesystem under"
    echo "  $(dirname "$OFFSITE_ENV_PATH") is healthy and mounted read-write:"
    echo "    sudo ls -l $OFFSITE_ENV_PATH"
    provision_failed
}

offsite_malformed() {
    echo "  ⚠ $OFFSITE_ENV_PATH is not in the format this script writes, so it"
    echo "    was NOT read and nothing was changed."
    if looks_like_age_secret "$OFFSITE_BAD_LINE"; then
        echo "        (not printed: the line resembles an age private key)"
    elif [[ "$OFFSITE_BAD_LINE" =~ [Tt][Oo][Kk][Ee][Nn]|[Ff][Ii][Ss][Qq][Uu][Aa] ]]; then
        # A line naming the token may hold it, quoted or misspelt.
        echo "        (not printed: the line may hold the Fisqua token)"
    else
        echo "        $OFFSITE_BAD_LINE"
    fi
    echo "    ($OFFSITE_BAD_WHY.)"
    echo "    That file is written whole by this script and by nothing else,"
    echo "    so it has been edited by hand or by something else. It is"
    echo "    checked whole rather than key by key because the backend's own"
    echo "    parser reads syntax this script does not write, and the two"
    echo "    disagreeing about what the unit is configured to do is worse"
    echo "    than refusing to guess."
    echo "    Delete it and re-run to have it rebuilt, or reduce every line to"
    echo "    a '#' comment or a plain KEY=value in CAPTUA_RCLONE_BIN,"
    echo "    CAPTUA_RCLONE_CONFIG, CAPTUA_OFFSITE_REMOTE, CAPTUA_OFFSITE_READ_REMOTE,"
    echo "    CAPTUA_OFFSITE_TENANT, CAPTUA_OFFSITE_DUMP_RECIPIENT, CAPTUA_FISQUA_TOKEN"
    echo "    or CAPTUA_FISQUA_ENV."
}

# Write offsite.env whole, atomically: a temp file in the same directory, all
# settings, verified, then renamed over the target. No line editing, no filter
# over existing content, no key reconciliation: this script owns the file, so
# it has nothing to preserve from it.
#
# 0600 and the service user: the remote name is not a secret, but this file
# sits in the same directory as the credential and the secrets-provenance
# marker, and nothing here needs to be world-readable.
#
# Returns non-zero having changed nothing on any problem; the caller goes
# through provision_failed.
#
# AN EMPTY ARGUMENT MEANS THE KEY IS OMITTED, not written empty, and that
# distinction is the whole of it. offsite.env is later than .env in the
# backend's env_file tuple, so a key present here wins over the same key in
# .env — and present-but-empty wins with nothing.
#
#   <remote>: CAPTUA_OFFSITE_REMOTE written empty would override a working
#   remote that .env configures. The backend reads absent and empty alike, so
#   omitting it is both equivalent and safe.
#
#   <config-path>: the same hazard. On a working unit whose .env says
#   CAPTUA_RCLONE_CONFIG=/opt/archive/rclone.conf, with its remote preserved from
#   offsite.env, writing /var/lib/captua/rclone.conf here — a file that need not
#   exist — would turn working backup into failing backup while the run
#   reported success. So the path is recorded only when THIS RUN established
#   it: it wrote a credential there, it read that same path out of
#   offsite.env, or --config-path named it.
#
#   <read-remote>, <tenant>, <recipient>, <fisqua-token>, <fisqua-env>: the
#   same rule, for the same reason. Each is written when this run was given it
#   or found it recorded here, and is otherwise left out, so whatever .env sets
#   for it stays in force.
#
# The Fisqua token is a secret, and nothing here prints it or puts it on an
# argument list: the file is written by shell builtins, and the check that
# each line landed hands grep its pattern on stdin, not in argv.
write_offsite_env() {   # <bin> <config-path> <remote> <read-remote> <tenant> <recipient> <fisqua-token> <fisqua-env>, each but bin may be empty
    local bin="$1" cfg="$2" remote="$3" read_remote="$4" tenant="$5" recipient="$6"
    local fisqua_token="$7" fisqua_env="$8"
    local tmp v want key st shown
    # Every value is validated by its caller; this is the backstop, so no code
    # path can write something unexpected into a file python-dotenv parses.
    for v in "$bin" "$cfg" "$remote" "$read_remote" "$tenant" "$recipient" \
             "$fisqua_token" "$fisqua_env"; do
        if holds_age_secret_key "$v"; then
            echo "✗ rclone: refusing to write $OFFSITE_ENV_PATH — one of the"
            echo "  values is shaped like an age private key (not printed)."
            echo "  Nothing was written."
            return 1
        fi
        if ! [[ "$v" =~ $OFFSITE_VALUE_CLASS ]]; then
            echo "✗ rclone: refusing to write $OFFSITE_ENV_PATH — one of the"
            echo "  values contains characters this format does not allow."
            echo "  Nothing was written."
            return 1
        fi
    done
    if ! mkdir -p "$(dirname "$OFFSITE_ENV_PATH")"; then
        echo "✗ rclone: could not create $(dirname "$OFFSITE_ENV_PATH"). Nothing was written."
        return 1
    fi
    if ! tmp="$(mktemp "${OFFSITE_ENV_PATH}.XXXXXX")"; then
        echo "✗ rclone: could not create a temporary file beside $OFFSITE_ENV_PATH."
        echo "  Nothing was written."
        return 1
    fi
    if ! chmod 0600 "$tmp"; then
        rm -f "$tmp"
        echo "✗ rclone: could not set mode 0600 on the new $OFFSITE_ENV_PATH."
        echo "  Nothing was written."
        return 1
    fi
    local -a wants=("CAPTUA_RCLONE_BIN=$bin") omitted=()
    if [ -n "$cfg" ]; then
        wants+=("CAPTUA_RCLONE_CONFIG=$cfg")
    else
        omitted+=("CAPTUA_RCLONE_CONFIG")
    fi
    if [ -n "$remote" ]; then
        wants+=("CAPTUA_OFFSITE_REMOTE=$remote")
    else
        omitted+=("CAPTUA_OFFSITE_REMOTE")
    fi
    if [ -n "$read_remote" ]; then
        wants+=("CAPTUA_OFFSITE_READ_REMOTE=$read_remote")
    else
        omitted+=("CAPTUA_OFFSITE_READ_REMOTE")
    fi
    if [ -n "$tenant" ]; then
        wants+=("CAPTUA_OFFSITE_TENANT=$tenant")
    else
        omitted+=("CAPTUA_OFFSITE_TENANT")
    fi
    if [ -n "$recipient" ]; then
        wants+=("CAPTUA_OFFSITE_DUMP_RECIPIENT=$recipient")
    else
        omitted+=("CAPTUA_OFFSITE_DUMP_RECIPIENT")
    fi
    if [ -n "$fisqua_token" ]; then
        wants+=("CAPTUA_FISQUA_TOKEN=$fisqua_token")
    else
        omitted+=("CAPTUA_FISQUA_TOKEN")
    fi
    if [ -n "$fisqua_env" ]; then
        wants+=("CAPTUA_FISQUA_ENV=$fisqua_env")
    else
        omitted+=("CAPTUA_FISQUA_ENV")
    fi
    if ! {
        echo "# Digitization Toolkit — offsite catalogue backup (NEH-249, NEH-227)."
        echo "# Written whole by scripts/provision-rclone.sh at provisioning and on"
        echo "# every update. DO NOT EDIT: the next run replaces this file, and a"
        echo "# line that is not a '#' comment or a plain KEY=value in one of the"
        echo "# eight keys it writes makes the whole file unreadable to that script."
        echo "#"
        echo "# The backend reads this in addition to the project .env, and a key"
        echo "# present here wins over the same key in .env. A key that is ABSENT"
        echo "# here overrides nothing: CAPTUA_OFFSITE_REMOTE is written only when a"
        echo "# remote was actually recorded, CAPTUA_RCLONE_CONFIG only when the run"
        echo "# that wrote this file established the config path itself, and the"
        echo "# read remote, tenant, dump recipient and Fisqua settings only when"
        echo "# given or recorded. CAPTUA_FISQUA_TOKEN is a secret: this file stays"
        echo "# mode 0600."
        printf '%s\n' "${wants[@]}"
    } > "$tmp"; then
        rm -f "$tmp"
        echo "✗ rclone: could not write the new $OFFSITE_ENV_PATH. The existing"
        echo "  file, if any, was left exactly as it was."
        return 1
    fi
    # Verify before promoting. The rename is atomic, so what it promotes has
    # to be right — and a write that ran out of space mid-file returns
    # success often enough that the status alone is not evidence. Each line is
    # matched whole and literally, and a check that could not RUN is a refusal
    # rather than a pass. (One of these values is a secret: CAPTUA_FISQUA_TOKEN.
    # The rest are two paths, two remote names with their bucket, a prefix, an
    # age PUBLIC key and an environment name. The B2 application keys go only
    # to the rclone config file and never through here, and an age private key
    # is refused before it reaches this.) The pattern goes to grep on stdin,
    # so the token is never on grep's argument list, and a failure names the
    # token's key and not its value.
    for want in "${wants[@]}"; do
        if printf '%s\n' "$want" | grep -qxF -f /dev/stdin "$tmp" >/dev/null 2>&1; then
            st=0
        else
            st=$?
        fi
        if [ "$st" -ne 0 ]; then
            rm -f "$tmp"
            shown="$want"
            case "$want" in CAPTUA_FISQUA_TOKEN=*) shown="CAPTUA_FISQUA_TOKEN=(not printed)" ;; esac
            echo "✗ rclone: the new $OFFSITE_ENV_PATH was not promoted. The check for"
            echo "      $shown"
            if [ "$st" -eq 1 ]; then
                echo "  found that line absent."
            else
                echo "  could not be run (grep status $st), and a check that did not run"
                echo "  is not a check that passed."
            fi
            echo "  The existing file, if any, was left exactly as it was."
            return 1
        fi
    done
    # The other half of the same promise: an omitted key must be ABSENT rather
    # than present-and-empty, because a present key overrides .env and an
    # absent one does not.
    for key in ${omitted[@]+"${omitted[@]}"}; do
        st="$(grep_status -q "^$key=" "$tmp")"
        if [ "$st" -ne 1 ]; then
            rm -f "$tmp"
            echo "✗ rclone: the new $OFFSITE_ENV_PATH was not promoted. It must leave"
            echo "  $key out, and that could not be confirmed"
            if [ "$st" -eq 0 ]; then
                echo "  because the key is declared in it."
            else
                echo "  because the check could not be run (grep status $st)."
            fi
            echo "  The existing file, if any, was left exactly as it was."
            return 1
        fi
    done
    if ! chown "$CAPTUA_USER:$CAPTUA_USER" "$tmp"; then
        rm -f "$tmp"
        echo "✗ rclone: could not set the owner of the new $OFFSITE_ENV_PATH to"
        echo "  $CAPTUA_USER. Nothing was written."
        return 1
    fi
    # Under --replace-credential, publishing these settings is also what makes
    # the replacement final (see 2.3a), and the two must happen as one step:
    # signals are held across the rename, the replacement is made final the
    # moment the temporary name is gone, and only then is a held signal acted
    # on. A rename is atomic, so the temporary name being gone is the test of
    # publication, whatever mv's own status says. Outside --replace-credential
    # the three calls do nothing.
    replace_hold_signals
    if mv "$tmp" "$OFFSITE_ENV_PATH"; then MV_ST=0; else MV_ST=1; fi
    [ -e "$tmp" ] || replace_published
    replace_release_signals
    if [ "$MV_ST" -ne 0 ]; then
        rm -f "$tmp"
        echo "✗ rclone: could not put the new $OFFSITE_ENV_PATH in place. The"
        echo "  existing file, if any, was left exactly as it was."
        return 1
    fi
}

# Read one KEY=value line out of an operator-supplied file. Deliberately NOT
# `source`: that file holds a credential an operator wrote by hand, and
# sourcing it would execute whatever else is in it as root. What it yields is
# validated before it goes anywhere.
key_file_value() {
    sed -n "s/^[[:space:]]*$2[[:space:]]*=[[:space:]]*//p" "$1" 2>/dev/null \
        | tail -1 | tr -d '\r' | sed 's/[[:space:]]*$//'
}
