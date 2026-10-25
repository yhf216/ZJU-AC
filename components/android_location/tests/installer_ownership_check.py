"""Exercise real uninstall logs using dummy files, no registration or shortcuts."""

import json
import subprocess
import time
from pathlib import Path

from scripts.build_windows import find_compiler

ROOT = Path(__file__).resolve().parents[3]


def run(command, log):
    with log.open("w", encoding="utf-8") as stream:
        return subprocess.run(
            [str(item) for item in command],
            stdout=stream,
            stderr=subprocess.STDOUT,
            timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).returncode


def main():
    base = (ROOT / "build" / f"installer-ownership-{time.time_ns()}").resolve()
    if not base.is_relative_to((ROOT / "build").resolve()):
        raise RuntimeError("Test directory must stay within the workspace build directory")
    base.mkdir(parents=True, exist_ok=False)
    compiler = find_compiler()
    icon = ROOT / "build/windows/app.ico"
    core, android, output = base / "core", base / "android", base / "setups"
    for directory in (core, android, output):
        directory.mkdir()
    (core / "ZJU-AC.exe").write_bytes(b"dummy core - never executed")
    (android / "ZJU-AC-Android.exe").write_bytes(b"dummy addon - never executed")
    (android / "_internal").mkdir()
    (android / "_internal/fixture.txt").write_text("owned by addon", "utf-8")

    def compile_script(script, defines, name):
        code = run(
            [compiler, *[f"/D{k}={v}" for k, v in defines.items()], script],
            base / f"compile-{name}.log",
        )
        assert code == 0, f"Compiler failed: {name}"

    # An old main installer owns the legacy Android files. Its uninstall log is
    # deliberately retained across upgrade to reproduce cumulative ownership.
    legacy_script = base / "legacy.iss"
    legacy_script.write_text(
        "[Setup]\nAppId=ZJUAC-Core-Ownership-Test\nAppName=Ownership test\n"
        "AppVersion=0.14.1\nDefaultDirName={src}\\fixture\nPrivilegesRequired=lowest\n"
        "CreateUninstallRegKey=no\nUsePreviousAppDir=no\n"
        "ArchitecturesAllowed=x64compatible\nArchitecturesInstallIn64BitMode=x64compatible\n"
        f"OutputDir={output}\nOutputBaseFilename=legacy\n"
        f'[Files]\nSource: "{core}\\*"; DestDir: "{{app}}"\n'
        f'Source: "{android}\\*"; DestDir: "{{app}}\\components\\android-location"; '
        "Flags: recursesubdirs createallsubdirs\n",
        encoding="utf-8",
    )
    compile_script(legacy_script, {}, "legacy")
    child_script = ROOT / "components/android_location/installer.iss"
    compile_script(
        child_script,
        {
            "OwnershipTest": 1,
            "ComponentVersion": "0.1.2",
            "PayloadDir": android,
            "OutputDir": output,
            "IconFile": icon,
        },
        "child",
    )
    child_setup = output / "Android-USB-Location-Setup-0.1.2.exe"
    compile_script(
        ROOT / "scripts/windows_installer.iss",
        {
            "OwnershipTest": 1,
            "AppVersion": "0.14.2",
            "PayloadDir": core,
            "AndroidSetupFile": child_setup,
            "OutputDir": output,
            "IconFile": icon,
        },
        "parent",
    )
    parent_setup = output / "ZJU-AC-Setup-0.14.2.exe"
    options = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/NOICONS"]

    def install(setup, target, name, extra=()):
        target = target.resolve()
        assert target.is_relative_to(base)
        return run([setup, *options, f"/DIR={target}", *extra], base / f"install-{name}.log")

    def uninstall(target, name):
        target = target.resolve()
        assert target.is_relative_to(base)
        uninstaller = target / "unins000.exe"
        assert uninstaller.is_file()
        code = run([uninstaller, *options], base / f"uninstall-{name}.log")
        if code == 0:
            deadline = time.monotonic() + 10
            while uninstaller.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
        return code

    target = base / "installed"
    assert install(output / "legacy.exe", target, "legacy") == 0
    legacy_data = target / "components/android-location/data"
    legacy_data.mkdir()
    (legacy_data / "config.toml").write_text("legacy setting", "utf-8")
    (legacy_data / "logs").mkdir()
    (legacy_data / "logs/fixture.jsonl").write_text("legacy log", "utf-8")
    assert install(child_setup, legacy_data.parent, "reject-legacy-destination") != 0
    assert (
        legacy_data.parent / "ZJU-AC-Android.exe"
    ).read_bytes() == b"dummy addon - never executed"
    assert install(parent_setup, target, "upgrade", ["/TYPE=full"]) == 0
    addon = target / "addons/android-location"
    config = addon / "data/config.toml"
    assert config.read_text("utf-8") == "legacy setting"
    assert (legacy_data / "config.toml").read_text("utf-8") == "legacy setting"
    assert (addon / "data/logs/fixture.jsonl").read_text("utf-8") == "legacy log"

    # The component cannot be removed while a phone recovery is still pending.
    journal = addon / "data/session.json"
    journal.write_text("test recovery marker", "utf-8")
    assert uninstall(addon, "blocked") != 0
    assert (addon / "ZJU-AC-Android.exe").exists()
    journal.unlink()
    assert uninstall(addon, "child") == 0
    assert (target / "ZJU-AC.exe").read_bytes() == b"dummy core - never executed"
    assert not (addon / "ZJU-AC-Android.exe").exists()
    assert config.read_text("utf-8") == "legacy setting"

    assert install(child_setup, addon, "child-reinstall") == 0
    config.write_text("new setting", "utf-8")
    (addon / "data/logs/fixture.jsonl").unlink()
    assert install(parent_setup, target, "second-upgrade", ["/TYPE=full"]) == 0
    assert config.read_text("utf-8") == "new setting"
    assert not (addon / "data/logs/fixture.jsonl").exists()
    assert uninstall(target, "parent") == 0
    assert (addon / "ZJU-AC-Android.exe").exists()
    assert not (target / "components/android-location/ZJU-AC-Android.exe").exists()
    assert config.read_text("utf-8") == "new setting"
    assert uninstall(addon, "child-after-parent") == 0

    standard = base / "standard"
    assert install(parent_setup, standard, "standard", ["/TYPE=standard"]) == 0
    assert not (standard / "addons/android-location").exists()
    assert uninstall(standard, "standard") == 0
    report = {
        "legacy_data_migrated_without_deletion": True,
        "child_uninstall_keeps_core_and_data": True,
        "parent_uninstall_keeps_independent_child": True,
        "pending_recovery_blocks_uninstall": True,
        "upgrade_preserves_new_settings": True,
        "legacy_migration_runs_only_once": True,
        "standalone_setup_rejects_legacy_owned_path": True,
        "standard_install_excludes_child": True,
        "production_software_installed": False,
        "uninstall_registry_created": False,
    }
    (base / "result.json").write_text(json.dumps(report, indent=2), "utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
