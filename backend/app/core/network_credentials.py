# Version: 0.5.0
"""A Wi-Fi join request's checks, and how its credentials reach nmcli (NEH-253).

join_problems gives the refusal codes of a join request (app.core.network.
claim_join); enterprise_args builds the `nmcli connection add` arguments of
a WPA2-Enterprise profile, which always validate the server's certificate
and name; _secrets_text builds the passwd-file lines `nmcli connection up`
reads on stdin, each value encoded by _passwd_file_value. Nothing here runs
a command; the join itself, and the rest of the profile's argv
(_profile_args), are in app.core.network.

Its tests are in backend/tests/unit (test_network_core.py); run them with
pytest from backend/.
"""

import re
from typing import Optional


# Labels of letters, digits and inner hyphens; at least two; the last not all digits.
_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"


_HOSTNAME = re.compile(rf"{_LABEL}(?:\.{_LABEL})+")


# A secret or identity with one of these would end its passwd-file line early.
_LINE_BREAKS = ("\n", "\r", "\x00")


# ---------------------------------------------------------------------------
# Join: validation and profile arguments
# ---------------------------------------------------------------------------

def _valid_server_name(server_name: Optional[str]) -> bool:
    if not server_name or _HOSTNAME.fullmatch(server_name) is None:
        return False
    # An all-digit last label is an IP address, not a server name.
    return not server_name.rsplit(".", 1)[1].isdigit()


def _inner_method(method: str, inner_method: Optional[str]) -> str:
    if inner_method:
        return inner_method
    return "mschapv2" if method == "peap" else "pap"


def _has_line_break(value: str) -> bool:
    return any(c in value for c in _LINE_BREAKS)


def _has_control_character(value: str) -> bool:
    """An ASCII control character (below 32, or 127). wpa_supplicant refuses
    such a WPA2/WPA3 passphrase ("Invalid passphrase character" on the unit,
    for a leading tab), so the join could never succeed. 802.1X passwords
    are not held to this: a leading tab in a PEAP password joined."""
    return any(ord(c) < 32 or ord(c) == 127 for c in value)


def join_problems(*, ssid: str, security: str, password: Optional[str], identity: Optional[str],
                  method: Optional[str], inner_method: Optional[str], server_name: Optional[str],
                  anonymous_identity: Optional[str] = None) -> list[str]:
    """The refusal codes of a join request, in a fixed order; empty when it may run."""
    problems = []
    if not ssid or len(ssid.encode("utf-8")) > 32 or _has_line_break(ssid):
        problems.append("ssid_invalid")
    if security == "password":
        problems += _password_problems(password)
    elif security == "enterprise":
        problems += _enterprise_problems(password=password, identity=identity, method=method,
                                         inner_method=inner_method, server_name=server_name,
                                         anonymous_identity=anonymous_identity)
    return problems


def _password_problems(password: Optional[str]) -> list[str]:
    """join_problems for a WPA2/WPA3 password."""
    if not password:
        return ["password_required"]
    if _has_control_character(password):
        return ["password_invalid"]
    if not 8 <= len(password.encode("utf-8")) <= 63:
        return ["password_length"]
    return []


def _enterprise_problems(*, password: Optional[str], identity: Optional[str], method: Optional[str],
                         inner_method: Optional[str], server_name: Optional[str],
                         anonymous_identity: Optional[str]) -> list[str]:
    """join_problems for WPA2-Enterprise, in join_problems' order."""
    problems = []
    if not password:
        problems.append("password_required")
    elif _has_line_break(password):
        problems.append("password_invalid")
    if not identity:
        problems.append("identity_required")
    elif _has_line_break(identity):
        problems.append("identity_invalid")
    if anonymous_identity and _has_line_break(anonymous_identity):
        problems.append("anonymous_identity_invalid")
    if method is None:
        problems.append("method_required")
    if not server_name:
        problems.append("server_name_required")
    elif not _valid_server_name(server_name):
        problems.append("server_name_invalid")
    if method == "peap" and inner_method not in (None, "mschapv2"):
        problems.append("inner_method_invalid")
    return problems


