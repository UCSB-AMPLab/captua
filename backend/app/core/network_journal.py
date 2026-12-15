# Version: 0.5.0
"""What wpa_supplicant's journal says about a Wi-Fi join (NEH-253).

classify reads wpa_supplicant's journal lines during and after a join
(app.core.network.join) and names its failure: a certificate error or
MSCHAPv2's error 691 at once, a weaker failure line (_SOFT) on its second
occurrence, counting only the lines of this join after its first attempt on
the target SSID (_this_join, _attempt_ssid). _problem builds the problem
dict every join outcome carries. Reading the journal itself (_journal) is in
app.core.network, since it runs a command.

Its tests are in backend/tests/unit (test_network_core.py); run them with
pytest from backend/.
"""

import re
from typing import Optional


# ---------------------------------------------------------------------------
# Join: the journal
# ---------------------------------------------------------------------------

# The prefix of `journalctl -o short-precise` ("Nov 11 09:43:23.740977 host ident[pid]: ")
# and of `-o short-unix` ("1794419003.740977 host ident[pid]: ", whose epoch is kept).
_JOURNAL_PREFIX = re.compile(r"^[A-Z][a-z]{2} [ \d]?\d \d{2}:\d{2}:\d{2}(?:\.\d+)? \S+ [^\s:\[]+(?:\[\d+\])?: ")


_UNIX_PREFIX = re.compile(r"^(\d+(?:\.\d+)?) \S+ [^\s:\[]+(?:\[\d+\])?: ")


_PEER_CERT = re.compile(r"^CTRL-EVENT-EAP-PEER-CERT depth=0 subject='(.*)' hash=([0-9a-fA-F]+)")


_PEER_ALT = re.compile(r"^CTRL-EVENT-EAP-PEER-ALT depth=0 (.*)$")


_CERT_ERR = re.compile(r"err='(.*)'\s*$")


def _message(line: str) -> tuple[Optional[float], str]:
    """(epoch, message) of one journal line; the epoch only for `-o short-unix` lines."""
    line = line.rstrip("\n")
    unix = _UNIX_PREFIX.match(line)
    if unix:
        return float(unix.group(1)), line[unix.end():]
    return None, _JOURNAL_PREFIX.sub("", line, count=1)


def _this_join(lines: list[str], device: str, since: Optional[float]) -> list[str]:
    """The message bodies for `device` that can belong to this join.

    A line stamped before `since` is dropped: journalctl's `--since` is
    truncated to the second, and missing a line is better than counting a
    stale one. Everything up to and including the first
    `CTRL-EVENT-DISCONNECTED ... locally_generated=1` is dropped too: that
    line is the previous connection being taken down by `connection up`, as
    each bench capture begins with it, and the lines before it, an anchor on
    the same SSID among them, are the old profile's.

    Still possible: when no local disconnect appears (the device was idle,
    or the previous connection had already dropped and NetworkManager was
    retrying it), a line of the previous profile stamped at or after
    `since` is counted; lines without a timestamp (`-o cat`,
    `-o short-precise`, which the join does not read) are not filtered by
    time at all; and a locally generated disconnect inside this join's own
    attempts discards this join's earlier lines, so the outcome degrades to
    timeout or failed.
    """
    prefix = f"{device}: "
    bodies = []
    for raw in lines:
        stamp, message = _message(raw)
        if not message.startswith(prefix):
            continue
        if since is not None and stamp is not None and stamp < since:
            continue
        bodies.append(message[len(prefix):])
    for i, body in enumerate(bodies):
        if body.startswith("CTRL-EVENT-DISCONNECTED") and "locally_generated=1" in body:
            return bodies[i + 1:]
    return bodies


