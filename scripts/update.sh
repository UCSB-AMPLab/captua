#!/bin/bash
# Update Digitization Toolkit to the latest committed code.
#
# This script guards IRREPLACEABLE archival data. It is designed to be safe to
# run on a live Pi at a remote venue, possibly by non-technical staff:
#
#   • All network / compile work (frontend build, pixi install) happens BEFORE
#     the running service is stopped, so a failure there leaves the old, working
#     stack untouched and still serving.
#   • Before any migration a timestamped pg_dump is taken with the backend
#     stopped, so nothing written before the stop is missing from it, and
#     verified non-empty (a trial dump while still serving checks pg_dump and
#     free space before any downtime, and is deleted once that one verifies);
#     the pre-update commit is recorded so a botched update can be
#     rolled back with scripts/rollback-update.sh.
#   • Before anything changes, it records what is running: the deployed commit,
#     the frontend image (kept under a pre-update-<timestamp> tag) and the
#     backend lock. If anything fails after the code has moved, an EXIT trap
#     restores the previous version: the checkout, the frontend
#     image, the pixi environment, and the database from that stopped-backend
#     dump if a migration had begun. It starts the service only once those are
#     back, and says the unit is online only when the backend answers /health.
#     Once the new version has been started (step 8), nothing is restored
#     automatically: it may have saved data. The script stops it, leaves the
#     unit stopped on the new code and migrated database, and prints the
#     rollback command with its data-loss warning instead.
#   • Before starting, it checks whether the update changed dependency manifests
#     (which need the npm / conda registries) and, if so, warns the operator that
#     internet is required and lets them abort.
#
# For a network-connected Pi (fetch the latest tested code on its branch):
#   sudo ./scripts/update.sh
# The script pulls itself, and sets aside any local
# modifications first (NEH-270); the operator does not run git.
#
# For an offline update from a USB drive, copy the new repo content into place
# first, then run with --no-pull so the script does not try to reach the
# remote.
#
# Usage: sudo ./scripts/update.sh [--yes] [--no-pull [--offline]]
#        sudo ./scripts/update.sh --resolve-forward
#   --yes       Skip the "this update needs internet" confirmation prompt
#               (for scripted / unattended use).
#   --no-pull   Do not fetch; update to whatever is already checked out.
#               For offline updates, for the 0.1.0 install (code fetched by
#               hand first), and for testing a specific commit. The checkout
#               must be clean and must
#               descend from the deployed commit (see 0a); otherwise it is
#               refused before anything changes. It skips git only: apt is
#               still tried for avahi-utils (4d).
#   --offline   With --no-pull, for a unit with no network at all: 4d does
#               not try apt, and a unit without avahi-utils keeps its name.
#   --resolve-forward [--no-start]
#               After an update that failed once its new version had started
#               (see UNRESOLVED_FILE below), accept that version as deployed
#               instead of rolling back: checked only, then recorded, then
#               started. It changes no code and no data. With --no-start it
#               records the version and leaves the unit stopped, so that a
#               fixed commit can then be deployed with an ordinary update.
#
# Test only: CAPTUA_UPDATE_FAIL_AT=<point> (DTK_UPDATE_FAIL_AT too) makes the script fail on purpose at
# one point, so the restore path can be exercised on a bench unit without a
# broken migration or a broken build. The points, in order:
#   fetched   after the fast-forward (pull path only)
#   build     after the frontend image is rebuilt
#   pixi      after the pixi environment is reinstalled
#   stopped   after the service is stopped
#   dumped    after the backup taken with the backend stopped
#   migrate   after the migrations have run
#   started   after the new version is started, before its health check
#   served    after the new version has answered /health
# Never set it on an appliance in service.
#
# Test only: CAPTUA_UPDATE_KILL_AT=term:checkpointed (DTK_UPDATE_KILL_AT
# too) makes a crossed install send itself SIGTERM right after the durable
# write of its checkpointed phase, before the next statement (see
# crossing_set_phase). Never set it on an appliance in service.
#
# Also tunable: CAPTUA_UPDATE_HEALTH_TIMEOUT (seconds to wait for /health after a
# start, default 300) and CAPTUA_UPDATE_HEALTH_POLL (seconds between tries,
# default 5). Both also answer to their DTK_ names.
#
# The hand-over (NEH-337, see hand_over). Once the pull has fast-forwarded
# the checkout, this script hands the rest of the run to the new checkout's
# scripts/update.sh, by exec in the same process, so that a step a release
# adds runs in the update that installs it. It hands over only when the new
# file carries the line below for the marker version this script writes
# (HANDOVER_VERSION); without it (a release from before the hand-over) this
# script carries on to the end, as before. A release that understands more
# than one marker version carries one line for each.
# captua-update-handover: 1
#
# This file holds the header, the arguments and, once every part is loaded,
# the rest of the run: the rename phase of a run that took no hand-over,
# then steps 1 to 8. Everything else is in parts beside it in scripts/,
# each loaded with `.` where its lines stand in the run:
#   update-setup.sh           argument checks, locks, paths and settings
#   update-rename-rows.sh     the rename phase: its record, checks and rows
#   update-rename-phase.sh    the checkout's move, the re-exec, the phase
#   update-dumps-crossing.sh  dumps, health, the crossed install, and the
#                             checks before the run (the
#                             unresolved-deployment record among them)
#   update-restore.sh         the run's state and the restore on failure
#   update-exit-pull.sh       the EXIT trap, --resolve-forward, the
#                             hand-over, steps 0a and 0b
# All of them are loaded before the pull or the rename phase moves the
# checkout, so every part comes from the checkout this file was started
# from. keep_rollback_copy copies the parts of rollback-update.sh and of
# captua-rename.sh beside the kept copy.
#
# Version: 0.4.0

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# A shell started in the checkout before the rename phase moved it keeps the
# old path as its logical directory; the physical one is where the file is.
[ -e "$SCRIPT_DIR/update.sh" ] || SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
# shellcheck source=captua-env.sh
. "$SCRIPT_DIR/captua-env.sh"
# The old and new name of everything a unit carries (the rename phase, the
# old update lock).
# shellcheck source=captua-names.sh
. "$SCRIPT_DIR/captua-names.sh"
# The rename record and the rows' work the rollback shares.
# shellcheck source=captua-rename.sh
. "$SCRIPT_DIR/captua-rename.sh"

