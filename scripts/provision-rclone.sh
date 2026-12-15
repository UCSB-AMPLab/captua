#!/bin/bash
# xtrace off before anything else runs. This script holds B2 application keys
# in variables and writes them through heredocs, and an xtrace inherited from
# `bash -x`, from SHELLOPTS=xtrace in the environment, or from a caller that
# sourced it, would print every one of those lines, keys included, to stderr
# and into whatever log captures it.
#
# Version: 0.5.0
set +x
# provision-rclone.sh — pinned rclone binary + per-unit B2 remote for the
# offsite catalogue backup (NEH-249, NEH-227). Idempotent: safe to re-run on
# every provision and every update.
#
# One copy, meant to be called from both scripts/setup.sh (first-time
# provisioning) and scripts/update.sh, for the same reason
# provision-chdk-usb.sh is: update.sh is the supported way an appliance
# already in the field moves forward, and it never runs setup.sh again. An
# appliance upgraded to a release whose backend uploads through rclone, but
# which never got the binary, would fail every backup attempt with something
# that reads like a credentials problem.
#
# setup.sh calls it plainly (its step 6e); update.sh calls it with --advisory
# (its step 4c), beside the provision-chdk-usb.sh call that exists for the
# same reason.
#
# ── WHAT THIS SCRIPT REPORTS, AND WHAT IT DOES NOT ──────────────────────────
#
# It reports WHAT THIS RUN DID. It does not report whether offsite backup
# works.
#
# Predicting whether backup works means computing the effective state of the
# configuration: what python-dotenv will read out of .env and offsite.env
# together, what rclone will read out of its own config, and what the backend
# will therefore do. From in here that means reimplementing two parsers this
# script does not own, in bash, and keeping them in step with both upstreams.
# That reimplementation is where the errors collect, so this script does not
# attempt it.
#
# So: this script says which rclone it accepted, whether it wrote a credential
# section and for which remote, whether the listing probe succeeded, and what
# it recorded in offsite.env. Whether a backup has actually run and been
# verified is a question about this unit's own backup records, and the Captua
# interface is where that is reported. Nothing here predicts it.
#
# Two separate jobs, in this order, because the second is optional and the
# first is not:
#
#   1. Install a pinned rclone and ASSERT its version. apt's rclone on
#      Bookworm is 1.60, which fails B2 authentication for application keys
#      created after mid-2024: the request is refused in a way that looks
#      exactly like a wrong key. That cost a day once already (NEH-227), so
#      this script refuses to finish on a too-old rclone rather than leaving
#      one in place — the same stance install-kiosk-service.sh takes when
#      triggerhappy cannot be installed. A silent fall back to 1.60 is the
#      outcome this whole script exists to prevent.
#
#   2. Write the per-unit rclone remote, IF and ONLY IF key material was
#      supplied, and record the settings in /var/lib/captua/offsite.env. No key
#      material means no remote. It never invents, guesses or defaults a
#      credential, and it never replaces an existing one unless the run is
#      given --replace-credential together with complete key material (see
#      2.3a): then the config it would inspect is moved aside, kept, and put
#      back if the run fails before recording the new settings.
#
#      It does NOT read or write the project .env, in either direction, for
#      any purpose — not for settings, and not for a read-only report. That
#      file has another writer (generate-secrets.sh rotates the database
#      password through it) and is not written in a grammar this script can
#      track: a read of it from here can produce a wrong statement about the
#      unit, from a read failure that becomes empty data to an empty quoted
#      value that comes back as two literal quote characters.
#      .env.example's own offsite section records the division: this script
#      writes its eight keys to offsite.env, the backend reads that file in
#      addition to .env, and offsite.env wins on a conflict.
#
# Network use: none at all when a new-enough rclone is already installed AND
# no new credential is being written. Writing a credential adds one listing
# call against the bucket, which is skipped when the unit is offline. A read
# key supplied to the run adds one listing of the tenant prefix through it,
# under the same conditions; a run with no key material makes neither. Both
# provisioning and updates happen on units that may have no connectivity,
# which is why update.sh carries its own internet-honesty check.
#
# Does not start, stop or restart the captua service: callers manage that on
# their own schedule and this script must not add a restart neither of them
# is already doing.
#
# Called by scripts/setup.sh; can also be run standalone:
#   sudo ./scripts/provision-rclone.sh
#
# --config-path names the rclone config file this run is to inspect, and on a
# fresh unit to write. Neither caller passes it. An operator needs it for the
# bucket-only recovery on a unit whose credential is not at the default path,
# because this script will not infer which file a recorded remote is served
# from — see the note on CONFIG_PATH_ESTABLISHED.
#
# --advisory changes ONE thing: the exit status when provisioning fails. The
# diagnosis printed is identical and nothing is skipped quietly.
#
#   setup.sh calls it plainly. At provisioning the hard exit is correct: a
#   unit that cannot end up with a working rclone should not be handed to an
#   archive as provisioned.
#
#   update.sh must call it with --advisory. There the cost inverts. A field
#   unit that is merely offline, updating to a release whose dependency
#   manifests did not move, would otherwise abort an otherwise fine update
#   over a feature that is disabled on that unit until it has a key. The
#   NEH-214/215/216/218 cluster exists because failed updates on remote units
#   are expensive; an appliance in an archive losing its update because a
#   backup binary could not be fetched is a worse outcome than that backup
#   staying unprovisioned for another week.
#
#   The contract is enforced by a trap on ERR, not by routing the failure
#   paths this script happens to know about. Under `set -euo pipefail` an
#   unguarded command that fails never reaches a handler at all: counting the
#   explicit exits says nothing about the implicit ones, and an unzip that
#   returns 50 would otherwise abort an update that --advisory was added
#   specifically to protect.
#
# Key material, when there is any, is supplied in a FILE, not on the command
# line — see the instructions this script prints when none is present.
# Exported environment variables are still accepted for a caller that has set
# them up properly in its own shell.
#
# ── THE 0.1.0 SETTINGS ──────────────────────────────────────────────────────
#
# Three more keys go into offsite.env beside the first three, each validated
# by the rule the backend applies to it, so that a value the backend would
# refuse is refused here, at provisioning, with the reason:
#
#   CAPTUA_OFFSITE_TENANT          --tenant NAME. The prefix every object of this
#                               unit is keyed under. The rule is TENANT_PATTERN
#                               in backend app/core/image_upload.py. Replacing
#                               a recorded tenant also needs --change-tenant.
#   CAPTUA_OFFSITE_DUMP_RECIPIENT  --dump-recipient age1... The age X25519 PUBLIC
#                               key the catalogue dump is encrypted to
#                               (backend app/core/catalogue_backup.py,
#                               dump_recipient). The private half never comes
#                               near the unit, and this script refuses one.
#   CAPTUA_OFFSITE_READ_REMOTE     <name>:<bucket>, the remote an admin restore of
#                               freed files reads through. Written when a READ
#                               key is supplied, as a second section in the
#                               same rclone config, from the key file named by
#                               CAPTUA_OFFSITE_KEY_FILE (READ_KEY_ID, READ_APP_KEY)
#                               and never from the environment.
#
# The tenant and the recipient are ARGUMENTS for the reason --prefix is: the
# callers pass none, update.sh exports every .env key before calling this
# script, and a value this script records should not be steerable from .env.
# A run given neither keeps what offsite.env already records, so setup.sh and
# update.sh carry them forward unchanged.
#
# ── THE FISQUA LINK ─────────────────────────────────────────────────────────
#
# Two more keys, for the unit's calls to Fisqua, whose base URL is
# https://<tenant>.fisqua.org in production and
# https://<tenant>.staging.fisqua.org in staging:
#
#   CAPTUA_FISQUA_TOKEN  this unit's token, from a FISQUA_TOKEN= line in the key
#                     file named by CAPTUA_OFFSITE_KEY_FILE, and from nowhere
#                     else. Handled as the B2 application keys are: never
#                     printed, never in a diagnostic, never on an argument
#                     list, and refused unprinted when it is outside
#                     FISQUA_TOKEN_RULE. Refused when no tenant or no Fisqua
#                     environment is given or recorded, since the base URL is
#                     built from both; without either the backend would hold
#                     a token and stay unconfigured without saying so.
#                     Not taken under --advisory, for the read key's reason
#                     (see 2.2b).
#   CAPTUA_FISQUA_ENV    --fisqua-env production|staging.
#
# Both are carried forward on a run that does not give them, like the other
# keys. A changed value of either is applied with a note. Neither has a guard
# like --change-tenant: a changed tenant strands every object already uploaded
# under the old prefix, and a changed token or environment strands nothing. It
# only redirects the calls the unit makes from then on, and the next run can
# change it back.
#
# NO NETWORK PROBE is made for Fisqua. This script does not call Fisqua to
# check the token: a wrong one is reported by the backend itself, which gets a
# 401 on its first call and records it.
#
# ── THE FILES ───────────────────────────────────────────────────────────────
#
# This file holds the options, the settings set before the run, the order of
# the run and the steps that stay at the top level. Four files beside it hold
# only function definitions and are not run on their own; they are loaded
# with `.` right after captua-env.sh, before the options are read:
#   provision-rclone-values.sh      version and checksum helpers, the value
#                                   rules, offsite.env read and written
#   provision-rclone-config.sh      the config file's state, the probes, the
#                                   read remote, the report, the failure
#                                   exits and the run lock's helpers
#   provision-rclone-steps.sh       the first steps, stage_check_paths to
#                                   stage_recorded_settings
#   provision-rclone-credential.sh  the last steps, stage_key_material to
#                                   stage_no_credential
# Once they are loaded, no file beside this one is read again, so the text a
# run executes is fixed when the run starts.

