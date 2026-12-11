#!/bin/bash
# install-system-helper.sh — install the privileged helper and the sudoers
# entry through which the backend runs it. Idempotent: safe to re-run.
#
# The sudoers entry lets pi run /usr/local/bin/captua-system-helper as root
# without a password. The helper validates its arguments and confines all
# effects to /var/lib/captua/mounts, and the backend runs mount, umount, mkdir
# and chown only through it, so the values in a request to the backend cannot
# make the unit mount or chown an arbitrary path (see the threat model in
# captua-system-helper). The entry does not limit pi: units keep the
# passwordless sudo for every command that Raspberry Pi OS gives pi, so code
# already running as pi can act as root without the helper.
#
# It also installs the update page the helper serves during an update
# (scripts/update-page) into /usr/local/share/captua-update-page, and the
# captua.service drop-in (scripts/captua-update-page.conf) that stops that page
# before every start of captua.
#
# Called by setup.sh, install-service.sh and update.sh; can also be run standalone:
#   sudo ./scripts/install-system-helper.sh
#
# Version: 0.1.0-beta

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

HELPER_SRC="$SCRIPT_DIR/captua-system-helper"
HELPER_DST="/usr/local/bin/captua-system-helper"
SUDOERS_DST="/etc/sudoers.d/captua-system-helper"

if [ ! -f "$HELPER_SRC" ]; then
    echo "✗ Helper source not found: $HELPER_SRC"
    exit 1
fi

echo "→ Installing privileged helper..."
install -o root -g root -m 0755 "$HELPER_SRC" "$HELPER_DST"
echo "  $HELPER_DST  ✓"

echo "→ Enforcing root-owned mounts root..."
# OWNERSHIP INVARIANT: /var/lib/captua/mounts must be root-owned, mode 0755,
# with the helper as the only writer beneath it. If it were pi-writable, a
# validated mountpoint could be swapped for a symlink between the helper's
# realpath check and mount(8) (TOCTOU), and the helper would mount the drive
# wherever the symlink leads. Root ownership keeps what the helper validated
# the same as what it acts on, for the arguments the backend passes; it does
# not hold back code already running as pi, which has sudo for every command
# and so is already root. This runs after setup.sh's blanket chown of
# /var/lib/captua (section 2b follows section 2), so it wins. The backend must not create
# or remove anything under this directory — the helper owns that lifecycle.
install -d -o root -g root -m 0755 /var/lib/captua/mounts
echo "  /var/lib/captua/mounts (root:root 0755)  ✓"

echo "→ Configuring the sudoers rule for the helper..."
# Write to a temp file and validate with visudo BEFORE moving into place. A
# malformed file in /etc/sudoers.d bricks sudo for the whole machine, so this
# check is non-negotiable.
SUDOERS_TMP="$(mktemp)"
trap 'rm -f "$SUDOERS_TMP"' EXIT
cat > "$SUDOERS_TMP" << 'EOF'
# Digitization Toolkit — the backend's entry point for privileged operations.
# The helper validates the devices and paths the backend passes and confines
# its effects to /var/lib/captua/mounts. This rule does not limit what pi can
# run as root: pi keeps passwordless sudo for every command.
Defaults:pi !requiretty
pi ALL=(root) NOPASSWD: /usr/local/bin/captua-system-helper
EOF

if ! visudo -c -f "$SUDOERS_TMP" >/dev/null; then
    echo "✗ Generated sudoers file failed validation; not installing."
    exit 1
fi

install -o root -g root -m 0440 "$SUDOERS_TMP" "$SUDOERS_DST"
echo "  $SUDOERS_DST  ✓"

echo "→ Installing the update page..."
# The page the helper's update-page-start serves on port 80 while the stack is
# down for an update, and its server. Installed root's, outside the checkout,
# which an update rewrites and pi owns; the helper copies the page from here
# into /run. The page is a courtesy: a failure here warns and does not fail
# the install or the update that runs it.
PAGE_SRC="$SCRIPT_DIR/update-page"
PAGE_DST="/usr/local/share/captua-update-page"
if [ -f "$PAGE_SRC/index.html" ] && [ -f "$PAGE_SRC/serve.py" ] \
    && install -o root -g root -m 0755 -d "$PAGE_DST" \
    && install -o root -g root -m 0644 "$PAGE_SRC/index.html" "$PAGE_DST/index.html" \
    && install -o root -g root -m 0644 "$PAGE_SRC/serve.py" "$PAGE_DST/serve.py"; then
    echo "  $PAGE_DST  ✓"
else
    echo "  ⚠ Could not install the update page from $PAGE_SRC; updates will"
    echo "    leave port 80 empty while the stack is down."
fi

echo "→ Installing the update page's stop before every start of captua..."
# A drop-in for captua.service: ExecStartPre runs update-page-stop, as root, on
# every start of captua (by update.sh, a rollback, systemd's own restart or by
# hand), so the page never holds port 80 against nginx, whichever start.sh
# the checkout has. Outside the checkout, like the helper. Non-fatal, and
# without systemd (a test, a build machine) the reload is skipped.
DROPIN_DIR="/etc/systemd/system/captua.service.d"
if install -o root -g root -m 0755 -d "$DROPIN_DIR" \
    && install -o root -g root -m 0644 "$SCRIPT_DIR/captua-update-page.conf" "$DROPIN_DIR/update-page.conf"; then
    echo "  $DROPIN_DIR/update-page.conf  ✓"
    if command -v systemctl >/dev/null 2>&1; then
        systemctl daemon-reload || echo "  ⚠ systemctl daemon-reload failed; the drop-in applies after the next reload."
    fi
else
    echo "  ⚠ Could not install $DROPIN_DIR/update-page.conf."
fi
