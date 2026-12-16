"""READ_ONLY_PRINTERS: a listed printer is watched and never commanded."""

import json
from unittest.mock import MagicMock, patch

import paho.mqtt.client as mqtt
import pytest

from backend.app.core import read_only
from backend.app.services import bambu_mqtt
from backend.app.services.bambu_ftp import BambuFTPClient, DeleteResult
from backend.app.services.bambu_mqtt import BambuMQTTClient

SERIAL = "01P00A000000001"
HOST = "192.0.2.10"


@pytest.fixture
def sent():
    """Payloads that reach paho itself, i.e. that would go to the printer."""
    payloads = []

    def record(self, topic, payload=None, qos=0, retain=False, properties=None):
        payloads.append(json.loads(payload))
        info = mqtt.MQTTMessageInfo(1)
        info.rc = mqtt.MQTT_ERR_SUCCESS
        return info

    with (
        patch.object(mqtt.Client, "publish", record),
        patch.object(mqtt.Client, "connect_async"),
        patch.object(mqtt.Client, "loop_start"),
    ):
        yield payloads


def make_client(serial=SERIAL):
    client = BambuMQTTClient(ip_address=HOST, serial_number=serial, access_code="12345678", model="P1S")
    client.connect()
    client.state.connected = True
    return client


@pytest.fixture
def listed(monkeypatch):
    monkeypatch.setenv(read_only.ENV_VAR, f" other , {SERIAL.lower()} ")
    yield
    read_only.register_host(HOST, False)


def test_status_requests_still_go_out(listed, sent):
    client = make_client()
    client._request_push_all()
    client._request_version()
    assert [next(iter(p)) for p in sent] == ["pushing", "info"]


def test_commands_are_blocked(listed, sent):
    client = make_client()
    assert client.start_print("x.3mf") is False
    assert client.pause_print() is False
    assert client.resume_print() is False
    assert client.stop_print() is False
    client.send_drying_command(0, 55, 4)
    # False, so the slot dialog reports a failure instead of "sent".
    assert client.ams_set_filament_setting(0, 0, "GFA00", "PLA", "PLA Basic", "FFFFFFFF", 190, 230) is False
    client._prime_kprofile_request()
    assert client.publish_raw(client.topic_publish, json.dumps({"print": {"command": "stop"}})) is False
    assert sent == []


def test_probe_sends_nothing_and_settles(listed, sent):
    client = make_client()
    client._probe_developer_mode()
    assert sent == []
    assert client.state.developer_mode is False


def test_blocked_ams_command_does_not_force_a_reconnect(listed, sent):
    client = make_client()
    client._last_ams_cmd_time = 1e-9
    client._ams_cmd_unanswered = 5
    with patch.object(client, "force_reconnect_stale_session") as reconnect:
        client._update_state({"gcode_state": "IDLE"})
    reconnect.assert_not_called()


def test_ftp_writes_are_blocked(listed, sent, tmp_path):
    make_client()
    ftp = BambuFTPClient(HOST, "12345678")
    ftp._ftp = MagicMock()
    source = tmp_path / "x.3mf"
    source.write_bytes(b"x")
    assert ftp.upload_file(source, "/x.3mf") is False
    assert ftp.delete_file("/x.3mf") is DeleteResult.NOT_FOUND
    ftp._ftp.transfercmd.assert_not_called()
    ftp._ftp.delete.assert_not_called()


def test_unlisted_printer_is_unchanged(listed, sent):
    client = make_client("20P90A000000001")
    assert type(client._client) is mqtt.Client
    client._probe_developer_mode()
    assert client.stop_print() is True
    assert [p["print"]["command"] for p in sent] == ["ams_filament_setting", "stop"]
    assert not read_only.is_read_only_host(HOST)


@pytest.mark.parametrize(
    "payload",
    [
        None,
        "not json",
        "[]",
        "{}",
        '{"print": {"command": "pushall"}}',
        '{"pushing": {"command": "pushall"}, "print": {"command": "stop"}}',
        '{"pushing": {"command": ["pushall"]}}',
    ],
)
def test_anything_unknown_is_blocked(payload):
    assert read_only.blocked_commands(payload)


def test_rebuilt_client_is_guarded_too(listed, sent):
    client = make_client()
    client.connect()
    assert isinstance(client._client, bambu_mqtt.ReadOnlyMQTTClient)


def test_scheduler_never_sees_it_as_idle(listed):
    from backend.app.services import print_scheduler

    manager = MagicMock()
    manager.is_connected.return_value = True
    manager.is_read_only.return_value = True
    with patch.object(print_scheduler, "printer_manager", manager):
        assert print_scheduler.PrintScheduler()._is_printer_idle(1) is False
    manager.get_status.assert_not_called()