set -Eeuo pipefail

# readlink -f, so a script reached through a symlink still finds the checkout
# it belongs to rather than the symlink's parent.
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=captua-env.sh
. "$SCRIPT_DIR/captua-env.sh"
# shellcheck source=provision-rclone-values.sh
. "$SCRIPT_DIR/provision-rclone-values.sh"
# shellcheck source=provision-rclone-config.sh
. "$SCRIPT_DIR/provision-rclone-config.sh"
# shellcheck source=provision-rclone-steps.sh
. "$SCRIPT_DIR/provision-rclone-steps.sh"
# shellcheck source=provision-rclone-credential.sh
. "$SCRIPT_DIR/provision-rclone-credential.sh"

ADVISORY=0
# Relocates every path this script writes under one directory. It is an
# ARGUMENT and not an environment variable on purpose: update.sh exports every
# .env key before calling this script, so an environment-variable override
# could be steered by a line in .env. argv cannot be reached that way. Used
# by the dry runs, and usable by hand against a staging tree.
PREFIX=""
# The rclone config file this run is to inspect, named explicitly by whoever
# invokes the script. An ARGUMENT for the same reason --prefix is: update.sh
# exports every .env key before calling this script, so an environment
# variable could be steered by a line in .env — and this value decides which
# file gets inspected and, on a fresh unit, written.
#
# It exists because the file cannot be inferred. See the note on
# CONFIG_PATH_ESTABLISHED: a complete [b2unit] section at the default path is
# not evidence that it is the credential behind a remote recorded with no path
# beside it.
CONFIG_PATH_ARG=""
# The 0.1.0 settings named on the command line. Empty means "not given", and a
# value not given keeps what offsite.env records. Validated below, once the
# ERR trap and provision_failed exist, so that a refusal honours --advisory.
TENANT_ARG=""
RECIPIENT_ARG=""
# Replacing a tenant that offsite.env already records needs this flag as well
# as --tenant: the prefix decides where every new object goes, and a mistyped
# one on a unit that has been uploading splits its objects across two prefixes.
CHANGE_TENANT=0
# --fisqua-env, production or staging. Empty means "not given", as above.
FISQUA_ENV_ARG=""
# --replace-credential: replace an existing credential with the key material
# given to this run. See 2.3a.
REPLACE_CREDENTIAL=0
while [ $# -gt 0 ]; do
    case "$1" in
        --advisory) ADVISORY=1 ;;
        --change-tenant) CHANGE_TENANT=1 ;;
        --replace-credential) REPLACE_CREDENTIAL=1 ;;
        --tenant)
            if [ $# -lt 2 ] || [ -z "$2" ]; then
                echo "✗ provision-rclone.sh: --tenant needs a tenant prefix."
                exit 1
            fi
            TENANT_ARG="$2"
            shift
            ;;
        --dump-recipient)
            if [ $# -lt 2 ] || [ -z "$2" ]; then
                echo "✗ provision-rclone.sh: --dump-recipient needs an age public key (age1...)."
                exit 1
            fi
            RECIPIENT_ARG="$2"
            shift
            ;;
        --fisqua-env)
            if [ $# -lt 2 ] || [ -z "$2" ]; then
                echo "✗ provision-rclone.sh: --fisqua-env needs production or staging."
                exit 1
            fi
            FISQUA_ENV_ARG="$2"
            shift
            ;;
        --prefix)
            if [ $# -lt 2 ]; then
                echo "✗ provision-rclone.sh: --prefix needs a directory."
                exit 1
            fi
            PREFIX="$2"
            shift
            ;;
        --config-path)
            if [ $# -lt 2 ]; then
                echo "✗ provision-rclone.sh: --config-path needs a file path."
                exit 1
            fi
            CONFIG_PATH_ARG="$2"
            shift
            ;;
        # Unknown arguments are a bug at the call site, not a field
        # condition, so they are refused rather than guessed at. Silently
        # ignoring a mistyped --advisory would mean a caller that believes it
        # is advisory and is not, which is the whole failure this flag exists
        # to control. This one exit is deliberately not advisory-aware: it
        # fires before anything has been inspected, and it means the caller
        # itself is wrong.
        *)
            if looks_like_age_secret "$1"; then
                echo "✗ provision-rclone.sh: unknown argument (not printed: it is"
                echo "  shaped like an age private key, AGE-SECRET-KEY-...)."
            else
                echo "✗ provision-rclone.sh: unknown argument '$1'."
            fi
            usage
            exit 1
            ;;
    esac
    shift
