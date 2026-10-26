"""Local settings, private state, and deliberately redacted diagnostics."""

import json
import sys
import tomllib
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from . import __version__


def base_directory():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resources():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "drivers/android"
    return Path(__file__).resolve().parents[2] / "build/android-resources"


def settings(directory):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "config.toml"
    template = (
        Path(sys._MEIPASS) / "zju_ac/android/config.toml"
        if getattr(sys, "frozen", False)
        else Path(__file__).with_name("config.toml")
    )
    defaults = tomllib.loads(template.read_text("utf-8-sig"))
    if not path.exists():
        path.write_text(template.read_text("utf-8-sig"), encoding="utf-8")
    content = path.read_text("utf-8-sig")
    values = tomllib.loads(content)
    missing = {name: value for name, value in defaults.items() if name not in values}
    if missing:
        values.update(missing)
    bounds = {
        "update_interval": (0.5, 60),
        "scan_interval": (2, 120),
        "command_timeout": (2, 60),
        "adb_port": (5039, 65535),
        "verify_interval": (1, 60),
    }
    for name, (minimum, maximum) in bounds.items():
        value = values.get(name)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not minimum <= value <= maximum
        ):
            raise ValueError(f"Android 配置项 {name} 超出范围。")
    if not isinstance(values["adb_port"], int):
        raise ValueError("ADB 端口必须为整数。")
    if not isinstance(values["cover_fused"], bool):
        raise ValueError("cover_fused 必须为 true 或 false。")
    if missing:
        # Prepend root keys rather than appending under a user's TOML table.
        additions = "# 新版参数；原有设置保留。\n" + "".join(
            f"{name} = {json.dumps(value)}\n" for name, value in missing.items()
        )
        temporary = path.with_suffix(".tmp")
        temporary.write_text(additions + "\n" + content, encoding="utf-8")
        temporary.replace(path)
    return values


class Diagnostics:
    def __init__(self, directory):
        self.directory = directory / "logs"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.path = self.directory / "events.jsonl"

    def record(self, stage, error=None, health=None):
        try:
            self._record(stage, error, health)
        except OSError:
            pass  # A full disk must not interrupt device cleanup.

    def _record(self, stage, error=None, health=None):
        if self.path.exists() and self.path.stat().st_size > 512 * 1024:
            self.path.replace(self.directory / "previous.jsonl")
        event = {"time": datetime.now(UTC).isoformat(), "stage": stage, "version": __version__}
        if error is not None:
            event["error_type"] = type(error).__name__
        if isinstance(health, dict):
            event["verified"] = health.get("verified") is True
            event["providers"] = [
                name for name in health.get("providers", []) if name in {"gps", "network", "fused"}
            ]
            event["failed"] = [
                name for name in health.get("failed", []) if name in {"gps", "network", "fused"}
            ]
            if health.get("reason") in {
                "command_failed",
                "missing_readback",
                "drift",
                "location_disabled",
            }:
                event["reason"] = health["reason"]
        # No raw ADB output, identifiers, coordinates, paths, or session journal.
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event) + "\n")

    def export(self):
        path = self.directory / (
            "support-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ") + ".zip"
        )
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name in ("events.jsonl", "previous.jsonl"):
                source = self.directory / name
                if source.is_file():
                    archive.write(source, name)
            archive.writestr(
                "version.json",
                json.dumps({"component": "android-location", "version": __version__}),
            )
        return path