def enterprise_args(*, method: str, inner_method: Optional[str], identity: str,
                    anonymous_identity: Optional[str], server_name: Optional[str]) -> list[str]:
    """The `nmcli connection add` arguments of a WPA2-Enterprise profile.

    Completeness: this is the only function in the backend that emits
    `wifi-sec.key-mgmt wpa-eap`, and every list it returns ends with
    `802-1x.system-ca-certs yes 802-1x.domain-suffix-match <server_name>`.
    It has no parameter, branch or setting that leaves either out, and it
    raises ValueError, before building anything, when server_name is not a
    host name of at least two labels. So no enterprise profile is created
    without validating the server's certificate against the system CA store
    and its name against server_name.

    It takes no password, so it cannot place one in the argv; the password
    goes on stdin (_secrets_text). The identity is in the profile as well as
    on stdin: NetworkManager 1.42 refuses `connection add` for an 802.1X
    profile without `802-1x.identity` ("property is missing"), so it cannot
    travel on stdin alone.
    """
    if not _valid_server_name(server_name):
        raise ValueError("An enterprise profile needs a valid server name.")
    args = ["wifi-sec.key-mgmt", "wpa-eap",
            "802-1x.eap", method,
            "802-1x.phase2-auth", _inner_method(method, inner_method),
            "802-1x.identity", identity]
    if anonymous_identity:
        args += ["802-1x.anonymous-identity", anonymous_identity]
    args += ["802-1x.system-ca-certs", "yes",
             "802-1x.domain-suffix-match", server_name]
    return args


def _secrets_text(*, security: str, password: Optional[str], identity: Optional[str]) -> Optional[str]:
    """The passwd-file lines `nmcli connection up ... passwd-file /dev/stdin` reads; None for an open network.

    WPA2 password networks: `802-11-wireless-security.psk:<password>`. SAE
    (WPA3) networks take their password under the same key, although the
    profile's key-mgmt differs and a wrong SAE password shows in the journal
    differently (classify). Enterprise: `802-1x.identity:<identity>` and
    `802-1x.password:<password>` (nmcli asks for the identity in the file
    even when the profile holds it).

    Every value is encoded by _passwd_file_value, because nmcli's
    passwd-file reader strips unescaped whitespace at both ends of a value
    and treats a backslash as an escape.

    Completeness of "no secret in argv": the password reaches this module
    through join(), and join() passes it to this function only; this
    function's text goes to _command as input_text only, which writes it to
    the child's stdin pipe and never into argv, a log line or an exception.
    _profile_args and enterprise_args take no password parameter; the
    activation, deletion, restore, read and journal argvs are built from
    constants, the device, the SSID and UUIDs. So no code path places the
    password in an argv list. The identity is placed in exactly one argv,
    as the value of `802-1x.identity` in `connection add` (enterprise_args):
    the claim made here is "no password in any argv", not "no identity".

    A value with a line break or NUL would end its line early and could add
    another; such values raise ValueError (join_problems refuses them first).
    """
    if security == "open":
        return None
    if not password or _has_line_break(password):
        raise ValueError("The password cannot be passed to nmcli.")
    if security == "password":
        return f"802-11-wireless-security.psk:{_passwd_file_value(password)}\n"
    if security == "enterprise":
        if not identity or _has_line_break(identity):
            raise ValueError("The identity cannot be passed to nmcli.")
        return (f"802-1x.identity:{_passwd_file_value(identity)}\n"
                f"802-1x.password:{_passwd_file_value(password)}\n")
    raise ValueError("Unknown security kind.")


_EDGE_WHITESPACE = (" ", "\t")


def _passwd_file_value(value: str) -> str:
    """One value as nmcli's passwd-file reader gives it back unchanged.

    Each backslash is doubled, and each leading and each trailing space or
    tab gets a backslash before it; interior spaces and colons are left as
    they are. This is the encoding the unit accepted on NetworkManager 1.42
    (a PSK with a leading space, a trailing space, or a backslash, each
    joined and saved at its own length); the reader did not otherwise
    transform interior characters there. Unescaped, those three PSKs were
    changed and the joins failed as wrong_password.
    """
    value = value.replace("\\", "\\\\")
    lead = len(value) - len(value.lstrip("".join(_EDGE_WHITESPACE)))
    if lead == len(value):
        return "".join("\\" + c for c in value)
    trail = len(value) - len(value.rstrip("".join(_EDGE_WHITESPACE)))
    middle = value[lead:len(value) - trail]
    return ("".join("\\" + c for c in value[:lead]) + middle
            + "".join("\\" + c for c in value[len(value) - trail:]))