done
# A caller bug, like a missing argument value: the flag means nothing alone.
if [ "$CHANGE_TENANT" -eq 1 ] && [ -z "$TENANT_ARG" ]; then
    echo "✗ provision-rclone.sh: --change-tenant needs --tenant NAME beside it."
    usage
    exit 1
fi

# Resolve the real (non-root) user the same way setup.sh, update.sh and
# provision-chdk-usb.sh do, so this script behaves identically whichever one
# calls it, or run by hand. The rclone config file is owned by this user
# because the backend reads it as this user.
if [ -n "${SUDO_USER:-}" ]; then
    CAPTUA_USER="$SUDO_USER"
else
    # No SUDO_USER means a service unit or a plain root shell, where whoami
    # is root: the file this script writes would then be unreadable by the
    # user the backend runs as. The checkout's owner is that user. Reproduced
    # on the bench unit 2026-10-20: update.sh under systemd-run wrote
    # offsite.env as root 0600 and the backend could not start.
    CAPTUA_USER="$(stat -c %U "$PROJECT_ROOT" 2>/dev/null || whoami)"
fi

# ── Pin ─────────────────────────────────────────────────────────────────────
# Pinned deliberately, like PIXI_VERSION in setup.sh: every unit gets the same
# rclone rather than whatever was latest the day it was provisioned. Bump the
# version and all three checksums together, from
# https://downloads.rclone.org/<version>/SHA256SUMS — which is also what the
# GitHub release's own asset digests report.
#
# v1.75.2, released 2026-10-09. Checksums taken from that release's SHA256SUMS
# on 2026-10-16 and cross-checked against the GitHub release asset digests.
RCLONE_VERSION="v1.75.2"
RCLONE_SHA256_LINUX_ARM64="7e1e8d69654941b7b7df84ee74c5f7fb09cce7d5496947fb7bf16b55ff427d10"
RCLONE_SHA256_LINUX_ARM_V7="757a5b233ad0e8cdc60749a2d451231d81be45c01304a4c04b4514e733275b73"
RCLONE_SHA256_LINUX_AMD64="349ac8fba6ff65d6247043f1750cdcb518ec5d500ef91463a10d37c0ccdf3702"

