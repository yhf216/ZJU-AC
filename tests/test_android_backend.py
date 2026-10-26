import json
from unittest.mock import Mock

import pytest

from zju_ac.android.backend import (
    Adb,
    Backend,
    DeviceError,
    has_mock_provider,
    mock_positions,
    parse_mode,
    parse_usb_serials,
)
from zju_ac.android.presets import point
from zju_ac.android.runtime import Diagnostics, settings

SERIAL = "TEST_USB_123"
HELP = "add-test-provider remove-test-provider set-test-provider-enabled set-test-provider-location"


@pytest.fixture
def simulated(tmp_path):
    adb = Mock()
    adb.settings = {"cover_fused": False, "verify_interval": 5.0}
    adb.devices.return_value = [{"serial": SERIAL, "state": "device"}]
    mocked = {}

    def shell(target, *args):
        assert target == SERIAL
        if args == ("cmd", "location", "help"):
            return HELP
        if args == ("cmd", "location", "is-location-enabled"):
            return "true"
        if args == ("id", "-u"):
            return "2000"
        if args == ("appops", "get", "2000", "android:mock_location"):
            return "MOCK_LOCATION: deny; time=+1h"
        if args == ("dumpsys", "location"):
            result = "gps provider:\nnetwork provider:\nfused provider:\n"
            for provider, position in mocked.items():
                if position is None:
                    result += "  last mock location=null\n"
                else:
                    lat, lon = position
                    result += f"  last mock location=Location[{provider} {lat},{lon}]\n"
            return result
        if args[:3] == ("cmd", "location", "providers"):
            operation, provider = args[3:5]
            if operation == "add-test-provider":
                mocked[provider] = None
            elif operation == "remove-test-provider":
                mocked.pop(provider, None)
            elif operation == "set-test-provider-location":
                mocked[provider] = tuple(map(float, args[6].split(",")))
        return ""

    adb.shell.side_effect = shell
    return Backend(adb, tmp_path), adb


def test_apply_updates_two_providers_in_latitude_longitude_order_and_restores(simulated):
    backend, adb = simulated
    backend.apply(SERIAL, 120.1, 30.2)
    assert backend.path.is_file()
    assert backend.session["providers"] == ["gps", "network"]
    for provider in ("gps", "network"):
        adb.shell.assert_any_call(
            SERIAL,
            "cmd",
            "location",
            "providers",
            "set-test-provider-location",
            provider,
            "--location",
            "30.20000000,120.10000000",
            "--accuracy",
            "10",
        )
    adb.shell.reset_mock()
    backend.tick()
    assert sum("set-test-provider-location" in c.args for c in adb.shell.call_args_list) == 2
    backend.restore()
    adb.shell.assert_any_call(SERIAL, "appops", "set", "2000", "android:mock_location", "deny")
    assert backend.session is None
    assert not backend.path.exists()


def test_partial_setup_failure_removes_uncertain_provider_and_restores_permission(simulated):
    backend, adb = simulated
    original = adb.shell.side_effect

    def fail(target, *args):
        if "add-test-provider" in args and "network" in args:
            raise DeviceError("denied")
        return original(target, *args)

    adb.shell.side_effect = fail
    with pytest.raises(DeviceError):
        backend.apply(SERIAL, 120, 30)
    for provider in ("gps", "network"):
        adb.shell.assert_any_call(
            SERIAL, "cmd", "location", "providers", "remove-test-provider", provider
        )
    assert backend.session is None


def test_disconnect_stops_updates_and_preserves_recovery_across_restart(simulated, tmp_path):
    backend, adb = simulated
    backend.apply(SERIAL, 120, 30)
    adb.shell.side_effect = DeviceError("disconnected")
    with pytest.raises(DeviceError):
        backend.tick()
    assert backend.recovery
    restarted = Backend(adb, tmp_path)
    assert restarted.recovery
    assert restarted.position is None
    with pytest.raises(DeviceError, match="上次"):
        restarted.apply(SERIAL, 121, 31)
    adb.devices.return_value = [{"serial": "OTHER_USB", "state": "device"}]
    with pytest.raises(DeviceError, match="原手机"):
        restarted.restore()
    assert restarted.path.exists()