ASSUME_YES=0
DO_PULL=1
OFFLINE=0
RESOLVE_FORWARD=0
RESOLVE_NO_START=0
for arg in "$@"; do
    case "$arg" in
        --yes|-y) ASSUME_YES=1 ;;
        --no-pull) DO_PULL=0 ;;
        --offline) OFFLINE=1 ;;
        --resolve-forward) RESOLVE_FORWARD=1 ;;
        --no-start) RESOLVE_NO_START=1 ;;
        *) echo "Unknown argument: $arg"; echo "Usage: sudo ./scripts/update.sh [--yes] [--no-pull [--offline]] | --resolve-forward"; exit 2 ;;
    esac
done
# The operator's arguments, passed on unchanged at the hand-over.
ORIG_ARGS=("$@")
# A run handed over by the previous version's update.sh carries the marker
# CAPTUA_UPDATE_HANDOVER and its fields in the environment (hand_over). Such
# a run starts after the pull: everything this script does before the pull
# was done by the previous one, and is skipped here.
HANDOVER_VERSION=1
HANDOVER_IN=0
[ -z "${CAPTUA_UPDATE_HANDOVER+x}" ] || HANDOVER_IN=1

# shellcheck source=update-setup.sh
. "$SCRIPT_DIR/update-setup.sh"
# shellcheck source=update-rename-rows.sh
. "$SCRIPT_DIR/update-rename-rows.sh"
# shellcheck source=update-rename-phase.sh
. "$SCRIPT_DIR/update-rename-phase.sh"
# shellcheck source=update-dumps-crossing.sh
. "$SCRIPT_DIR/update-dumps-crossing.sh"
# shellcheck source=update-restore.sh
. "$SCRIPT_DIR/update-restore.sh"
# shellcheck source=update-exit-pull.sh
. "$SCRIPT_DIR/update-exit-pull.sh"
# --no-pull, or a fetched update.sh that took no hand-over: the phase here.
rename_direct_phase

# ---------------------------------------------------------------------------
# 1. Note the commit being installed. Step 0b has already pulled (or --no-pull
#    said the new code is in place), so HEAD is the NEW version; the rollback
#    target is the previously deployed commit, handled in step 5.
# ---------------------------------------------------------------------------
secure_backup_dir || exit 1
tighten_existing_dumps || true
# git runs as the repo owner: root-run git can fail dubious-ownership on the
# user-cloned repo, and "unknown" here would poison both the snapshot and
# (on success) last-deployed-SHA.
if [ "$CROSSED" -eq 1 ]; then
    # The record's target, checked against HEAD by crossing_check. Before
    # anything is built: the sentinel crossed-merge in pre-update-SHA, then
    # the record at installing, both durable.
    CURRENT_SHA="$CROSS_TARGET"
    if ! state_write 644 "$SHA_FILE" "crossed-merge"$'\n'; then
        echo "✗ Could not write crossed-merge to $SHA_FILE; not installing without it."
        exit 1
    fi
    crossing_set_phase installing || exit 1
else
    CURRENT_SHA="$(run_as_repo_owner git -C "$PROJECT_ROOT" rev-parse HEAD 2>/dev/null || echo "unknown")"
fi
echo "→ Version being installed: $CURRENT_SHA"

# Manual-recovery snapshot, taken BEFORE any build or dependency work so the
# pre-update state is knowable even if this update aborts early (NEH-216).
# Best-effort: a failure to write it never aborts an update. The only reader
# is rollback-update.sh, which uses it solely to say in its summary which
# components (pixi environment, frontend image) still correspond to the
# restored version (NEH-218); it never changes what rollback does. Its
# inputs, pre-update-SHA (step 5) and the dump that is kept (step 7), are
# written by the same run, after this snapshot, so the NEWEST dump and the
# recorded SHA correspond; older retained dumps do not (rollback-update.sh
# warns when an older dump is selected).
# Recording pre-update-SHA this early instead would let an abort-during-build
# pair a fresh SHA with a stale dump.
#
# The lock digest is of backend/pixi.lock as checked out NOW, i.e. the NEW
# lock the pixi step below installs; the pre-update lock is no longer in the
# tree when this script runs. The frontend image recorded here is the one
# that was serving when the PREVIOUS commit was successfully deployed (the
# last-deployed-frontend record, accepted only if it names that same commit).
# It is NOT read from the running container: an update that failed after
# rebuilding leaves the unit serving a new-code image under the old
# last-deployed-SHA, so "what is serving now" does not belong to that commit.
# Empty when there is no record (e.g. a unit provisioned before this field
# existed); rollback then reports the image as unknown.
#
# Several records can share one previously-deployed value (an update that
# aborts before step 5 writes a record but advances nothing), so a record is
# identified by its own file name, which steps 5 and 7 store in
# pre-update-ref together with the dump name.
previous_frontend_image() {
    local want
    want="$(cat "$LAST_DEPLOYED_SHA_FILE" 2>/dev/null)" || return 1
    [ -n "$want" ] || return 1
    [ "$(sed -n 's/^sha: //p' "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null | head -n 1)" = "$want" ] || return 1
    # Only a complete image id counts. A record truncated mid-write leaves a
    # short but non-empty value, and a prefix compared against a full id reads
    # as a definite mismatch — the kind of false certainty this whole record
    # exists to remove. Incomplete evidence must reach rollback as nothing.
    img="$(sed -n 's/^image: //p' "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null | head -n 1)"
    case "$img" in
        sha256:[0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f][0-9a-f]) ;;
        *) return 1 ;;
    esac
    printf '%s\n' "$img"
}
STATE_FILE="$BACKUP_DIR/pre-update-state-$(date +%Y%m%d-%H%M%S)"
if {
    echo "recorded-at: $(date +%Y-%m-%dT%H:%M:%S%z)"
    echo "installing-superproject: $CURRENT_SHA"
    if [ -f "$LAST_DEPLOYED_SHA_FILE" ]; then
        echo "previously-deployed: $(cat "$LAST_DEPLOYED_SHA_FILE")"
    else
        echo "previously-deployed: (no record)"
    fi
    echo "pixi: $(run_as_user "$PIXI_BIN" --version 2>/dev/null || echo '(unavailable)')"
    echo "installing-pixi-lock-sha256: $(file_digest "$PROJECT_ROOT/backend/pixi.lock" || true)"
    echo "previously-deployed-frontend-image: $(previous_frontend_image || true)"
} > "$STATE_FILE" 2>/dev/null; then
    echo "  Pre-update state recorded: $STATE_FILE"