# The floor the backend's B2 path actually needs, which is not the same thing
# as the pin: an operator who has already installed a NEWER rclone keeps it,
# and nothing is downloaded. 1.70 is the floor because the B2 auth failure is
# in the 1.6x series; apt's 1.60 is the version this guards against.
RCLONE_MIN_VERSION="1.70.0"

# ── Two different things, which must not share a variable ───────────────────
#
#   RCLONE_INSTALL_PATH   where a pinned build gets INSTALLED
#   RCLONE_USE_BIN        which executable the backend is told to RUN
#
# One variable read from CAPTUA_RCLONE_BIN would be wrong in both directions.
# CAPTUA_RCLONE_BIN is a .env key that update.sh exports before calling this
# script, and .env.example ships it as the bare word `rclone`, so read as an
# install DESTINATION it would target the current working directory. In the
# other direction, a unit with no /usr/local/bin/rclone but a new-enough
# /usr/bin/rclone correctly skips the install, and recording
# /usr/local/bin/rclone for it would name a path with no file at it, so the
# backend would shell out to nothing.
#
# /usr/local/bin precedes /usr/bin on the default PATH and on captua.service's
# explicit PATH, so a pinned build installed there shadows an apt one rather
# than fighting dpkg over /usr/bin/rclone.
RCLONE_INSTALL_PATH="${PREFIX}/usr/local/bin/rclone"
RCLONE_USE_BIN=""

# Per-unit, outside the repository, on the same state directory as the
# secrets-provenance marker generate-secrets.sh writes. Outside the repo means
# it cannot be committed by accident; /var/lib/captua is already owned by
# CAPTUA_USER after setup.sh's step 2.
RCLONE_CONFIG_DEFAULT="${PREFIX}/var/lib/captua/rclone.conf"
RCLONE_CONFIG_PATH="$RCLONE_CONFIG_DEFAULT"
# Whether THIS RUN can vouch for that path. Three things establish it: the run
# wrote a credential there, offsite.env already named it, or --config-path
# named it on the command line. When none of those holds, CAPTUA_RCLONE_CONFIG is
# left OUT of offsite.env rather than written, so a path this run never
# established is not overridden — see write_offsite_env.
#
# A complete section for the remote about to be recorded, found at whatever
# path the run happens to be inspecting, does NOT establish the path. The
# evidence would be the section NAME, which is not evidence at all:
#
#   .env selects a working /opt/archive/live.conf; offsite.env records
#   CAPTUA_OFFSITE_REMOTE=b2unit:archive and omits CAPTUA_RCLONE_CONFIG; the default
#   /var/lib/captua/rclone.conf holds a complete [b2unit] for a different
#   institution's bucket, left behind by an earlier provisioning attempt.
#
# A run that treated the section name as evidence would inspect the default
# path, find a complete [b2unit], conclude that this was the credential behind
# the recorded remote, and write CAPTUA_RCLONE_CONFIG=/var/lib/captua/rclone.conf —
# promoting the stale credential over the working one, and reporting success.
#
# So a routine update PRESERVES an omitted path: it rewrites offsite.env
# without CAPTUA_RCLONE_CONFIG, and whatever .env sets stays in force. The
# bucket-only recovery, which does need the path recorded beside the selector
# it writes, REQUIRES the path to be named with --config-path rather than
# inferring it from a section name.
CONFIG_PATH_ESTABLISHED=0

# The settings file this script owns. Fixed, because the backend names the
# same path beside the project .env; the only thing that moves it is --prefix,
# for a dry run.
OFFSITE_ENV_PATH="${PREFIX}/var/lib/captua/offsite.env"

# The remote name this script WRITES into the rclone config. The remote it
# INSPECTS is whichever one offsite.env actually names, which is not always
# this one.
RCLONE_REMOTE_NAME="b2unit"
# The section the READ key is written under, in the same config file: the
# backend runs every rclone call with the one CAPTUA_RCLONE_CONFIG
# (_rclone_argv in backend app/core/catalogue_backup.py), restore included.
# A name of its own, so that the read key can never be what the write remote
# authenticates with, nor the reverse.
RCLONE_READ_REMOTE_NAME="b2read"

RCLONE_BASE_URL="https://downloads.rclone.org/${RCLONE_VERSION}"

# ── Helpers ─────────────────────────────────────────────────────────────────







