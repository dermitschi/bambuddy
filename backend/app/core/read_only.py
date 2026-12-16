"""Printers Bambuddy may watch but never command.

A printer that stays bound to Bambu Cloud (so Bambu Handy and MakerWorld keep
working) refuses every command Bambuddy signs with nothing, and answers each
one with an HMS error on its screen. List the serial numbers of such printers,
separated by commas, in the ``READ_ONLY_PRINTERS`` environment variable.

An environment variable rather than a database setting on purpose: it has to
hold before the very first connection, including the "test connection" probe
that runs before the printer has a database row.
"""

import json
import os

ENV_VAR = "READ_ONLY_PRINTERS"

# (top-level key, command) pairs that only ask the printer to report. Anything
# not listed is blocked, so a command added later is blocked until reviewed.
_ALLOWED_COMMANDS = {
    ("pushing", "pushall"),
    ("info", "get_version"),
}

# FTP clients know a printer only by address, so each read-only MQTT client
# registers the address it was created with.
_read_only_hosts: set[str] = set()


def read_only_serials() -> set[str]:
    """Serial numbers listed in ``READ_ONLY_PRINTERS``, upper-cased."""
    return {s.strip().upper() for s in os.environ.get(ENV_VAR, "").split(",") if s.strip()}


def is_read_only(serial_number: str | None) -> bool:
    """Whether the printer with this serial number may only be watched."""
    return bool(serial_number) and serial_number.strip().upper() in read_only_serials()


def register_host(ip_address: str, read_only: bool) -> None:
    """Remember whether the printer at this address is read-only."""
    if read_only:
        _read_only_hosts.add(ip_address)
    else:
        _read_only_hosts.discard(ip_address)


def is_read_only_host(ip_address: str) -> bool:
    """Whether the printer at this address may only be watched."""
    return ip_address in _read_only_hosts


def blocked_commands(payload: str | bytes | bytearray | None) -> list[str]:
    """The commands in an MQTT payload that a read-only printer must not get.

    A payload that cannot be understood counts as blocked.
    """
    try:
        message = json.loads(payload)
    except (TypeError, ValueError):
        return ["<unreadable payload>"]
    if not isinstance(message, dict) or not message:
        return ["<unexpected payload>"]
    blocked = []
    for section, body in message.items():
        command = body.get("command") if isinstance(body, dict) else None
        if not isinstance(command, str) or (section, command) not in _ALLOWED_COMMANDS:
            blocked.append(f"{section}.{command}")
    return blocked
