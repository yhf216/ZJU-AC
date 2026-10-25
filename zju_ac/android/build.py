"""Stage pinned ADB communication tools for the main installer."""

import hashlib
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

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