# ── A wall-clock bound on every rclone invocation that reads a config ───────
#
# rclone's own --timeout is an IDLE timeout, not a maximum runtime, and
# --ask-password=false does not bound the invocation either: rclone runs a
# configured password command FIRST and waits for it without a deadline, so a
# unit whose config names a password command that never returns stalls here
# rather than being refused. An update that never finishes is worse than one
# that reports a problem, and this script is called synchronously from
# update.sh before its pre-migration backup.
#
# A kill lands as a nonzero status, and the callers separate a status that
# came from the bound from one rclone itself returned — see
# config_remote_state.
#
# With neither timeout(1) nor gtimeout(1) on the box there is no bound to be
# had. §2 refuses before any bounded call, so this function is never reached
# unbounded; it returns 125 rather than running the command, as a backstop for
# a future caller added above that gate. 125 is timeout(1)'s own "the bound
# could not be applied" status, and it is not 1, so config_remote_state reads
# it as an inspection that did not run rather than as an answer about the
# file.
TIMEOUT_BIN=""
if command -v timeout >/dev/null 2>&1; then
    TIMEOUT_BIN="$(command -v timeout)"
elif command -v gtimeout >/dev/null 2>&1; then
    TIMEOUT_BIN="$(command -v gtimeout)"
fi
RCLONE_READ_TIMEOUT=30    # reading one small config file
RCLONE_PROBE_TIMEOUT=60   # one listing call against B2 over the unit's link

# ── Validation of every value this script writes anywhere ───────────────────
#
# THESE ARE NOT DECORATIVE. This script does not write .env, so nothing it
# produces is sourced by root in update.sh or rollback-update.sh, but its
# values still reach parsers:
#
#   • /var/lib/captua/offsite.env is parsed by python-dotenv in the backend.
#   • The rclone config is an INI file, where a newline or a '[' in a value
#     adds or redirects a remote — see valid_b2_token.
#   • A value that is merely wrong, rather than hostile, is caught here at
#     provisioning time instead of becoming a backup that fails every thirty
#     minutes looking like a credentials problem.
#
# Validation, not quoting. A value passes through python-dotenv and through
# rclone's INI parser, whose rules are not the same as each other's, so a
# quoting scheme that satisfies one can break the other. Rejecting the value
# on the way in is the fix.

# Beside the pattern, for the same reason B2_TOKEN_CLASS is: only the pattern
# fails loudly when the two drift apart.
B2_BUCKET_RULE="6-63 characters of letters, digits, hyphens and periods"
# Kept beside the pattern on purpose: with the pattern changed and the wording
# left alone, the script would enforce one class while naming another. Only
# one of those two edits fails loudly, so they live together.
B2_TOKEN_CLASS="letters, digits, and _ + / = - only"
ABS_PATH_RULE="an absolute path, characters A-Z a-z 0-9 . _ / + -"
# The class every value written into offsite.env must match.
OFFSITE_VALUE_CLASS='^[A-Za-z0-9._:/+-]*$'

# CAPTUA_OFFSITE_TENANT, by the backend's own rule: TENANT_PATTERN,
# ^[a-z0-9]+(-[a-z0-9]+)*$, applied by configured_tenant() in backend
# app/core/image_upload.py. One path segment, so a mistyped prefix never
# becomes an object key.
#
# The letters are spelled out rather than written a-z: in a regex bracket a
# range follows the locale's collation, and under some locales [a-z] admits
# uppercase letters, which the backend's pattern does not.
#
# The backend strips surrounding whitespace and slashes before matching; this
# script refuses them instead, so offsite.env holds the one form the backend
# uses rather than a form it has to normalise.
#
# The tenant is also the unit's slug in Fisqua, <tenant>.fisqua.org, so it is
# held to Fisqua's slug rule as well, which is stricter than TENANT_PATTERN:
# 1 to 63 characters (a DNS label; the backend caps it at the same
# TENANT_MAX_LENGTH, 63), starting with a letter, and none of Fisqua's
# reserved slugs (platform, www, api, admin, app; a slug that only contains
# one is not reserved). Not ending with a hyphen, and single hyphens only,
# follow from the pattern.
#
# One more value is refused here explicitly: an age private key in lower case
# (age-secret-key-1...) is lowercase letters and digits joined by hyphens,
# and would otherwise become this unit's prefix in offsite.env and in every
# object key. Every validator in this script refuses an age private key for
# the same reason (holds_age_secret_key).
TENANT_MAX_LENGTH=63
TENANT_RESERVED="platform www api admin app"
TENANT_RULE="1 to 63 lowercase letters, digits and single hyphens, starting with a letter and not ending with a hyphen; not platform, www, api, admin or app; e.g. ahr, sbmal, captua-test"

# CAPTUA_OFFSITE_DUMP_RECIPIENT, by the rule the backend applies: dump_recipient()
# in backend app/core/catalogue_backup.py passes the stripped value to
# pyrage.x25519.Recipient.from_str (pyrage 1.4.0, pinned in backend
# pixi.toml). That parser was asked directly, on 2026-10-24, what it accepts:
#
#   accepted   bech32 (not bech32m), human-readable part "age", a payload of
#              exactly 32 bytes, so 62 characters in all; all lowercase, or
#              all uppercase; the unused padding bits of the last data
#              character are not checked.
#   refused    mixed case, a bad checksum, a bech32m checksum, any other
#              length, any other prefix, surrounding whitespace, and an age
#              private key (AGE-SECRET-KEY-1...).
#
# This is that rule, in bash, with no dependency: the checksum is BIP-173's
# polymod over the expanded prefix "age" (3 3 3 0 1 7 5) and the 58 data and
# checksum characters, which must come to 1.
BECH32_CHARSET="qpzry9x8gf2tvdw0s3jn54khce6mua7l"
BECH32_CHK=1
RECIPIENT_RULE="an age X25519 public key: age1 and 58 more bech32 characters (62 in all), one case throughout, with a valid checksum"