else
    echo "  ⚠ Could not write the pre-update state file ($STATE_FILE) —"
    echo "    check free space on /var/lib/captua. Continuing; the file is"
    echo "    informational only."
    rm -f "$STATE_FILE"
fi
# Same retention policy as the dumps.
# shellcheck disable=SC2012
ls -1t "$BACKUP_DIR"/pre-update-state-* 2>/dev/null | tail -n +$((KEEP_DUMPS + 1)) | while read -r old; do
    rm -f "$old"
done
echo ""

# ---------------------------------------------------------------------------
# 2. Honesty check: does this update need the internet?
#    The dependency manifests (frontend/package*.json, backend/pixi.toml,
#    backend/pixi.lock, backend/package*.json) are compared between the last
#    successfully-deployed commit and HEAD; a change in any of them warns.
#    A crossed install (see CROSSED) is not compared: the previous commit is
#    in the old layout, and the whole install runs.
#
#    Every git call below runs as the repo owner. Root-run git fails
#    dubious-ownership on a user-cloned repo unless SUDO_UID happens to name
#    the owner, which holds for an interactive `sudo ./scripts/update.sh` and
#    not in a service context. With stderr discarded that failure is
#    invisible, and the script would report "no previous-deploy record
#    found" with the record present and correct, and never reach the offline
#    determination (NEH-271). The same reasoning governs CURRENT_SHA above
#    and rollback-update.sh's checkout.
# ---------------------------------------------------------------------------
NEEDS_INTERNET=0
# PREV_DEPLOYED_SHA and PREV_RECORD_STATE were read in step 0a, before the
# fetch.

# Likewise for the object check: cat-file -e exits 1 when the object is really
# absent and 128 when it could not be run or read. Only the first justifies
# saying the commit is not in this repository.
PREV_OBJ_STATE=skipped
if [ "$PREV_RECORD_STATE" = present ] && [ "$PREV_DEPLOYED_SHA" != "$CURRENT_SHA" ]; then
    PREV_OBJ_STATUS=0
    run_as_repo_owner git -C "$PROJECT_ROOT" cat-file -e "$PREV_DEPLOYED_SHA^{commit}" 2>/dev/null \
        || PREV_OBJ_STATUS=$?
    case "$PREV_OBJ_STATUS" in
        0) PREV_OBJ_STATE=present ;;
        1) PREV_OBJ_STATE=missing ;;
        *) PREV_OBJ_STATE=uncheckable ;;
    esac
fi

if [ "$CROSSED" -eq 1 ]; then
    NEEDS_INTERNET=1
    echo "  • This is the first install in the merged layout: the whole install"
    echo "    runs, with nothing compared against the version before the crossing."
elif [ "$PREV_OBJ_STATE" = present ]; then
    MANIFESTS="frontend/package.json frontend/package-lock.json backend/pixi.toml backend/pixi.lock backend/package.json backend/package-lock.json"
    # $MANIFESTS is a space-separated list of pathspecs; word splitting is
    # intended here. Captured by assignment: a diff that cannot be read is a
    # change that cannot be ruled out.
    # shellcheck disable=SC2086
    if ! CHANGED_MANIFESTS="$(run_as_repo_owner git -C "$PROJECT_ROOT" diff --name-only "$PREV_DEPLOYED_SHA" "$CURRENT_SHA" -- $MANIFESTS 2>/dev/null)"; then
        NEEDS_INTERNET=1
        echo "  • Could not compare the dependency manifests with the deployed version."
    elif [ -n "$CHANGED_MANIFESTS" ]; then
        NEEDS_INTERNET=1
        echo "  • Dependencies changed: $(printf '%s' "$CHANGED_MANIFESTS" | tr '\n' ' ' | sed 's/ *$//')."
    fi
else
    # Three different situations reach this branch, and only the first is a
    # missing record: no usable record, a recorded commit that is missing or
    # cannot be checked, and an ordinary redeploy of the commit already
    # checked out. Each gets its own message, so that an operator is never
    # told the record is missing when it is present and correct.
    #
    # The conservative NEEDS_INTERNET=1 stays in all three. For a redeploy of
    # the same commit nothing can have changed, so it is stricter than it
    # needs to be.
    NEEDS_INTERNET=1
    case "$PREV_RECORD_STATE:$PREV_OBJ_STATE" in
        absent:*)
            echo "  • No previous-deploy record found — cannot confirm this update is offline-safe." ;;
        unreadable:*)
            echo "  • The previous-deploy record exists but could not be read, so the"
            echo "    change cannot be inspected — cannot confirm this update is"
            echo "    offline-safe." ;;
        empty:*)
            echo "  • The previous-deploy record is empty — cannot confirm this update"
            echo "    is offline-safe." ;;
        *:missing)
            echo "  • The recorded previous deploy ($PREV_DEPLOYED_SHA) is not in this"
            echo "    repository, so the change cannot be inspected — cannot confirm"
            echo "    this update is offline-safe." ;;
        *:uncheckable)
            echo "  • Could not check whether the recorded previous deploy"
            echo "    ($PREV_DEPLOYED_SHA) is in this repository, so the change cannot be"
            echo "    inspected — cannot confirm this update is offline-safe." ;;
        *)
            # The record is present and equals HEAD: an ordinary redeploy of the
            # commit already deployed. The record is correct; there is simply no
            # change to inspect.
            echo "  • Already deployed at this commit, so there is no change to inspect;"
            echo "    treating the update as possibly needing internet anyway." ;;
    esac
