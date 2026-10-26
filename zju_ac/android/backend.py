"""USB-only ADB test providers with durable, reversible session ownership."""

import hashlib
import json
import os
import re
import socket
import subprocess
import threading
import time
from pathlib import Path

MODES = {"allow", "deny", "ignore", "default", "foreground"}
PROVIDERS = ("gps", "network", "fused")


class DeviceError(Exception):
    pass


def serial(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise DeviceError("设备标识无效，请重新检测 USB 手机。")
    return value


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def parse_mode(output):
    match = re.search(r"(?:MOCK_LOCATION|android:mock_location):\s*(\w+)", output)
    if match and match[1] in MODES:
        return match[1]
    if re.search(r"No operations|No ops", output, re.I):
        return "default"
    raise DeviceError("无法确认模拟定位权限的原状态，未修改设备。")


def parse_usb_serials(text):
    """Read USB identities from ADB's text protobuf without treating sockets as USB."""
    result = set()
    for block in re.findall(r"(?ms)^device \{\s*\n(.*?)^\}", text):
        if not re.search(r"(?m)^\s*connection_type:\s*USB\s*$", block):
            continue
        match = re.search(r'(?m)^\s*serial:\s*"([A-Za-z0-9_-]{1,128})"\s*$', block)
        if match:
            result.add(match[1])
    return result


def has_mock_provider(dump):
    # Location history also contains "added/removed mock provider override".
    # Only current provider dump fields indicate a still-active mock provider.
    return bool(re.search(r"(?im)^\s*(?:last mock location\s*=|mock provider\s*:\s*$)", dump))


def mock_positions(dump):
    return {
        name: (float(lon), float(lat))
        for name, lat, lon in re.findall(
            r"(?m)^\s*last mock location\s*=\s*Location\[(gps|network|fused)\s+"
            r"(-?\d+(?:\.\d+)?),\s*(-?\d+(?:\.\d+)?)",
            dump,
        )
    }


class Adb:
    def __init__(self, resources: Path, directory: Path, settings):
        self.resources, self.directory, self.settings = resources, directory, settings
        self.verified = False
        self.cancel = threading.Event()

    def verify(self):
        if self.verified:
            return
        try:
            manifest = json.loads((self.resources / "manifest.json").read_text("utf-8"))
            if (
                not {"adb.exe", "AdbWinApi.dll", "AdbWinUsbApi.dll", "libwinpthread-1.dll"}
                <= manifest["files"].keys()
            ):
                raise ValueError()
            for name, expected in manifest["files"].items():
                if Path(name).name != name:
                    raise ValueError()
                if hashlib.sha256((self.resources / name).read_bytes()).hexdigest() != expected:
                    raise ValueError()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise DeviceError("ADB 组件缺失或校验失败，请重新安装 Android 可选组件。") from exc
        self.verified = True

    def run(self, *args):
        self.verify()
        if self.cancel.is_set():
            raise DeviceError("操作已停止。")
        environment = os.environ.copy()
        for key in ("ADB_SERVER_SOCKET", "ANDROID_ADB_SERVER_PORT", "ADB_VENDOR_KEYS"):
            environment.pop(key, None)
        environment["ADB_MDNS_AUTO_CONNECT"] = "0"
        # Official Windows ADB resolves its key directory via SHGetFolderPathW;
        # ANDROID_USER_HOME cannot redirect it. Never move/delete existing keys.
        runtime = self.directory / "adb-runtime"
        runtime.mkdir(parents=True, exist_ok=True)
        environment["ANDROID_ADB_LOG_PATH"] = str(runtime / "adb.log")
        environment["ADB_TRACE"] = ""
        try:
            process = subprocess.Popen(
                [str(self.resources / "adb.exe"), "-P", str(self.settings["adb_port"]), *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                env=environment,
            )
        except OSError as exc:
            raise DeviceError("无法启动 ADB，请检查可选组件和系统权限。") from exc
        deadline = time.monotonic() + self.settings["command_timeout"]
        try:
            while True:
                if self.cancel.is_set() or time.monotonic() >= deadline:
                    raise DeviceError("ADB 响应超时，请解锁手机并检查 USB 连接。")
                try:
                    out, err = process.communicate(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=3)
        output = out.decode("utf-8", "replace")
        combined = output + err.decode("utf-8", "replace")
        # Some vendor LocationShellCommand implementations return 255 for help.
        # Accept only this exact read-only command with its expected usage text.
        valid_help = (
            args[-4:] == ("shell", "cmd", "location", "help")
            and process.returncode == 255
            and all(name in output for name in ("add-test-provider", "set-test-provider-location"))
        )
        if (process.returncode and not valid_help) or re.search(
            r"(?im)^\s*(error:|exception|java\.|securityexception)", combined
        ):
            if "unauthorized" in combined.lower():
                raise DeviceError("请解锁手机，并在 USB 调试授权窗口中允许此电脑。")
            if re.search(r"permission|not allowed|securityexception", combined, re.I):
                raise DeviceError("系统拒绝模拟定位，请检查 USB 调试（安全设置）及系统支持情况。")
            raise DeviceError("ADB 操作未完成，请检查 USB 连接、授权及系统命令支持情况。")
        return output

    def shell(self, target, *args):
        return self.run("-s", serial(target), "shell", *args)

    def stop(self):
        # Only the separate configured port; never terminate the default 5037 server.
        self.run("kill-server")

    def usb_serials(self):
        # Modern Windows libadbusb reports get-devpath="unknown". The structured
        # device snapshot still supplies an explicit USB/SOCKET connection type.
        service = b"host:track-devices-proto-text"
        try:
            with socket.create_connection(
                ("127.0.0.1", self.settings["adb_port"]),
                timeout=self.settings["command_timeout"],
            ) as connection:

                def read(size):
                    data = bytearray()
                    while len(data) < size:
                        if self.cancel.is_set():
                            raise OSError("Cancelled")
                        chunk = connection.recv(size - len(data))
                        if not chunk:
                            raise OSError("Truncated ADB snapshot")
                        data.extend(chunk)
                    return bytes(data)

                connection.sendall(f"{len(service):04x}".encode("ascii") + service)
                if read(4) != b"OKAY":
                    raise OSError("ADB snapshot unavailable")
                size = int(read(4), 16)
                if size > 1024 * 1024:
                    raise ValueError("ADB snapshot too large")
                return parse_usb_serials(read(size).decode("utf-8"))
        except (OSError, ValueError) as exc:
            raise DeviceError("无法确认 USB 连接类型，请重新检测设备。") from exc

    def devices(self):
        result = []
        structured_usb = None
        for line in self.run("devices", "-l").splitlines():
            parts = line.split()
            if len(parts) < 2 or parts[1] not in {"device", "unauthorized", "offline"}:
                continue
            try:
                target = serial(parts[0])  # Excludes TCP addresses and emulator serials below.
            except DeviceError:
                continue
            if target.startswith("emulator-"):
                continue
            if parts[1] == "device":
                try:
                    path = self.run("-s", target, "get-devpath").strip()
                except DeviceError:
                    continue  # One unplugged device must not hide the others.
                if path == "unknown":
                    if structured_usb is None:
                        structured_usb = self.usb_serials()
                    if target not in structured_usb:
                        continue
                elif not path.startswith("usb:"):
                    continue
            model = next(
                (p[6:].replace("_", " ") for p in parts[2:] if p.startswith("model:")), "Android"
            )
            result.append({"serial": target, "name": model, "state": parts[1]})
        return result


class Backend:
    def __init__(self, adb, directory):
        self.adb, self.directory = adb, directory
        self.path = directory / "session.json"
        self.session = None
        self.position = None
        self.recovery = False
        self.blocked = False
        options = getattr(adb, "settings", {})
        self.options = options if isinstance(options, dict) else {}
        self.last_verified = 0.0
        self.health = {"verified": False, "providers": []}
        if self.path.exists():
            try:
                value = json.loads(self.path.read_text("utf-8"))
                serial(value["serial"])
                if (
                    not re.fullmatch(r"\d{1,8}", value["uid"])
                    or value["mode"] not in MODES
                    or not isinstance(value["providers"], list)
                    or any(p not in PROVIDERS for p in value["providers"])
                ):
                    raise ValueError()
                self.session, self.recovery = value, True
            except (OSError, ValueError, KeyError, TypeError, DeviceError):
                self.blocked = True

    def _save(self):
        atomic_json(self.path, self.session)

    def _connected(self, target):
        if not any(d["serial"] == target and d["state"] == "device" for d in self.adb.devices()):
            raise DeviceError("请重新连接原手机、解锁并允许 USB 调试。")

    def apply(self, target, longitude, latitude):
        from .presets import point

        position = point(longitude, latitude, "wgs84")
        target = serial(target)
        if self.blocked:
            raise DeviceError("恢复记录损坏，请导出诊断并检查本组件 data/session.json。")
        if self.recovery:
            raise DeviceError("上次定位尚未恢复，请先连接原手机并点击恢复定位。")
        if self.session:
            if self.session["serial"] != target:
                raise DeviceError("请先恢复当前手机，再切换设备。")
            self.position = position
            self.last_verified = 0.0
            self.tick()
            return
        self._connected(target)
        help_text = self.adb.shell(target, "cmd", "location", "help")
        if not all(
            command in help_text
            for command in (
                "add-test-provider",
                "remove-test-provider",
                "set-test-provider-enabled",
                "set-test-provider-location",
            )
        ):
            raise DeviceError("此系统未开放 ADB 测试定位命令，当前组件暂不支持该系统。")
        if self.adb.shell(target, "cmd", "location", "is-location-enabled").strip() != "true":
            raise DeviceError("请先在手机上开启系统位置信息。")
        dump = self.adb.shell(target, "dumpsys", "location")
        if has_mock_provider(dump):
            raise DeviceError("检测到其他模拟定位，请先在原应用中停止并恢复定位。")
        providers = ["gps", "network"]
        if self.options.get("cover_fused", True) and re.search(r"(?m)^\s*fused provider:", dump):
            providers.append("fused")
        uid = self.adb.shell(target, "id", "-u").strip()
        if not re.fullmatch(r"\d{1,8}", uid):
            raise DeviceError("无法确认 ADB 的定位授权身份。")
        mode = parse_mode(self.adb.shell(target, "appops", "get", uid, "android:mock_location"))
        self.session = {"serial": target, "uid": uid, "mode": mode, "providers": []}
        self._save()  # Journal precedes every potentially partial write.
        try:
            self.adb.shell(target, "appops", "set", uid, "android:mock_location", "allow")
            for provider in providers:
                self.session["providers"].append(provider)
                self._save()
                flags = {
                    "gps": ["--requiresSatellite"],
                    "network": ["--requiresNetwork"],
                    "fused": [],
                }
                # Match the provider's Android accuracy/power category when the
                # vendor shell advertises these options (1=fine, 2=coarse).
                if "--accuracy" in help_text:
                    flags[provider] += ["--accuracy", "2" if provider == "network" else "1"]
                if "--powerRequirement" in help_text:
                    flags[provider] += ["--powerRequirement", "3" if provider == "gps" else "1"]
                self.adb.shell(
                    target,
                    "cmd",
                    "location",
                    "providers",
                    "add-test-provider",
                    provider,
                    *flags[provider],
                )
                self.adb.shell(
                    target,
                    "cmd",
                    "location",
                    "providers",
                    "set-test-provider-enabled",
                    provider,
                    "true",
                )
            self.position = position
            self.last_verified = 0.0
            self.tick()
        except Exception:
            self.recovery = True
            failure = self.health.copy()
            try:
                self.restore()
            except Exception:
                pass  # Keep the journal and require explicit recovery after reconnect.
            self.health = failure
            raise

    def tick(self):
        if not self.session or self.recovery or self.position is None:
            return
        longitude, latitude = self.position
        try:
            due = (
                not self.last_verified
                or time.monotonic() - self.last_verified >= self.options.get("verify_interval", 5)
            )
            # Check the previous fix before overwriting it, so drift is not
            # concealed by the next successful write.
            if due and self.last_verified:
                self.verify_position()
            for provider in self.session["providers"]:
                self.adb.shell(
                    self.session["serial"],
                    "cmd",
                    "location",
                    "providers",
                    "set-test-provider-location",
                    provider,
                    "--location",
                    f"{latitude:.8f},{longitude:.8f}",
                    "--accuracy",
                    "10",
                )
            if due:
                self.verify_position()
        except Exception:
            self.health["verified"] = False
            self.health.setdefault("reason", "command_failed")
            self.recovery = True
            raise

    def verify_position(self):
        if not self.session or self.position is None:
            return
        enabled = (
            self.adb.shell(self.session["serial"], "cmd", "location", "is-location-enabled").strip()
            == "true"
        )
        dump = self.adb.shell(self.session["serial"], "dumpsys", "location")
        positions = mock_positions(dump)
        longitude, latitude = self.position
        failed = [
            name
            for name in self.session["providers"]
            if not enabled
            or name not in positions
            or abs(positions[name][0] - longitude) > 0.00001
            or abs(positions[name][1] - latitude) > 0.00001
        ]
        self.health = {
            "verified": not failed,
            "providers": list(self.session["providers"]),
            "failed": failed,
        }
        if failed:
            self.health["reason"] = (
                "location_disabled"
                if not enabled
                else "missing_readback"
                if any(name not in positions for name in failed)
                else "drift"
            )
            detail = {
                "location_disabled": "系统定位开关已关闭",
                "missing_readback": "缺少可核验的系统坐标",
                "drift": "系统坐标偏离目标位置",
            }[self.health["reason"]]
            raise DeviceError(
                "系统定位回读未通过（"
                + ", ".join(failed)
                + "）："
                + detail
                + "。已暂停更新；请查看恢复状态或导出诊断。"
            )
        self.last_verified = time.monotonic()

    def restore(self):
        if not self.session:
            return
        self.recovery = True
        target = self.session["serial"]
        self._connected(target)
        for provider in list(reversed(self.session["providers"])):
            self.adb.shell(target, "cmd", "location", "providers", "remove-test-provider", provider)
            self.session["providers"].remove(provider)
            self._save()
        self.adb.shell(
            target,
            "appops",
            "set",
            self.session["uid"],
            "android:mock_location",
            self.session["mode"],
        )
        self.path.unlink(missing_ok=True)
        self.session, self.position, self.recovery = None, None, False
        self.health = {"verified": False, "providers": []}
        self.last_verified = 0.0