# An attempt on a network: "SME: Trying to authenticate with <bssid> (SSID='<ssid>' freq=<n> MHz)"
# and "Trying to associate with <bssid> (SSID='<ssid>' freq=<n> MHz)", as in the bench
# captures; "Trying to associate with SSID '<ssid>'" is wpa_supplicant's form without a BSSID.
_ATTEMPT = re.compile(r"^(?:SME: )?Trying to (?:authenticate|associate) with "
                      r"(?:\S+ \(SSID='(?P<a>.*)' freq=\d+ MHz\)|SSID '(?P<b>.*)')$")


_TEMP_DISABLED_SSID = re.compile(r'^CTRL-EVENT-SSID-TEMP-DISABLED id=\d+ ssid="(.*)" auth_failures=')


# Lines that can come from causes other than a wrong secret: a reason-15
# disconnect at weak signal prints the 4-Way Handshake line, for instance.
# Each decides on its second occurrence for this join.
# (marker, also required, outcome). SAE prints neither of the PSK lines on a
# wrong password: the unit printed `CTRL-EVENT-AUTH-REJECT <bssid> auth_type=3
# auth_transaction=2 status_code=1` for each attempt, then reason=CONN_FAILED.
_SOFT = (
    ("CTRL-EVENT-EAP-FAILURE", None, "wrong_credentials"),
    ("reason=AUTH_FAILED", None, "wrong_credentials"),
    ("4-Way Handshake failed", None, "wrong_password"),
    ("reason=WRONG_KEY", None, "wrong_password"),
    ("CTRL-EVENT-AUTH-REJECT", "auth_type=3", "wrong_password"),
)


def _wpa_ssid_text(ssid: str) -> str:
    """An SSID as wpa_supplicant prints it (its printf_encode).

    The double quote and the backslash are escaped with a backslash; ESC,
    newline, carriage return and tab are written as backslash-e, -n, -r and
    -t; other bytes outside printable ASCII as backslash-x and two hex digits.
    """
    named = {0x22: '\\"', 0x5C: "\\\\", 0x1B: "\\e", 0x0A: "\\n", 0x0D: "\\r", 0x09: "\\t"}
    out = []
    for byte in ssid.encode("utf-8"):
        if byte in named:
            out.append(named[byte])
        elif 32 <= byte <= 126:
            out.append(chr(byte))
        else:
            out.append(f"\\x{byte:02x}")
    return "".join(out)


def classify(lines: list[str], device: str, ssid: str, *, final: bool = False,
             since: Optional[float] = None) -> Optional[dict]:
    """The failure of this join in wpa_supplicant lines, or None.

    Accepts `-o cat`, `-o short-precise` and `-o short-unix` lines; only
    messages that begin with "<device>: " and that _this_join keeps count,
    and only after the first attempt on `ssid`
    ("Trying to authenticate/associate with ... SSID='<ssid>'"): the journal
    window opens just before `connection up`, truncated to the second, so it
    can hold lines of the connection that was active before (see
    _this_join). Before that anchor nothing is
    decisive. A CTRL-EVENT-SSID-TEMP-DISABLED line naming another network is
    ignored.

    Definitive, at the first occurrence: a certificate error (domain suffix
    mismatch -> server_name_mismatch, any other -> server_not_trusted, with
    the server's depth-0 certificate of that attempt) and MSCHAPv2's error
    691 (wrong_credentials). A certificate error outranks the EAP-FAILURE
    that follows it.

    Weaker (_SOFT): CTRL-EVENT-EAP-FAILURE and reason=AUTH_FAILED
    (wrong_credentials), "4-Way Handshake failed" and reason=WRONG_KEY
    (wrong_password), and for SAE CTRL-EVENT-AUTH-REJECT with auth_type=3
    (wrong_password) decide when the same line occurs a second time. One
    failed PSK attempt prints both of its lines once, so it is not decisive.
    A weaker line that reaches its second occurrence is not returned at
    once: the rest of the lines are read first, and CTRL-EVENT-CONNECTED
    clears the counts and any such outcome: a failure followed by a
    connection is a join, not a failure. The outcome still standing at the
    end is returned, with or without `final`; of two, the one that reached
    its second occurrence first. A definitive line still returns at once.

    With `final` (nmcli has ended without joining), a weaker line seen once
    since the last CTRL-EVENT-CONNECTED is the outcome as well.
    """
    target = _wpa_ssid_text(ssid)
    anchored = False
    server: Optional[dict] = None
    soft = _SoftLines()
    for body in _this_join(lines, device, since):
        if not anchored:
            if _attempt_ssid(body) == target:
                anchored = True
            continue
        if body.startswith("CTRL-EVENT-EAP-STARTED"):
            server = None
            continue
        if body.startswith("CTRL-EVENT-CONNECTED"):
            soft = _SoftLines()
            continue
        if _other_network_disabled(body, target):
            continue
        is_certificate, server = _certificate_line(body, server)
        if is_certificate:
            continue
        definitive = _definitive(body, server)
        if definitive is not None:
            return definitive
        soft.see(body)
    return soft.outcome(final)