fi

if [ "$NEEDS_INTERNET" -eq 1 ]; then
    echo ""
    echo "⚠  This update may need INTERNET access."
    echo "   It rebuilds the frontend and/or re-solves backend dependencies,"
    echo "   which can reach the npm / conda registries. If this appliance is"
    echo "   offline right now, the update will likely fail partway."
    echo ""
    if [ "$ASSUME_YES" -eq 1 ]; then
        echo "   --yes given: continuing without prompting."
        echo ""
    elif [ ! -t 0 ]; then
        echo "✗ No terminal to confirm on, and --yes was not given. Aborting."
        echo "  Re-run with internet available, or pass --yes to proceed anyway."
        exit 1
    else
        printf "   Continue anyway? [y/N] "
        read -r reply
        case "$reply" in
            y|Y|yes|YES) echo "" ;;
            *) echo ""
               if [ "$RENAME_CHANGED" -eq 1 ] || [ "$RENAME_BEGUN" -eq 1 ] || [ "$RENAMED" -eq 1 ]; then
                   echo "Aborted by operator. The move to the captua names has begun, so"
                   echo "nothing is put back; the state of the unit follows."
               elif [ "$RESTORE_ARMED" -eq 1 ]; then
                   echo "Aborted by operator. Putting the code back..."
               else
                   echo "Aborted by operator. The code and the service are as they were;"
                   echo "the backup directory's permissions and a pre-update state record"
                   echo "may have been written."
               fi
               exit 1 ;;
        esac
    fi
fi

# ---------------------------------------------------------------------------
# 3. Rebuild frontend image (network/compile risk — done BEFORE stopping).
# ---------------------------------------------------------------------------
# On --no-pull the checkout was already new when this script started; from
# here this script changes things under it, so a failure puts the code back
# with them.
RESTORE_ARMED=1
echo "→ Rebuilding frontend image..."
BUILD_STARTED=1
$COMPOSE build frontend
echo ""
fail_point build

# ---------------------------------------------------------------------------
# 4. Update pixi environment (network risk — done BEFORE stopping).
# ---------------------------------------------------------------------------
echo "→ Updating backend dependencies (pixi)..."
NEW_LOCK_DIGEST="$(file_digest "$PROJECT_ROOT/backend/pixi.lock" || true)"
PREV_LOCK_DIGEST="$(lock_digest_at "$RESTORE_SHA" || true)"
if [ -n "$PREV_LOCK_DIGEST" ] && [ "$PREV_LOCK_DIGEST" = "$NEW_LOCK_DIGEST" ]; then
    echo "  backend/pixi.lock is unchanged by this update."
else
    echo "  backend/pixi.lock changes in this update (or could not be compared). If"
    echo "  the update fails, putting the old environment back may need the network."
fi
cd "$PROJECT_ROOT/backend"
PIXI_INSTALL_STARTED=1
run_as_user "$PIXI_BIN" install --locked
cd "$PROJECT_ROOT"
echo ""
fail_point pixi

# ---------------------------------------------------------------------------
# 4b. CHDK camera USB access (libusb + udev rule + group membership).
#     setup.sh only runs once, at first provisioning — this is the only path
#     an appliance already in the field takes to a new release. Without it
#     here too, an appliance upgrading to a release with the CHDK backend
#     would still have no udev rule and no group membership, and a camera
#     that cannot be opened would look exactly like a broken backend.
#     Shared with setup.sh via scripts/provision-chdk-usb.sh (idempotent,
#     touches neither the running service nor anything this script restarts).
# ---------------------------------------------------------------------------
"$SCRIPT_DIR/provision-chdk-usb.sh"

# ---------------------------------------------------------------------------
# 4c. Offsite catalogue backup: pinned rclone + the per-unit B2 remote.
#     Same reasoning as 4b. setup.sh runs once, at first provisioning, so this
#     is the only path an appliance already in the field takes to a release
#     whose backend uploads through rclone. Without it here, such a unit would
#     run a backup path with no rclone to run it.
#
#     Idempotent. It uses the network in two cases only: to fetch the pinned
#     build when the rclone present is missing or below the floor, and to
#     check a newly written credential against its bucket. A unit that
#     already has a good rclone takes neither path here — provision-rclone.sh's
#     step 2 finds the
#     existing credential and never probes — so on a provisioned unit this
#     is a no-op costing one version check.
#
#     --advisory, unlike setup.sh's plain call: here a merely-offline unit must
#     not lose an otherwise fine update over a backup binary it could not
#     fetch. The full diagnosis is printed either way; only the exit status
#     differs, and the next update with a connection provisions it.
# ---------------------------------------------------------------------------
"$SCRIPT_DIR/provision-rclone.sh" --advisory

# ---------------------------------------------------------------------------
# 4d. Unit name, first half: what renaming digitool to captua needs, installed
#     while the unit still serves (avahi-utils from apt, the digitool.local
#     alias service, its NetworkManager hook, and the captua.service drop-in that
#     finishes an interrupted rename). Renames nothing; the switch is in 6b.
#     apt is tried under --no-pull too: the 0.1.0 install runs --no-pull on
#     units that are online. Only --offline skips it, and a unit without
#     avahi-utils then keeps its name. Advisory for the reason 4c is.
# ---------------------------------------------------------------------------
if [ "$OFFLINE" -eq 1 ]; then
    "$SCRIPT_DIR/provision-hostname.sh" --prepare --advisory --offline
else
    "$SCRIPT_DIR/provision-hostname.sh" --prepare --advisory
fi

# ---------------------------------------------------------------------------
# 4e. Wi-Fi permissions: the polkit rule that lets pi, the user the backend
#     runs as, scan, join and forget Wi-Fi networks through NetworkManager.
#     setup.sh runs once, at first provisioning, so an appliance already in
#     the field receives the rule from update.sh. Without the rule, joining a
#     network from Captua's settings is refused on such a unit.
#     A unit updated by an update.sh that does not hand over after its pull
#     (0.3.1 and earlier, NEH-337) receives the rule on the next update, or
#     from one run of `sudo scripts/install-network-permissions.sh`. New
#     units receive it from setup.sh.
#     Idempotent, needs no network, and restarts nothing. Not advisory: the
#     script exits non-zero on a bad argument, when mktemp or the write of the
#     temporary file fails, when the write into /etc fails, and when a
#     directory sits at the rule's path. A missing rules directory is a
#     warning with exit 0.
# ---------------------------------------------------------------------------
echo "→ Configuring Wi-Fi permissions..."
"$SCRIPT_DIR/install-network-permissions.sh"
echo ""