FISQUA_TOKEN_RULE="exactly 64 lowercase hexadecimal characters (0-9, a-f), as Fisqua issues it"
FISQUA_ENV_RULE="production or staging"



REMOTE_SPEC_RULE="<remote>:<bucket>, the remote name in letters, digits, _ . - and a bucket of $B2_BUCKET_RULE"


# ── offsite.env: the file this script owns ──────────────────────────────────
#
# One writer, one grammar, rebuilt whole on every run rather than edited in
# place. .env.example's offsite section records the division of labour: this
# script writes CAPTUA_OFFSITE_REMOTE, CAPTUA_RCLONE_BIN, CAPTUA_RCLONE_CONFIG,
# CAPTUA_OFFSITE_READ_REMOTE, CAPTUA_OFFSITE_TENANT, CAPTUA_OFFSITE_DUMP_RECIPIENT,
# CAPTUA_FISQUA_TOKEN and CAPTUA_FISQUA_ENV here; the backend reads this file IN
# ADDITION to the project .env, and this file WINS on a conflict.
#
# Because this script is the only writer, the whole file is checkable against
# the grammar the writer emits — and it is checked WHOLE, before any value is
# taken out of it. Reading key by key means deciding, per key, whether a line
# is close enough, and python-dotenv disagrees with such decisions: a quoted
# key name, a later bare declaration, and assignment-shaped text inside
# another variable's multiline quoted value all read one way in such a reader
# and another way in the backend. The two would then disagree about what the
# unit is configured to do, and this reader is the one deciding whether to
# write.
#
# So every line must be either a '#' comment or exactly KEY=value, with KEY
# one of the eight this script writes, no key twice, and the value inside
# OFFSITE_VALUE_CLASS. No quoting, no `export`, no indentation, no trailing
# comment, nothing else. Anything else makes the file MALFORMED: it is not
# read at all, nothing is changed, and the operator is told which line did it.
# A file this script did not write is not a file this script can interpret.
#
# EXACT NOTES ON BLANK LINES, since "no blank lines" would overstate what the
# reader enforces. The content is read
# through a command substitution, which strips every trailing newline, so
# trailing blank lines at the END of the file are not visible here at all and
# are accepted; an empty file reads as one empty line and is MALFORMED; a
# blank line in the MIDDLE is a line of its own and is MALFORMED. The writer
# emits no blank lines anywhere, so none of that loses anything.
#
# That same command substitution also drops NUL bytes, which is not a
# formatting nicety: `CAPTUA_OFFSITE_REMOTE<NUL>=b2unit:x` would reach the line
# grammar below with the NUL gone and validate, while python-dotenv in the
# backend reads a key name this script never wrote. The file's bytes are
# therefore counted before any of its lines are read.
OFFSITE_STATUS=""      # ok | absent | malformed | unreadable | secret
OFFSITE_CFG=""         # CAPTUA_RCLONE_CONFIG as recorded, when non-empty
OFFSITE_REMOTE=""      # CAPTUA_OFFSITE_REMOTE as recorded, when non-empty
OFFSITE_TENANT_REC=""  # CAPTUA_OFFSITE_TENANT as recorded, when non-empty
OFFSITE_RECIPIENT_REC=""   # CAPTUA_OFFSITE_DUMP_RECIPIENT as recorded
OFFSITE_READ_REMOTE_REC=""  # CAPTUA_OFFSITE_READ_REMOTE as recorded
OFFSITE_FISQUA_TOKEN_REC=""  # CAPTUA_FISQUA_TOKEN as recorded; never printed
OFFSITE_FISQUA_ENV_REC=""    # CAPTUA_FISQUA_ENV as recorded
OFFSITE_BAD_LINE=""    # the offending line when malformed
OFFSITE_BAD_WHY=""     # why that line is not in the grammar





