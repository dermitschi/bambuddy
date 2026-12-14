"""A pasted preset file becomes the settings Bambu Studio would upload.

Bambu Cloud refused New Preset with HTTP 422 ("Invalid input parameters")
when its settings were a Bambu Studio preset file pasted as JSON: list
values, the file's header, and no or an empty ``inherits``.
"""

from backend.app.utils.cloud_preset_setting import base_preset_name, cloud_preset_setting, serialize_value


def test_numeric_lists_are_comma_separated():
    assert serialize_value(["225", "225", "225", "225"]) == "225,225,225,225"
    assert serialize_value(["0.98"]) == "0.98"
    assert serialize_value(["-0.041", "nil", "50%"]) == "-0.041,nil,50%"
    assert serialize_value(["0x0", "18x0"]) == "0x0,18x0"


def test_string_lists_are_quoted_only_when_needed():
    assert serialize_value(["Geeetech"]) == "Geeetech"
    assert serialize_value(["PLA"]) == "PLA"
    assert serialize_value(["Bambu Lab X2D 0.4 nozzle"]) == '"Bambu Lab X2D 0.4 nozzle"'
    assert serialize_value(["#7C7D7E", "#FFFFFF"]) == "#7C7D7E;#FFFFFF"
    assert serialize_value(["G1 X0\nM400"]) == '"G1 X0\\nM400"'
    assert serialize_value([""]) == '""'


def test_text_values_are_left_alone():
    assert serialize_value('"My Preset"') == '"My Preset"'
    assert serialize_value("225") == "225"
    assert serialize_value(225) == "225"
    assert serialize_value(True) == "1"


def test_a_pasted_studio_file_loses_its_header_and_gets_the_base():
    pasted = {
        "type": "filament",
        "name": "Geeetech PLA Silk Silver (3DFP) @X2D",
        "from": "User",
        "version": "2.9.0.89",
        "inherits": "",
        "filament_id": "Pc635436",
        "filament_vendor": ["Geeetech"],
        "nozzle_temperature": ["225", "225", "225", "225"],
        "filament_settings_id": '"Geeetech PLA Silk (silver) @X2D 0.4"',
        "updated_time": "1797279575",
    }

    assert cloud_preset_setting("filament", "GFSL96_06", pasted) == {
        "inherits": "Generic PLA Silk @BBL X2D 0.4 nozzle",
        "filament_vendor": "Geeetech",
        "nozzle_temperature": "225,225,225,225",
        "filament_settings_id": '"Geeetech PLA Silk (silver) @X2D 0.4"',
        "updated_time": "1797279575",
    }


def test_a_missing_inherits_is_set_and_a_given_one_kept():
    assert cloud_preset_setting("filament", "GFSL96_06", {})["inherits"] == "Generic PLA Silk @BBL X2D 0.4 nozzle"
    kept = cloud_preset_setting("filament", "GFSL96_06", {"inherits": "Generic PLA Silk @BBL X2D"})
    assert kept["inherits"] == "Generic PLA Silk @BBL X2D"


def test_a_base_outside_the_bundled_table_gets_no_inherits():
    assert base_preset_name("filament", "PFUS123") is None
    assert "inherits" not in cloud_preset_setting("filament", "PFUS123", {"nozzle_temperature": "220"})


def test_what_the_dialog_fields_send_is_unchanged():
    typed = {
        "inherits": "Generic PLA Silk @BBL X2D 0.4 nozzle",
        "nozzle_temperature": "225",
        "filament_settings_id": '"N"',
    }
    assert cloud_preset_setting("filament", "GFSL96_06", typed) == typed


async def test_an_edit_with_a_pasted_studio_file_is_sent_as_bambu_studio_would():
    """Editing a preset and pasting a Bambu Studio file: a list filament_settings_id
    crashed the name lookup (500), and the lists and header were refused (422)."""
    import json

    import httpx

    from backend.app.services.bambu_cloud import BambuCloudService

    detail = {
        "setting_id": "PFUSold",
        "name": "Geeetech PLA Silk (silver) @X2D 0.4",
        "type": "filament",
        "version": "2.9.0.89",
        "base_id": "GFSL96_06",
        "setting": {"inherits": "Generic PLA Silk @BBL X2D 0.4 nozzle", "nozzle_temperature": "220"},
    }
    posted: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json=detail)
        if request.method == "DELETE":
            return httpx.Response(200, json={})
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"setting_id": "PFUSnew"})

    service = BambuCloudService()
    service._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    service.access_token = "token"
    pasted = {
        "name": "Geeetech PLA Silk Silver (3DFP) @X2D",
        "from": "User",
        "inherits": "",
        "filament_settings_id": ["Geeetech PLA Silk (silver) @X2D 0.4"],
        "nozzle_temperature": ["225", "225", "225", "225"],
    }
    try:
        data = await service.update_setting("PFUSold", setting=pasted)
    finally:
        await service.close()

    assert data["setting_id"] == "PFUSnew"
    sent = posted[0]
    assert sent["name"] == "Geeetech PLA Silk (silver) @X2D 0.4"
    assert sent["version"] == "2.9.0.89"
    assert sent["setting"]["inherits"] == "Generic PLA Silk @BBL X2D 0.4 nozzle"
    assert sent["setting"]["nozzle_temperature"] == "225,225,225,225"
    assert sent["setting"]["filament_settings_id"] == '"Geeetech PLA Silk (silver) @X2D 0.4"'
    assert "name" not in sent["setting"] and "from" not in sent["setting"]