# ---------------------------------------------------------------------------
# 4f. Privileged helper: /usr/local/bin/captua-system-helper and its sudoers
#     entry. setup.sh installs them once, at first provisioning, so a unit
#     already in the field receives a helper with new verbs from update.sh.
#     Without it such a unit keeps the helper it was installed with: pairing
#     with Fisqua needs the restart-backend verb and is refused there.
#     A unit updated by an update.sh that does not hand over after its pull
#     (0.3.1 and earlier, NEH-337) receives the helper on the next update, or
#     from one run of `sudo scripts/install-system-helper.sh`.
#     Runs while the old backend still serves. The helper only gains verbs
#     between versions, so the old backend works with the new helper, and a
#     restored update keeps it.
#     Idempotent, needs no network, and restarts nothing. Not advisory: the
#     script exits non-zero when the helper source is missing, when a copy
#     into place fails, and when visudo rejects the sudoers file, which is
#     then not installed.
# ---------------------------------------------------------------------------
"$SCRIPT_DIR/install-system-helper.sh"
echo ""

# ---------------------------------------------------------------------------
# 4g. Clock restore on Trixie: the drop-in that gives fake-hwclock-load.service
#     RemainAfterExit=yes. That unit is a oneshot without it, so every later
#     transaction that includes sysinit.target starts it again until systemd
#     marks it failed with start-limit-hit. setup.sh runs once, at first
#     provisioning, so a unit already installed on Trixie receives the drop-in
#     from update.sh. Shared with setup.sh via scripts/provision-clock.sh.
#     Idempotent, needs no network, restarts nothing, and writes nothing where
#     the unit does not exist (Bookworm). Advisory: a drop-in that cannot be
#     written leaves the unit marked failed after a boot, with the clock
#     restored, and is no reason to stop an update.
# ---------------------------------------------------------------------------
"$SCRIPT_DIR/provision-clock.sh" || echo "  ⚠ The clock drop-in could not be written; the update goes on."
echo ""

# ---------------------------------------------------------------------------
# 5. Trial backup, while the old stack is STILL RUNNING. pg_dump takes one
#    transactional snapshot, so this is safe on a live database, and a backup
#    that cannot be written (no space, a broken pg_dump) then aborts the update
#    with the appliance untouched, before any downtime.
#
#    This dump is NOT what a failed update restores: the unit keeps serving
#    until step 6, and anything written after the snapshot would be lost by
#    restoring it. The dump the restore uses is taken in step 7, with the
#    backend stopped, and replaces this one once it is verified.
# ---------------------------------------------------------------------------
echo "→ Making sure the database is up so we can back it up..."
# Probe container state WITHOUT mutating anything. An unconditional
# `up -d db` here could recreate a running db container — and try to recreate
# the project network under the live stack — whenever the new code changed
# the compose config or image: that is what took Rionegro down on 2026-08-03.
# If db is already running we use it as-is; only when it is not do we start
# it, with --no-recreate so a pending config/image change cannot recreate
# containers while the old stack may still be serving. (--no-recreate is
# container-scoped; the full, clean recreate happens after the service is
# stopped, in step 7.)
if ! RUNNING_SERVICES="$($COMPOSE ps --services --status running 2>/dev/null)"; then
    echo "✗ Cannot determine container state (docker compose ps failed)."
    echo "  Aborting before touching anything."
    exit 1
fi
if ! echo "$RUNNING_SERVICES" | grep -qx db; then
    DB_STARTED_BY_US=1
    STACK_TOUCHED=1
    $COMPOSE up -d --no-recreate db
fi

echo "  Waiting for PostgreSQL to be ready..."
for i in $(seq 1 30); do
    if $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d "$DATABASE_NAME" >/dev/null 2>&1; then
        echo "  Database ready."
        break
    fi
    if [ "$i" -eq 30 ]; then
        echo "✗ Database did not become ready after 60s — cannot take a safe backup."
        echo "  Aborting the update."
        exit 1   # EXIT trap reports the actual state (touched or untouched)
    fi
    sleep 2
done

TIMESTAMP="$(date +%Y%m%d-%H%M%S)"
# The commit every dump of this run is bound to (see dump_name): the version
# running, or crossed-merge in a crossed install.
if [ "$CROSSED" -eq 1 ]; then
    DUMP_BIND=crossed-merge
else
    DUMP_BIND="$RESTORE_SHA"
fi
DUMP_FILE="$(dump_name "$TIMESTAMP" "$DUMP_BIND")"
echo "→ Trial backup while the unit still serves (checks pg_dump and free space;"
echo "  replaced by the backup taken with the backend stopped in step 7):"
echo "    $DUMP_FILE"
# Through take_dump: written 0600 under an unselectable name, verified, then
# published.
if ! take_dump "$DUMP_FILE"; then
    echo "  Refusing to migrate without a real backup. Aborting."
    exit 1   # EXIT trap reports the actual state
fi
DUMP_BYTES="$DUMP_TAKEN_BYTES"
BACKUP_VERIFIED=1
echo "  ✓ Backup written (${DUMP_BYTES} bytes)."

# Record the commit to roll back to, next to the dump, for rollback-update.sh.
# IMPORTANT: step 0b has already pulled the new code (or --no-pull found it
# in place), so HEAD ($CURRENT_SHA) is the NEW version. The rollback target
# is the commit that was RUNNING before this update — RESTORE_SHA, from
# last-deployed-SHA or the pre-pull HEAD (step 0a) — never the new HEAD.
if [ "$CROSSED" -eq 1 ]; then
    # Written already (step 1): crossed-merge, on which rollback-update.sh
    # refuses.
    echo "  No rollback target recorded (pre-update-SHA says crossed-merge): the"
    echo "  version before this one is in the layout before the merge, kept at"
    echo "  $CROSS_PRE_DIR."
