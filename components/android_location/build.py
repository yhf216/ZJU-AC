"""Stage pinned ADB tools and build the separate optional Windows application."""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parents[2]
COMPONENT = Path(__file__).resolve().parent


def prepare_resources(archive=None):
    lock = json.loads((COMPONENT / "tools.lock.json").read_text("utf-8"))
    archive = archive or ROOT / "build/android-download/platform-tools-windows.zip"
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(lock["url"], archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != lock["sha256"]:
        raise RuntimeError("ADB archive checksum mismatch; review and update the pinned tool lock.")
    target = ROOT / "build/android-resources"
    target.mkdir(parents=True, exist_ok=True)
    checksums = {}
    with zipfile.ZipFile(archive) as bundle:
        for name in lock["files"]:
            if Path(name).name != name:
                raise ValueError("Invalid ADB resource name")
            content = bundle.read("platform-tools/" + name)
            destination = target / name
            # Windows locks a running adb.exe. Identical verified resources do
            # not need replacement when rebuilding during a debugging session.
            if not destination.is_file() or destination.read_bytes() != content:
                destination.write_bytes(content)
            checksums[name] = hashlib.sha256(content).hexdigest()
    (target / "manifest.json").write_text(
        json.dumps(
            {"version": lock["version"], "source": lock["url"], "files": checksums}, indent=2
        ),
        encoding="utf-8",
    )
    if (ROOT / "location.md").is_file():
        shutil.copy2(ROOT / "location.md", target / "location.md")
    return target


def build(icon):
    resource = prepare_resources()
    directory = ROOT / "build/windows/android"
    directory.mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--noupx",
        "--name",
        "ZJU-AC-Android",
        "--icon",
        str(icon),
        "--distpath",
        str(directory / "payload"),
        "--workpath",
        str(directory / "work"),
        "--specpath",
        str(directory),
        "--paths",
        str(ROOT),
        "--hidden-import",
        "PySide6.QtQuickControls2",
    ]
    for name in (
        "pytest",
        "pymobiledevice3",
        "zju_ac",
        "IPython",
        "numpy",
        "PIL",
        "PySide6.QtWebEngineCore",
    ):
        command += ["--exclude-module", name]
    for source, destination in (
        (COMPONENT / "qml", "android_location/qml"),
        (COMPONENT / "config.toml", "android_location"),
        (resource, "android-resources"),
    ):
        command += ["--add-data", f"{source}{os.pathsep}{destination}"]
    command.append(str(COMPONENT / "entry.py"))
    environment = os.environ.copy()
    environment["PYINSTALLER_CONFIG_DIR"] = str(directory / "cache")
    subprocess.run(command, cwd=ROOT, check=True, env=environment)
    return directory / "payload/ZJU-AC-Android"


def build_installer(compiler, payload, icon):
    output = ROOT / "dist/addons"
    subprocess.run(
        [
            str(compiler),
            f"/DComponentVersion={__version__}",
            f"/DPayloadDir={payload}",
            f"/DOutputDir={output}",
            f"/DIconFile={icon}",
            str(COMPONENT / "installer.iss"),
        ],
        cwd=ROOT,
        check=True,
    )
    return output / f"Android-USB-Location-Setup-{__version__}.exe"


if __name__ == "__main__":
    if "--prepare-only" in sys.argv:
        print(prepare_resources())
    else:
        build(ROOT / "build/windows/app.ico")