def test_restoration_progress_is_durable_if_second_remove_fails(simulated, tmp_path):
    backend, adb = simulated
    backend.apply(SERIAL, 120, 30)
    original = adb.shell.side_effect

    def fail(target, *args):
        if args == ("cmd", "location", "providers", "remove-test-provider", "gps"):
            raise DeviceError("offline")
        return original(target, *args)

    adb.shell.side_effect = fail
    with pytest.raises(DeviceError):
        backend.restore()
    assert Backend(adb, tmp_path).session["providers"] == ["gps"]
    assert not any(
        c.args[1:4] == ("appops", "set", "2000") and c.args[-1] == "deny"
        for c in adb.shell.call_args_list
    )


@pytest.mark.parametrize("preflight", ["unsupported", "disabled", "existing_mock", "unknown_mode"])
def test_preflight_does_not_write_to_unsupported_or_conflicting_devices(simulated, preflight):
    backend, adb = simulated
    original = adb.shell.side_effect

    def reply(target, *args):
        if preflight == "unsupported" and args == ("cmd", "location", "help"):
            return "help"
        if preflight == "disabled" and args == ("cmd", "location", "is-location-enabled"):
            return "false"
        if preflight == "existing_mock" and args == ("dumpsys", "location"):
            return "last mock location=null"
        if preflight == "unknown_mode" and args[:2] == ("appops", "get"):
            return "vendor-specific-format"
        return original(target, *args)

    adb.shell.side_effect = reply
    with pytest.raises(DeviceError):
        backend.apply(SERIAL, 120, 30)
    assert backend.session is None
    assert not any(
        "add-test-provider" in c.args or c.args[1:3] == ("appops", "set")
        for c in adb.shell.call_args_list
    )


def test_malformed_session_never_becomes_executable_commands(tmp_path):
    (tmp_path / "session.json").write_text(
        json.dumps({"serial": ";malicious", "providers": ["gps"]}), "utf-8"
    )
    adb = Mock()
    backend = Backend(adb, tmp_path)
    with pytest.raises(DeviceError, match="记录损坏"):
        backend.apply(SERIAL, 120, 30)
    adb.shell.assert_not_called()


def test_usb_discovery_rejects_tcp_emulators_and_non_usb_transports(tmp_path):
    adb = Adb(tmp_path, tmp_path, {"adb_port": 5039, "command_timeout": 10})
    adb.run = Mock(
        side_effect=[
            "List of devices attached\n192.168.1.1:5555 device model:WiFi\n"
            "emulator-5554 device\nUSB_A device model:Redmi_K70\n"
            "USB_B device model:Network\nUSB_C unauthorized\n",
            "usb:1-2",
            "local:other",
        ]
    )
    assert adb.devices() == [
        {"serial": "USB_A", "name": "Redmi K70", "state": "device"},
        {"serial": "USB_C", "name": "Android", "state": "unauthorized"},
    ]


def test_diagnostics_export_does_not_include_journal_or_location(tmp_path):
    (tmp_path / "session.json").write_text("SECRET_SERIAL_AND_COORDINATES", "utf-8")
    log = Diagnostics(tmp_path)
    log.record("apply_error", RuntimeError("SECRET_SERIAL_AND_COORDINATES"))
    import zipfile

    with zipfile.ZipFile(log.export()) as archive:
        assert set(archive.namelist()) == {"events.jsonl", "version.json"}
        assert "SECRET" not in archive.read("events.jsonl").decode()


def test_gcj_conversion_and_settings_are_standalone(tmp_path):
    lon, lat = point(120.1, 30.2)
    assert lon == pytest.approx(120.09520488012035)
    assert lat == pytest.approx(30.202268482206165)
    assert point(120.1, 30.2, "wgs84") == (120.1, 30.2)
    with pytest.raises(ValueError):
        point("NaN", 30)
    assert settings(tmp_path)["adb_port"] == 5039


def test_permission_snapshot_recognizes_default_without_erasing_prior_denial():
    assert parse_mode("No operations.") == "default"
    assert parse_mode("Uid mode: MOCK_LOCATION: ignore") == "ignore"
    assert parse_mode("No operations.\nDefault mode: deny") == "default"


def test_structured_usb_identity_does_not_accept_socket_transport():
    text = (
        'device {\n  serial: "PHONE_A"\n  state: DEVICE\n  connection_type: USB\n}\n'
        'device {\n  serial: "NETWORK_B"\n  state: DEVICE\n  connection_type: SOCKET\n}\n'
        'device {\n  serial: "UNVERIFIED_C"\n  state: DEVICE\n}\n'
    )
    assert parse_usb_serials(text) == {"PHONE_A"}