elif [ -n "$RESTORE_SHA" ]; then
    # The same commit a failure here restores to (0a), so that the rollback
    # the failure output names returns the code to it too.
    if ! state_write 644 "$SHA_FILE" "$RESTORE_SHA"$'\n'; then
        echo "✗ Could not write $SHA_FILE, the commit a rollback returns to."
        echo "  Nothing has been stopped or migrated. Check free space on $BACKUP_DIR"
        echo "  (df -h $BACKUP_DIR), then run the update again."
        exit 1   # EXIT trap: the service was not stopped; it puts back the code
    fi
    echo "  Rollback target recorded: $RESTORE_SHA"
else
    # No record of the previously deployed version. Writing HEAD here would
    # make rollback-update.sh "roll back" to the very version being installed,
    # so record nothing: the DB restore still works without it.
    if ! state_remove "$SHA_FILE"; then
        echo "✗ Could not remove $SHA_FILE, which names an earlier rollback target."
        echo "  Nothing has been stopped or migrated. Remove it by hand"
        echo "  (sudo rm $SHA_FILE), then run the update again."
        exit 1
    fi
    echo "  ⚠ No record of the previously deployed version — if this update"
    echo "    needs rolling back, rollback-update.sh will restore the database"
    echo "    but cannot switch the code back automatically."
fi

# Bind this attempt's state record to this attempt's dump, so rollback can
# tell which record describes the dump it restores (several attempts can
# share one previously-deployed commit). No record written, no reference:
# rollback then reports the pixi environment and frontend image as unknown.
# A rollback reads it to put back the environment and the frontend image:
# a run that cannot write it, or remove one that names an earlier attempt,
# stops here, before the service is stopped.
if [ -f "$STATE_FILE" ]; then
    if ! state_write 644 "$REF_FILE" "state: $(basename "$STATE_FILE")"$'\n'"dump: $(basename "$DUMP_FILE")"$'\n'; then
        echo "✗ Could not write $REF_FILE, which tells a rollback which"
        echo "  environment and frontend image go with the backup. Nothing has been"
        echo "  stopped or migrated. Check free space on $BACKUP_DIR (df -h $BACKUP_DIR),"
        echo "  then run the update again."
        exit 1
    fi
elif ! state_remove "$REF_FILE"; then
    echo "✗ Could not remove $REF_FILE, which describes an earlier update. Nothing"
    echo "  has been stopped or migrated. Remove it by hand (sudo rm $REF_FILE), then"
    echo "  run the update again."
    exit 1
fi

# Retention: keep only the newest $KEEP_DUMPS dumps, and the one the default
# rollback takes (prune_dumps).
echo "→ Pruning old backups (keeping newest $KEEP_DUMPS)..."
prune_dumps
echo ""

# ---------------------------------------------------------------------------
# 6. Stop the service. From HERE the EXIT trap restores the previous version
#    and starts it on any failure. (The db container — whether it was already up under the service
#    or started by us for the backup — is stopped by systemd's stop path via
#    docker compose; we bring it back for the migration below.)
# ---------------------------------------------------------------------------
echo "→ Stopping service to apply migrations..."
SERVICE_STOPPED=1
mark_update_page
systemctl stop captua 2>/dev/null || true
# systemd runs ExecStop (stop.sh) only for an ACTIVE unit. If captua was already
# failed or inactive, the containers can still be up under their
# restart: unless-stopped policy — so tear down explicitly here.
# --remove-orphans also clears containers whose service no longer exists in
# the compose files; without it a stale container keeps an endpoint on the
# project network and wedges every later network operation (NEH-214).
$COMPOSE down --remove-orphans
assert_stack_gone
# assert_stack_gone sees only Docker. The backend runs natively, and one that
# survived the stop could reconnect once the db is back and write after the
# backup below, and a restore would then discard those writes. So the stop has
# to be confirmed (unit inactive or failed, no main PID, no uvicorn) before
# any backup or migration; otherwise abort here, with the database untouched.
if ! wait_backend_stopped; then
    echo "✗ The backend did not stop: captua is still active, or a"
    echo "  'uvicorn app.main:app' process survives (systemctl status captua; pgrep -af uvicorn)."
    echo "  Aborting before the backup and the migration; the database is untouched."
    exit 1   # EXIT trap: no migration ran, so it restores code and image and starts the previous version
fi
# The stack is down: the update page answers on port 80 until the start.
show_update_page
echo ""
fail_point stopped

# ---------------------------------------------------------------------------
# 6b. Unit name, second half: rename digitool to captua, keeping
#     digitool.local as an alias (scripts/provision-hostname.sh). Here, with
#     the stack stopped, because it rewrites .env (HOST_IP, CORS_ORIGINS),
#     which only a start reads. Only a unit named digitool with
#     HOST_IP=digitool.local is renamed; it checks that both names resolve
#     and undoes itself if they do not.
#
#     Never fatal: a unit that keeps the name digitool works, and the guard
#     below keeps an unexpected exit status from reaching the EXIT trap. A
#     failure later in this update restores the previous code but not the
#     name, and the previous code works under it: its frontend calls
#     http://${HOST_IP}/api, captua.local now, and CORS_ORIGINS lists both
#     names.
# ---------------------------------------------------------------------------
if ! "$SCRIPT_DIR/provision-hostname.sh" --switch --advisory; then
    echo "⚠ The rename to captua did not finish; the unit keeps its current name."
fi
echo ""

# ---------------------------------------------------------------------------
# 7. Apply DB migrations.
# ---------------------------------------------------------------------------
echo "→ Starting database for migrations..."
$COMPOSE up -d db

echo "  Waiting for PostgreSQL to be ready..."
for i in $(seq 1 30); do
    if $COMPOSE exec -T db pg_isready -U "$DATABASE_USER" -d "$DATABASE_NAME" >/dev/null 2>&1; then
        echo "  Database ready."
        break
    fi
    if [ "$i" -eq 30 ]; then
        echo "✗ Database did not become ready after 60s."
        exit 1   # EXIT trap restores the previous version
    fi
    sleep 2