# ── What state is the rclone config in, for one remote? ─────────────────────
#
# Returns one of:
#   missing      the config file does not exist. The ONLY state that
#                authorises writing a credential.
#   complete     rclone loads the file and that remote's type, account and
#                key all have non-empty values.
#   incomplete   rclone loads the file, the remote is there, but it is not
#                usable.
#   foreign      rclone loads the file and finds no such remote in it.
#   unreadable   rclone was asked for the file's config and exited 1
#                refusing it — an unparseable line, or a config encrypted
#                with a password this script will not supply.
#   undetermined the inspection did not finish, so NO claim is made about the
#                file or the remote: the bound expired, the invocation could
#                not run, python3 is absent, or what came back could not be
#                parsed. Not the same answer as a field being missing, nor as
#                rclone refusing the file, and handled separately for that
#                reason.
#
# A password command that never returns is `undetermined`, not `unreadable`:
# what happened there is that the 30-second bound expired, and a clock running
# out is not rclone's answer about the file.
#
# ASK RCLONE, AND ASK IT FOR STRUCTURE. An awk pass over the text of `config
# show`, or one imitating goconfig, disagrees with the real parser. `config
# dump` emits JSON keyed by remote
# name with exact field names, so there is no shape to imitate: the field is
# looked up by name or it is not there.
#
# Verified against native rclone 1.70.2 on 2026-10-16, including on this
# decoy config, which a text pass misreads:
#
#     [b2unit]
#     type = b2
#     account = acct
#     key =
#     "key = decoy" = harmless
#
#   `config show` renders that as two lines reading `key =` and
#   `key = decoy = harmless`, and a text matcher sees a non-empty `key`.
#   `config dump` reports  "key": ""  and puts  "key = decoy": "harmless"  in
#   a field of its own. The credential is empty, and the dump says so.
#
# The other behaviours a text pass would have to imitate, all of which the
# dump reports: last assignment wins, so "key = k" then "key =" leaves the
# key EMPTY; "[ b2unit ]" with spaces inside the brackets is a valid section;
# "type: b2" is a valid assignment, colon and equals both separating; a
# trailing "# comment" after a value is PART OF THE VALUE; one unparseable
# line makes rclone refuse the WHOLE file (exit 1); and a missing file dumps
# "{}" with exit 0 — so existence is decided on the filesystem before rclone
# is asked anything.
#
# False absence is the dangerous direction, because absence is what reaches
# the fresh-credential path and that path writes. Only `missing` authorises a
# write, and `missing` is established by the filesystem, not by a parser.
#
# python3 reads the JSON. It is already this script's zip fallback, so it is
# not a new dependency; if it is absent the answer is `undetermined` and no
# claim is made about the config at all. The dump carries this unit's
# application key, so it goes to python on STDIN and never into an argument
# list. Keep it that way.
CONFIG_DUMP_CLASSIFIER='
import json, sys
want = sys.argv[1]
try:
    data = json.load(sys.stdin)
except Exception:
    # rclone exited 0 and this is not the JSON object it emits, so the
    # inspection did not complete. It is NOT rclone refusing the file:
    # rclone said nothing about the file here, and an "unreadable" here
    # would be a claim about it on no evidence.
    print("undetermined")
    sys.exit(0)
if not isinstance(data, dict):
    print("undetermined")
    sys.exit(0)
section = data.get(want)
if not isinstance(section, dict):
    print("foreign")
    sys.exit(0)
for field in ("type", "account", "key"):
    value = section.get(field)
    if not isinstance(value, str) or not value.strip():
        print("incomplete")
        sys.exit(0)
print("complete")
'

# Does the section already at <file> hold the key id the operator supplied?
# Asked only of a section config_remote_state has already classified
# `complete`, from 2b, to tell an interrupted run's own credential from
# someone else's. Prints `match`, `differ` or `unknown`; `unknown` is every
# way the question could not be answered, and is treated as `differ`.
#
# Only the key id (rclone's `account` field) and the section type are
# compared, and neither is printed. The application key is never compared, so
# it is never read here. The dump goes to python on STDIN, as it does in
# config_remote_state, and the supplied id reaches python through its
# ENVIRONMENT rather than its argument list, so neither value is visible in
# the process table. The section does not hold the bucket: rclone's b2 remote
# takes the bucket from the remote specification, so it cannot be compared
# here — see 2b.
CONFIG_ID_COMPARER='
import json, os, sys
want = sys.argv[1]
supplied = os.environ.get("CAPTUA_CMP_KEY_ID", "")
try:
    data = json.load(sys.stdin)
except Exception:
    print("unknown")
    sys.exit(0)
section = data.get(want) if isinstance(data, dict) else None
if not isinstance(section, dict) or not supplied:
    print("unknown")
    sys.exit(0)
account = section.get("account")
if not isinstance(account, str):
    print("unknown")
    sys.exit(0)
print("match" if (section.get("type") == "b2" and account == supplied) else "differ")
'




# ── The read remote ─────────────────────────────────────────────────────────
#
# The second section of the same config file, holding the key an admin restore
# of freed files reads through (CAPTUA_OFFSITE_READ_REMOTE). The rules are the
# write remote's, carried over:
#
#   • never replaced: a [b2read] that exists with another key id, or that
#     rclone reads as unusable, is preserved and the run stops;
#   • never the same key as the upload remote, checked against what was
#     supplied AND against what the upload section already holds;
#   • never printed, and never on an argument list: the key reaches the file
#     through a heredoc, and the dumps that hold it go to python on stdin.
#
# ONE DEPARTURE, and it is deliberate. On a unit whose upload credential is
# already installed, adding the read section means writing a file that
# exists, which the write path never does: it publishes with `ln` precisely so
# that it cannot replace anything. Here the file is rebuilt beside itself as
# its current bytes plus the new section, and before that is renamed over it,
# rclone must read the new file as (a) a complete [b2read] with the read key
# id, and (b) every other section exactly as it read them in the old file,
# compared as a digest of the parsed config; and the old file's bytes must not
# have changed since they were copied. The run lock is what keeps a second
# writer out between that last check and the rename.

# A digest of everything rclone reads out of a config EXCEPT one section, so
# that two files can be compared section by section without either one's
# keys appearing anywhere but on python's stdin. Prints "undetermined" when
# the dump is not what rclone emits.
CONFIG_OTHERS_DIGEST='
import hashlib, json, sys
skip = sys.argv[1]
try:
    data = json.load(sys.stdin)