def test_windows_unknown_devpath_uses_structured_usb_transport(tmp_path):
    adb = Adb(tmp_path, tmp_path, {"adb_port": 5039, "command_timeout": 10})
    adb.run = Mock(
        side_effect=[
            "List of devices attached\nPHONE_A device model:Redmi\nNETWORK_B device model:Other\n",
            "unknown\n",
            "unknown\n",
        ]
    )
    adb.usb_serials = Mock(return_value={"PHONE_A"})
    assert adb.devices() == [{"serial": "PHONE_A", "name": "Redmi", "state": "device"}]
    adb.usb_serials.assert_called_once()


@pytest.mark.parametrize(
    "command,output,accepted",
    [
        (("shell", "cmd", "location", "help"), HELP, True),
        (
            ("shell", "cmd", "location", "help"),
            HELP + "\nException occurred while executing",
            False,
        ),
        (("shell", "cmd", "location", "providers", "add-test-provider", "gps"), HELP, False),
    ],
)
def test_only_valid_read_only_location_help_can_return_255(
    tmp_path, monkeypatch, command, output, accepted
):
    process = Mock(returncode=255)
    process.communicate.return_value = (output.encode(), b"")
    process.poll.return_value = 255
    monkeypatch.setattr("zju_ac.android.backend.subprocess.Popen", Mock(return_value=process))
    adb = Adb(tmp_path, tmp_path, {"adb_port": 5039, "command_timeout": 10})
    adb.verified = True
    if accepted:
        assert adb.run("-s", SERIAL, *command) == output
    else:
        with pytest.raises(DeviceError):
            adb.run("-s", SERIAL, *command)


def test_mock_provider_history_does_not_block_a_new_session():
    history = (
        "  gps provider:\n    identity=1000/android\n"
        "  Event Log:\n"
        "    10-25 20:00:00: gps provider added mock provider override\n"
        "    10-25 20:00:02: gps provider removed mock provider override\n"
    )
    assert not has_mock_provider(history)
    assert has_mock_provider("  gps provider:\n    last mock location=null\n" + history)
    assert has_mock_provider("    mock provider:\n")


def test_fused_provider_is_covered_verified_and_removed(simulated):
    backend, adb = simulated
    adb.settings["cover_fused"] = True
    backend.apply(SERIAL, 120.1, 30.2)
    assert backend.session["providers"] == ["gps", "network", "fused"]
    assert backend.health["verified"]
    backend.restore()
    adb.shell.assert_any_call(
        SERIAL, "cmd", "location", "providers", "remove-test-provider", "fused"
    )


def test_readback_detects_a_missing_provider_after_updates(simulated):
    backend, adb = simulated
    backend.apply(SERIAL, 120.1, 30.2)
    original = adb.shell.side_effect

    def changed(target, *args):
        value = original(target, *args)
        if args == ("dumpsys", "location"):
            return value.replace("Location[network", "Location[other")
        return value

    adb.shell.side_effect = changed
    backend.last_verified = 0.0
    with pytest.raises(DeviceError, match="回读"):
        backend.tick()
    assert backend.recovery and not backend.health["verified"]
    assert backend.path.is_file()
    backend.restore()


def test_existing_configuration_gets_new_options_without_resetting_user_values(tmp_path):
    (tmp_path / "config.toml").write_text(
        "update_interval=3.0\nscan_interval=7.0\ncommand_timeout=9.0\nadb_port=5041\n", "utf-8"
    )
    config = settings(tmp_path)
    assert config["update_interval"] == 3.0
    assert config["adb_port"] == 5041
    assert config["cover_fused"] is True
    assert config["verify_interval"] == 5.0


def test_successful_shell_exit_without_location_change_is_not_reported_as_success(simulated):
    backend, adb = simulated
    original = adb.shell.side_effect

    def ignored(target, *args):
        if "set-test-provider-location" in args:
            return ""
        return original(target, *args)

    adb.shell.side_effect = ignored
    with pytest.raises(DeviceError, match="回读"):
        backend.apply(SERIAL, 120.1, 30.2)
    assert backend.session is None
    assert not backend.path.exists()
    assert not backend.health["verified"]
    assert backend.health["reason"] == "missing_readback"


