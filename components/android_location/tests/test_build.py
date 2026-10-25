import hashlib
import json
import zipfile
from pathlib import Path

from components.android_location import build


def test_preparation_does_not_rewrite_identical_running_adb(tmp_path, monkeypatch):
    component = tmp_path / "component"
    component.mkdir()
    archive = tmp_path / "tools.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("platform-tools/adb.exe", b"verified-test-resource")
    (component / "tools.lock.json").write_text(
        json.dumps(
            {
                "version": "test",
                "url": "https://example.invalid/not-downloaded",
                "sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
                "files": ["adb.exe"],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(build, "ROOT", tmp_path)
    monkeypatch.setattr(build, "COMPONENT", component)
    target = build.prepare_resources(archive)

    def locked(*args, **kwargs):
        raise PermissionError("Running executable cannot be replaced")

    monkeypatch.setattr(Path, "write_bytes", locked)
    assert build.prepare_resources(archive) == target
    assert (target / "adb.exe").read_bytes() == b"verified-test-resource"