def _attempt_ssid(body: str) -> Optional[str]:
    """The SSID of an attempt line (_ATTEMPT), as wpa_supplicant prints it; None for any other line."""
    attempt = _ATTEMPT.match(body)
    if not attempt:
        return None
    return attempt.group("a") if attempt.group("a") is not None else attempt.group("b")


def _other_network_disabled(body: str, target: str) -> bool:
    """A CTRL-EVENT-SSID-TEMP-DISABLED line naming a network other than `target`."""
    disabled = _TEMP_DISABLED_SSID.match(body)
    return bool(disabled and disabled.group(1) != target)


def _certificate_line(body: str, server: Optional[dict]) -> tuple[bool, Optional[dict]]:
    """Whether `body` is a line of the server's depth-0 certificate, and the server once it is read.

    The certificate line starts a new server; each alternative name line
    adds a name, without its `DNS:` prefix, to the server read so far.
    """
    cert = _PEER_CERT.match(body)
    if cert:
        return True, {"subject": cert.group(1), "names": [], "hash": cert.group(2)}
    alt = _PEER_ALT.match(body)
    if alt:
        if server is not None:
            name = alt.group(1)
            server["names"].append(name[4:] if name.startswith("DNS:") else name)
        return True, server
    return False, server


def _definitive(body: str, server: Optional[dict]) -> Optional[dict]:
    """The outcome of a line that decides at its first occurrence (see classify), or None."""
    if body.startswith("CTRL-EVENT-EAP-TLS-CERT-ERROR"):
        if "err='Domain suffix mismatch'" in body:
            return {"code": "server_name_mismatch", "detail": None, "server": server}
        err = _CERT_ERR.search(body)
        return {"code": "server_not_trusted", "detail": err.group(1) if err else None, "server": server}
    if body.startswith("EAP-MSCHAPV2: failure message") and "error 691" in body:
        return _problem("wrong_credentials")
    return None


class _SoftLines:
    """The weaker lines (_SOFT) of a join since its last CTRL-EVENT-CONNECTED, as classify counts them."""

    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.first: Optional[str] = None
        self.decided: Optional[str] = None

    def see(self, body: str) -> None:
        """Count the first _SOFT marker `body` carries; its second occurrence decides, unless one has already."""
        for marker, required, code in _SOFT:
            if marker in body and (required is None or required in body):
                self.counts[marker] = self.counts.get(marker, 0) + 1
                if self.counts[marker] >= 2 and self.decided is None:
                    self.decided = code
                if self.first is None:
                    self.first = code
                return

    def outcome(self, final: bool) -> Optional[dict]:
        """The decided outcome; with `final`, else the first weaker line seen; else None."""
        if self.decided is not None:
            return _problem(self.decided)
        if final and self.first is not None:
            return _problem(self.first)
        return None


def _problem(code: str) -> dict:
    return {"code": code, "detail": None, "server": None}
