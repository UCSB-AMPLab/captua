# Version: 0.5.0
"""nmcli's terse output (`nmcli -t`), read (NEH-253).

split_terse splits a line of tabular output on its unescaped colons;
parse_fields reads multiline output (`NAME:value` lines) into
{NAME: [values]}; _lines takes off only the line terminator; _value,
_values and _ssid_value read single fields. Nothing here runs a command;
the commands are in app.core.network.

Its tests are in backend/tests/unit (test_network_core.py); run them with
pytest from backend/.
"""

import re
from typing import Optional


# ---------------------------------------------------------------------------
# Terse output
# ---------------------------------------------------------------------------

def split_terse(line: str, maxsplit: int = -1) -> list[str]:
    """Split one line of tabular `nmcli -t` output on unescaped colons.

    In tabular output (`device status`, `connection show`, `device wifi
    list`) nmcli writes `:` inside a value as `\\:` and `\\` as `\\\\`;
    every field is unescaped. With maxsplit, at most that many splits are
    made and the rest, unescaped too, is the last field. Multiline output
    (`connection show <id>`, `device show`) is not escaped: parse_fields
    reads it."""
    fields, current, i = [], [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            current.append(line[i + 1])
            i += 2
            continue
        if c == ":" and (maxsplit < 0 or len(fields) < maxsplit):
            fields.append("".join(current))
            current = []
        else:
            current.append(c)
        i += 1
    fields.append("".join(current))
    return fields


def _lines(text: str) -> list[str]:
    """nmcli's lines with only the terminator taken off. str.splitlines()
    would also split inside an SSID at characters such as U+2028."""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    # nmcli ends lines with \n alone; a \r before it belongs to the value.
    return lines


def parse_fields(text: str) -> dict[str, list[str]]:
    """`NAME:value` lines (multiline terse output) as {NAME: [values]}.

    nmcli does not escape multiline output (the unit printed
    `802-11-wireless.ssid:cap\\bs` for the SSID `cap\\bs`), so each line is
    split at its first colon and the value taken raw. `IP4.ADDRESS[1]`,
    `IP4.ADDRESS[2]`, ... are collected under `IP4.ADDRESS` in order."""
    fields: dict[str, list[str]] = {}
    for line in _lines(text):
        if not line:
            continue
        parts = line.split(":", 1)
        if len(parts) != 2:
            continue
        name = re.sub(r"\[\d+\]$", "", parts[0])
        fields.setdefault(name, []).append(parts[1])
    return fields


def _value(raw: Optional[str]) -> Optional[str]:
    """None for nmcli's empty values ("" and "--")."""
    if raw is None:
        return None
    raw = raw.strip()
    return None if raw in ("", "--") else raw


def _values(fields: dict, name: str) -> list[str]:
    return [v for v in (_value(x) for x in fields.get(name, [])) if v is not None]


def _ssid_value(fields: dict, name: str) -> str:
    """An SSID field exactly as nmcli wrote it: spaces are part of an SSID.

    "--" is kept: `connection show uuid` prints no 802-11-wireless.ssid line
    for a profile that is not Wi-Fi and always prints the SSID of one that
    is, so "--" there is a network's name, not a placeholder."""
    return (fields.get(name) or [""])[0]