done

# The backup a failed update restores, taken now that nothing writes: the
# backend is stopped and only the db container runs. Through take_dump, as
# the trial dump in step 5, bound to the same commit.
RESTORE_DUMP="$(dump_name "$(date +%Y%m%d-%H%M%S)" "$DUMP_BIND")"
if [ "$RESTORE_DUMP" = "$DUMP_FILE" ]; then
    RESTORE_DUMP="$(dump_name "$(date +%Y%m%d-%H%M%S)-stopped" "$DUMP_BIND")"
fi
echo "→ Backing up the database with the backend stopped, to:"
echo "    $RESTORE_DUMP"
DUMP_STARTED_AT="$(date +%s)"
if ! take_dump "$RESTORE_DUMP"; then
    echo "  Refusing to migrate without a real backup."
    exit 1   # EXIT trap: no migration ran, so the database is untouched
fi
RESTORE_DUMP_BYTES="$DUMP_TAKEN_BYTES"
RESTORE_DUMP_VERIFIED=1
echo "  ✓ Backup written (${RESTORE_DUMP_BYTES} bytes, $(( $(date +%s) - DUMP_STARTED_AT ))s)."
# It replaces the trial dump: rollback-update.sh takes the newest dump and the
# one pre-update-ref names, and both must now be this one.
if [ -f "$STATE_FILE" ]; then
    if ! state_write 644 "$REF_FILE" "state: $(basename "$STATE_FILE")"$'\n'"dump: $(basename "$RESTORE_DUMP")"$'\n'; then
        echo "✗ Could not write $REF_FILE, which tells a rollback which"
        echo "  environment and frontend image go with the backup. Nothing has been"
        echo "  migrated. Check free space on $BACKUP_DIR (df -h $BACKUP_DIR), then run"
        echo "  the update again."
        exit 1   # EXIT trap: no migration ran, so it restores code and image and starts the previous version
    fi
fi
rm -f "$DUMP_FILE"
DUMP_FILE="$RESTORE_DUMP"
fail_point dumped

echo "→ Applying migrations..."
cd "$PROJECT_ROOT/backend"
# Checked again: nothing may have started a backend since the backup.
if ! wait_backend_stopped; then
    echo "✗ A backend is running again; aborting before the migration. The"
    echo "  database is untouched."
    exit 1
fi
# Set before the call: a migration that fails part-way can leave the database
# changed, and the restore then loads this run's dump. The record goes down
# first, for a run killed during the migration: until this update either
# succeeds or restores the database, code and database may not agree. In a
# crossed install the record is the crossing record, at migrating, naming
# the verified dump.
if [ "$CROSSED" -eq 1 ]; then
    if ! crossing_set_phase migrating "$RESTORE_DUMP"; then
        echo "  Not migrating without it."
        exit 1
    fi
elif [ "$RENAMED" -eq 1 ]; then
    # After the rename phase the record is the rename record, at migrating,
    # naming the verified dump; the start flag is set already (finish).
    if ! rename_set_install migrating "$RESTORE_DUMP"; then
        echo "  Not migrating without it."
        exit 1
    fi
elif ! write_unresolved_marker migrated-not-restored; then
    # Nothing has been migrated: whatever of the record and the flag went
    # down would only keep the previous version from starting again.
    clear_unresolved_marker
    echo "✗ Could not write $UNRESOLVED_FILE with its start flag and drop-in;"
    echo "  not migrating without them."
    exit 1
else
    # The record and the flag are on disk already (state_write); the drop-in
    # is not written durably. One sync before the migration, so that a power
    # cut during it finds all three.
    sync
fi
MIGRATION_STARTED=1
run_as_user "$PIXI_BIN" run db-upgrade
cd "$PROJECT_ROOT"
echo ""
# The revision the database is now at, for the record a later failure writes.
MIGRATED_REVISION="$($COMPOSE exec -T db psql -U "$DATABASE_USER" -d "$DATABASE_NAME" -Atc 'SELECT version_num FROM alembic_version' 2>/dev/null | tr '\n' ' ' | sed 's/ *$//' || true)"
fail_point migrate

echo "→ Stopping database..."
$COMPOSE down --remove-orphans
assert_stack_gone
echo ""

# ---------------------------------------------------------------------------
# 8. Restart the service on the new version.
# ---------------------------------------------------------------------------
# The migration finished and the database is at the new version's head, with
# the new code checked out: the two agree, so the start flag goes. Before it
# does, the record is rewritten to what a run cut off from here on leaves:
# the new version started (or about to), possibly serving, possibly holding
# new data. It stays until the new version is healthy.
# In a crossed install the crossing record goes to starting, then the flag
# is removed, both durably; from here a reboot can start the new version
# (the accepted limit, see crossing_check's rules).
if [ "$CROSSED" -eq 1 ]; then
    if ! crossing_set_phase starting; then
        echo "  Not starting the new version."
        exit 1
    fi
    if ! state_remove "$UNRESOLVED_FLAG"; then
        echo "✗ Could not remove $UNRESOLVED_FLAG; not starting the new version."
        exit 1
    fi
elif [ "$RENAMED" -eq 1 ]; then
    if ! rename_set_install starting; then
        echo "  Not starting the new version."
        exit 1
    fi
    if ! state_remove "$UNRESOLVED_FLAG"; then
        echo "✗ Could not remove $UNRESOLVED_FLAG; not starting the new version."
        exit 1
    fi
else
    if ! write_unresolved_marker started-failed; then
        echo "✗ Could not rewrite $UNRESOLVED_FILE; not starting the new version."
        exit 1   # EXIT trap: the migration ran, so it restores code and database
    fi
    rm -f "$UNRESOLVED_FLAG" 2>/dev/null || true
fi
echo "→ Starting service..."
NEW_STARTED_AT="$(date +%s)"
end_update_page
systemctl start captua
fail_point started
echo "  Waiting up to ${HEALTH_TIMEOUT}s for the backend to answer /health..."
if wait_for_health "$HEALTH_TIMEOUT"; then
    end_nginx_page
    NEW_SERVED=1
    echo "  Service running and the backend answers /health ✓"
    fail_point served