def test_drift_is_detected_before_next_write_conceals_it(simulated, monkeypatch):
    backend, adb = simulated
    backend.apply(SERIAL, 120.1, 30.2)
    original = adb.shell.side_effect

    def drifted(target, *args):
        output = original(target, *args)
        if args == ("dumpsys", "location"):
            return output.replace("120.1", "121.1")
        return output

    adb.shell.side_effect = drifted
    monkeypatch.setattr("zju_ac.android.backend.time.monotonic", lambda: backend.last_verified + 6)
    adb.shell.reset_mock()
    with pytest.raises(DeviceError, match="暂停"):
        backend.tick()
    assert backend.health["reason"] == "drift"
    assert not any("set-test-provider-location" in c.args for c in adb.shell.call_args_list)
    backend.tick()  # Recovery never resumes writes automatically.
    assert not any("set-test-provider-location" in c.args for c in adb.shell.call_args_list)


def test_location_switch_disabled_during_session_is_not_healthy(simulated):
    backend, adb = simulated
    backend.apply(SERIAL, 120, 30)
    original = adb.shell.side_effect
    adb.shell.side_effect = lambda target, *args: (
        "false" if args == ("cmd", "location", "is-location-enabled") else original(target, *args)
    )
    backend.last_verified = 0
    with pytest.raises(DeviceError):
        backend.tick()
    assert backend.health["reason"] == "location_disabled"
    assert backend.recovery


def test_missing_fused_source_is_not_created(simulated):
    backend, adb = simulated
    adb.settings["cover_fused"] = True
    original = adb.shell.side_effect
    adb.shell.side_effect = lambda target, *args: original(target, *args).replace(
        "fused provider:", ""
    )
    backend.apply(SERIAL, 120, 30)
    assert backend.session["providers"] == ["gps", "network"]


def test_fused_session_survives_restart_and_restores_without_replaying_coordinates(
    simulated, tmp_path
):
    backend, adb = simulated
    adb.settings["cover_fused"] = True
    backend.apply(SERIAL, 120, 30)
    restarted = Backend(adb, tmp_path)
    assert restarted.recovery
    assert restarted.position is None
    restarted.restore()
    assert not backend.path.exists()
    assert restarted.session is None


def test_provider_categories_match_android_gps_and_network_capabilities(simulated):
    backend, adb = simulated
    original = adb.shell.side_effect
    adb.shell.side_effect = lambda target, *args: (
        HELP + " --accuracy --powerRequirement"
        if args == ("cmd", "location", "help")
        else original(target, *args)
    )
    backend.apply(SERIAL, 120, 30)
    calls = [c.args for c in adb.shell.call_args_list if "add-test-provider" in c.args]
    gps, network = calls
    assert gps[-4:] == ("--accuracy", "1", "--powerRequirement", "3")
    assert network[-4:] == ("--accuracy", "2", "--powerRequirement", "1")


def test_parser_ignores_history_and_accepts_negative_coordinates():
    dump = (
        "  last mock location=Location[gps -30.2,-120.1 hAcc=10 et=+1d mock]\n"
        "  10-26 last mock location=Location[network 30.2,120.1]\n"
        "  last location=Location[fused 30.2,120.1]\n"
    )
    assert mock_positions(dump) == {"gps": (-120.1, -30.2)}


def test_config_migration_is_idempotent_and_keeps_root_keys_before_tables(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text(
        "update_interval=3.0\nscan_interval=7.0\ncommand_timeout=9.0\nadb_port=5041\n"
        "[custom]\nnote='保留'\n",
        "utf-8",
    )
    first = settings(tmp_path)
    content = path.read_text("utf-8")
    assert settings(tmp_path) == first
    assert path.read_text("utf-8") == content
    assert first["custom"]["note"] == "保留"


def test_diagnostic_health_exports_only_whitelisted_evidence(tmp_path):
    log = Diagnostics(tmp_path)
    log.record(
        "update_error",
        DeviceError("SECRET"),
        health={
            "verified": False,
            "providers": ["gps", "fused", "SECRET"],
            "failed": ["fused", "SECRET"],
            "reason": "drift",
            "coordinates": "SECRET",
        },
    )
    event = json.loads(log.path.read_text("utf-8"))
    assert event["providers"] == ["gps", "fused"]
    assert event["failed"] == ["fused"]
    assert event["reason"] == "drift"
    assert "SECRET" not in log.path.read_text("utf-8")
