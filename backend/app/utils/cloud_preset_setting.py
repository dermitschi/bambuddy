"""A new cloud preset's settings, as Bambu Studio uploads them.

New Preset takes the settings typed into its fields, or a whole preset file
pasted or imported as JSON. A Bambu Studio or OrcaSlicer preset file holds
its values as lists (``"nozzle_temperature": ["225", "225"]``), its own
header (``name``, ``from``, ``version``, ``type``, ``filament_id``) and often
an empty ``inherits``; pasting it also drops the ``inherits`` the dialog set
for the chosen base. Bambu Cloud refused such a preset with HTTP 422
("Invalid input parameters"), while the same base with values typed into the
fields was taken.

Bambu Studio uploads a user preset as text values, each serialized as its
config option writes it (``PresetCollection::get_differed_values_to_update``),
with ``inherits`` naming the base and no file header in the settings.
"""

from __future__ import annotations

import re

from backend.app.utils.cloud_base_presets import CLOUD_BASE_PRESETS

# A preset file's header: the cloud request carries these itself, or (the
# filament_id) Bambu Studio leaves them out for a preset that has a base.
_FILE_HEADER_KEYS = frozenset(
    {
        "name",
        "type",
        "from",
        "version",
        "setting_id",
        "base_id",
        "filament_id",
        "instantiation",
        "is_custom_defined",
    }
)

# A value of a numeric, boolean, percent or point list: Bambu Studio writes
# these lists comma-separated, without quotes. "nil" marks an unset value.
_PLAIN_LIST_ITEM = re.compile(r"^(nil|-?\d+(\.\d+)?([eE]-?\d+)?%?|-?\d+(\.\d+)?x-?\d+(\.\d+)?)$")

# Characters that make Bambu Studio quote a string in a string list.
_QUOTE_CHARS = frozenset(' ;\t\\"\r\n')


def _escape(text: str) -> str:
    """Bambu Studio's escape_string_cstyle."""
    return text.replace("\\", "\\\\").replace('"', '\\"').replace("\r", "\\r").replace("\n", "\\n")


def _scalar(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    return str(value)


def serialize_value(value: object) -> object:
    """A list as Bambu Studio serializes it; any other value as it is (text) or as text."""
    if isinstance(value, dict):
        return value
    if not isinstance(value, list):
        return value if isinstance(value, str) else _scalar(value)
    items = [_scalar(item) for item in value]
    if items and all(_PLAIN_LIST_ITEM.match(item) for item in items):
        return ",".join(items)
    # A string list (escape_strings_cstyle): quoted only when needed, ";" between.
    quoted = []
    for item in items:
        if (len(items) == 1 and item == "") or any(c in _QUOTE_CHARS for c in item):
            quoted.append(f'"{_escape(item)}"')
        else:
            quoted.append(item)
    return ";".join(quoted)


def base_preset_name(preset_type: str, base_id: str) -> str | None:
    """The bundled base preset's name for a setting_id, or None."""
    for setting_id, name in CLOUD_BASE_PRESETS.get(preset_type, ()):
        if setting_id == base_id:
            return name
    return None


def cloud_preset_setting(preset_type: str, base_id: str, setting: dict) -> dict:
    """``setting`` as Bambu Studio would upload it for a preset on ``base_id``."""
    result = {key: serialize_value(value) for key, value in setting.items() if key not in _FILE_HEADER_KEYS}
    if not result.get("inherits"):
        base_name = base_preset_name(preset_type, base_id)
        if base_name:
            result["inherits"] = base_name
    return result