else
    echo "✗ The new version did not come up: the backend did not answer /health"
    echo "  within ${HEALTH_TIMEOUT}s."
    exit 1   # EXIT trap restores the previous version
fi
echo ""

# A crossed install's success, in order: last-deployed-SHA, then the
# checkpointed phase (the checkpoint is both, on disk), then the frontend
# record, then the crossing record removed. A failure after the checkpoint
# ends the run with the version running (crossed_on_exit).
if [ "$CROSSED" -eq 1 ]; then
    if ! state_write 644 "$LAST_DEPLOYED_SHA_FILE" "$CURRENT_SHA"$'\n'; then
        echo "✗ Could not write $LAST_DEPLOYED_SHA_FILE."
        exit 1
    fi
    crossing_set_phase checkpointed || exit 1
    # The finishing run's rule (crossing_check, checkpointed): the crossing
    # record goes only once last-deployed-frontend names the running image.
    # An image that cannot be read ends the run here, past the checkpoint:
    # crossed_on_exit leaves the version running and the record at
    # checkpointed, and the next run completes it.
    DEPLOYED_IMAGE="$(frontend_image_id || true)"
    if [ -z "$DEPLOYED_IMAGE" ]; then
        echo "✗ The running frontend image could not be read, so it cannot be recorded in"
        echo "  $LAST_DEPLOYED_FRONTEND_FILE; the crossing record is kept."
        exit 1
    fi
    if ! state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $CURRENT_SHA"$'\n'"image: $DEPLOYED_IMAGE"$'\n'; then
        echo "✗ Could not write $LAST_DEPLOYED_FRONTEND_FILE."
        exit 1
    fi
    if ! crossing_record_remove; then
        echo "✗ Could not remove the crossing record $CROSS_RECORD."
        exit 1
    fi
    echo "→ The crossing is complete: the crossing record ($CROSS_RECORD) is removed."
    echo ""
# After the rename phase: last-deployed-SHA, then the record's install line
# at done, both durable, then the frontend record.
elif [ "$RENAMED" -eq 1 ]; then
    if ! state_write 644 "$LAST_DEPLOYED_SHA_FILE" "$CURRENT_SHA"$'\n'; then
        echo "✗ Could not write $LAST_DEPLOYED_SHA_FILE."
        exit 1
    fi
    rename_set_install done || exit 1
    DEPLOYED_IMAGE="$(frontend_image_id || true)"
    if [ -z "$DEPLOYED_IMAGE" ] || ! state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $CURRENT_SHA"$'\n'"image: $DEPLOYED_IMAGE"$'\n'; then
        rm -f "$LAST_DEPLOYED_FRONTEND_FILE" || true
    fi
    RENAMED=0
# Success: record this commit as the last good deploy, and disarm the trap.
# Never write "unknown" — that would destroy a valid record (from
# provisioning or a previous update) and break the next rollback.
elif [ "$CURRENT_SHA" != "unknown" ]; then
    # Without it the next update would take the previous version as the one
    # to restore, over this version's database: the run stops, with the
    # record kept, as after any failure once the new version has started.
    if ! state_write 644 "$LAST_DEPLOYED_SHA_FILE" "$CURRENT_SHA"$'\n'; then
        echo "✗ Could not write $LAST_DEPLOYED_SHA_FILE, the record of the version"
        echo "  deployed. Check free space on $BACKUP_DIR (df -h $BACKUP_DIR)."
        exit 1
    fi
    # Immediately after: from here the deploy record names what is running.
    clear_unresolved_marker
    # Record the image that is serving now, against this commit, where the
    # provenance is known. Best-effort: a missing record only makes a later
    # rollback report the image as unknown, and the version is serving.
    DEPLOYED_IMAGE="$(frontend_image_id || true)"
    if [ -z "$DEPLOYED_IMAGE" ] || ! state_write 644 "$LAST_DEPLOYED_FRONTEND_FILE" "sha: $CURRENT_SHA"$'\n'"image: $DEPLOYED_IMAGE"$'\n'; then
        state_remove "$LAST_DEPLOYED_FRONTEND_FILE" 2>/dev/null || rm -f "$LAST_DEPLOYED_FRONTEND_FILE" || true
        echo "  ⚠ The frontend image serving $CURRENT_SHA could not be recorded in"
        echo "    $LAST_DEPLOYED_FRONTEND_FILE; a rollback to it will leave the image as it is."
    fi
else
    echo "⚠ Could not resolve the installed commit; last-deployed-SHA left unchanged."
fi
# The record written before the migration: code and database now agree, on
# the version recorded as deployed (cleared above, with the deploy record;
# again here for a commit that could not be resolved). A crossed install
# wrote none, and its flag is already gone.
[ "$CROSSED" -eq 1 ] || clear_unresolved_marker
UPDATE_OK=1
SERVICE_STOPPED=0

relaunch_kiosk "the new version's address"

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------
echo "=========================================="
echo " Update complete!"
echo "=========================================="
echo ""
echo "  Now running version: $CURRENT_SHA"
echo "  A pre-update backup was saved at:"
echo "    $DUMP_FILE"
if [ "$CROSSED" -eq 1 ]; then
    echo "  The previous checkout, before the merge, is kept at:"
    echo "    $CROSS_PRE_DIR"
    echo "  Once a crossing is complete there is no rollback across the merge:"
    echo "  a problem with this version is fixed with a later update."
elif [ "$RENAME_CHANGED" -eq 1 ]; then
    echo "  This update moved the unit to the captua names (record: $RENAME_RECORD)."
    echo "  rollback-update.sh moves it back to the dtk names and restores the database"
    echo "  from before this update; it needs the internet to do so."
else
    echo "  If something looks wrong, you can roll back with:"
    echo "    sudo $SCRIPT_DIR/rollback-update.sh"
fi
echo ""
echo "  Frontend: http://localhost (nginx), or http://$(hostname 2>/dev/null || echo captua).local from the network"
echo "  Backend:  http://localhost:8000/health"
echo "  Logs:     journalctl -u captua -f"
echo ""