except Exception:
    print("undetermined")
    sys.exit(0)
if not isinstance(data, dict):
    print("undetermined")
    sys.exit(0)
rest = {k: v for k, v in data.items() if k != skip}
print(hashlib.sha256(json.dumps(rest, sort_keys=True).encode()).hexdigest())
'


READ_CONFIRMED=0   # 1 once [b2read] holds the supplied read key, written or found
READ_BUCKET=""
READ_TMP=""        # the append's temporary file, named by the EXIT trap
LOCK_HELD=0        # 1 once flock(1) holds the run lock






# ── Does the environment redefine the remote under inspection? ──────────────

# ── What this run did ───────────────────────────────────────────────────────
#
# The closing block, printed on every ordinary exit path. It is an account of
# this run and not a verdict on the unit: see the note at the top of this
# file. Each field is set by the branch that establishes it, so an unset field
# reads as "this run did not do that" rather than as a claim.
RUN_RCLONE="not resolved"
RUN_CRED="no credential was written by this run"
RUN_PROBE="not run"
RUN_SETTINGS="not written by this run"
RUN_READ_CRED="no read section was written by this run"
RUN_READ_PROBE="not run"
SETTINGS_WRITTEN=0
# What offsite.env will carry for the 0.1.0 keys: set from the command line or
# from what offsite.env records, once that file has been read (2.1b).
TENANT_FINAL=""
RECIPIENT_FINAL=""
READ_REMOTE_FINAL=""
FISQUA_TOKEN_FINAL=""   # never printed
FISQUA_ENV_FINAL=""
# The token read from the key file for this run, once 2.2c has read it. Kept
# apart from FISQUA_TOKEN_FINAL so that a refusal can say a token was given.
FISQUA_TOKEN_GIVEN=""
# A --tenant or --dump-recipient that never reached offsite.env is said out
# loud: an operator who typed one will otherwise assume it was recorded.
OPTIONS_NOTE_PRINTED=0

# --replace-credential's state (see 2.3a). REPLACE_PENDING is 1 from the
# moment the inspected config is moved aside until the new settings are
# recorded; while it is 1, any failure puts the moved file back.
REPLACED_PATH=""
REPLACED_MODE=""
REPLACE_PENDING=0
REPLACE_FINAL=0
REPLACE_SIGNAL=0
RUN_REPLACED="not asked for"




trap 'on_unexpected_error "$?" "$BASH_COMMAND"' ERR

stage_check_paths

stage_take_lock

stage_pinned_rclone

# ── 2. Per-unit remote ──────────────────────────────────────────────────────

echo "→ Configuring the offsite remote..."

# Every rclone call from here on reads a config file, and every one of them
# has to be bounded: rclone's own --timeout is an idle timeout, and
# --ask-password=false does not stop it running a configured password command
# first, so a config naming one that never returns stalls the invocation. This
# script is called synchronously from update.sh at its step 4c, before the
# pre-migration backup, so a stall here is an update that never finishes.
#
# Refusing costs nothing in the field: Raspberry Pi OS ships coreutils, so
# timeout(1) is present on every unit this runs on, and a box without it is not a box to
# start an unbounded rclone on.
if [ -z "$TIMEOUT_BIN" ]; then
    echo "✗ rclone: neither timeout(1) nor gtimeout(1) was found on PATH, so"
    echo "  the rclone calls this section needs cannot be given a wall-clock"
    echo "  bound. rclone's own --timeout is an idle timeout, and"
    echo "  --ask-password=false does not stop it running a configured"
    echo "  password command first, so an unbounded call can stall this run —"
    echo "  and this script is called from update.sh before its pre-migration"
    echo "  backup. No config file was inspected and nothing was changed."
    echo "  Install coreutils and re-run."
    provision_failed
fi

# Before anything is inspected, because an override makes every answer below
# unsafe to state — see rclone_env_overrides.
RCLONE_ENV_OVERRIDES="$(rclone_env_overrides)"
if [ -n "$RCLONE_ENV_OVERRIDES" ]; then
    declare -a OVERRIDE_NAMES=()
    read -r -a OVERRIDE_NAMES <<< "$RCLONE_ENV_OVERRIDES"
    echo "✗ rclone: the environment carries variables that redefine rclone"
    echo "  remotes:"
    for OVERRIDE_NAME in ${OVERRIDE_NAMES[@]+"${OVERRIDE_NAMES[@]}"}; do
        echo "      $OVERRIDE_NAME"
    done
    echo "  (names only; the values are not printed, because RCLONE_B2_KEY"
    echo "  holds a key.)"
    echo "  rclone reads RCLONE_CONFIG_<REMOTE>_<FIELD> and"
    echo "  RCLONE_B2_<FIELD> as remote definitions. With one of those set,"
    echo "  neither the state of a config file nor a listing that succeeds"
    echo "  tells this run anything about the credential or the bucket, so it"
    echo "  makes no claim about either. No config file was inspected and"
    echo "  nothing was changed."
    echo "  Unset them in the shell that calls this script and re-run."
    provision_failed
fi

stage_recorded_settings

stage_key_material

stage_recorded_remote

stage_write_credential

stage_no_credential
