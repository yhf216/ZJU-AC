"""Exercise unified USB upgrade/reinstall with inert files and no registrations."""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    sys.path.insert(0, str(ROOT))
    from scripts.build_windows import find_compiler

    base = (ROOT / "build" / f"installer-unified-{time.time_ns()}").resolve()
    assert base.is_relative_to((ROOT / "build").resolve())
    base.mkdir(parents=True)
    compiler = find_compiler()
    core, old_android, tools, output = [
        base / name for name in ("core", "old-android", "tools", "setups")
    ]
    for directory in (core, old_android, tools, output):
        directory.mkdir()
    (core / "ZJU-AC.exe").write_bytes(b"dummy core - never executed")
    (old_android / "ZJU-AC-Android.exe").write_bytes(b"dummy legacy Android - never executed")
    (tools / "adb.exe").write_bytes(b"dummy tool - never executed")
    (tools / "manifest.json").write_text("{}", "utf-8")

    def run(command, name):
        with (base / f"{name}.log").open("w", encoding="utf-8") as stream:
            return subprocess.run(
                [str(item) for item in command],
                stdout=stream,
                stderr=subprocess.STDOUT,
                timeout=90,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            ).returncode

    def compile_script(script, defines, name):
        assert (
            run([compiler, *[f"/D{k}={v}" for k, v in defines.items()], script], f"compile-{name}")
            == 0
        )

    def legacy_script(name, app_id, files):
        script = base / f"{name}.iss"
        script.write_text(
            f"[Setup]\nAppId={app_id}\nAppName=Installer fixture\nAppVersion=0.14.2\n"
            "DefaultDirName={src}\\fixture\nPrivilegesRequired=lowest\n"
            "CreateUninstallRegKey=no\nUsePreviousAppDir=no\n"
            "ArchitecturesAllowed=x64compatible\nArchitecturesInstallIn64BitMode=x64compatible\n"
            f"OutputDir={output}\nOutputBaseFilename={name}\n[Files]\n" + files,
            encoding="utf-8",
        )
        compile_script(script, {}, name)
        return output / f"{name}.exe"

    legacy_core = legacy_script(
        "legacy-core",
        "ZJUAC-Core-Ownership-Test",
        f'Source: "{core}\\*"; DestDir: "{{app}}"\n'
        f'Source: "{old_android}\\*"; DestDir: "{{app}}\\components\\android-location"\n',
    )
    legacy_child = legacy_script(
        "legacy-child",
        "ZJUAC-Android-Legacy-Test",
        f'Source: "{old_android}\\*"; DestDir: "{{app}}"\n',
    )
    compile_script(
        ROOT / "scripts/windows_installer.iss",
        {
            "OwnershipTest": 1,
            "AppVersion": "0.15.0",
            "PayloadDir": core,
            "AndroidResourcesDir": tools,
            "OutputDir": output,
            "IconFile": ROOT / "build/windows/app.ico",
        },
        "unified",
    )
    setup = output / "ZJU-AC-Setup-0.15.0.exe"
    options = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/NOICONS"]

    def install(program, target, name, extra=()):
        assert target.resolve().is_relative_to(base)
        return run([program, *options, f"/DIR={target}", *extra], f"install-{name}")

    def uninstall(target, name):
        assert target.resolve().is_relative_to(base)
        uninstaller = target / "unins000.exe"
        assert uninstaller.is_file()
        code = run([uninstaller, *options], f"uninstall-{name}")
        if code == 0:
            deadline = time.monotonic() + 10
            while uninstaller.exists() and time.monotonic() < deadline:
                time.sleep(0.1)
        return code

    target = base / "installed"
    assert install(legacy_core, target, "legacy-core") == 0
    legacy = target / "components/android-location/data"
    legacy.mkdir()
    (legacy / "config.toml").write_text("legacy config", "utf-8")
    standalone = target / "addons/android-location"
    assert install(legacy_child, standalone, "legacy-child") == 0
    (standalone / "data").mkdir()
    (standalone / "data/config.toml").write_text("newer standalone config", "utf-8")
    assert install(setup, target, "unify", ["/TYPE=full"]) == 0
    data = target / "data/android"
    config = data / "config.toml"
    assert config.read_text("utf-8") == "newer standalone config"
    assert (legacy / "config.toml").read_text("utf-8") == "legacy config"
    assert not (standalone / "ZJU-AC-Android.exe").exists()
    assert not (legacy.parent / "ZJU-AC-Android.exe").exists()
    assert (standalone / "data/config.toml").exists()
    assert (target / "drivers/android/adb.exe").exists()
    assert not (target / "ZJU-AC-Android.exe").exists()
    config.write_text("current user settings", "utf-8")
    assert install(setup, target, "overwrite", ["/TYPE=full"]) == 0
    assert config.read_text("utf-8") == "current user settings"
    journal = data / "session.json"
    journal.write_text("pending fixture", "utf-8")
    assert uninstall(target, "pending") != 0
    assert (target / "ZJU-AC.exe").exists()
    journal.unlink()
    assert uninstall(target, "main") == 0
    assert not (target / "ZJU-AC.exe").exists()
    assert not (target / "drivers/android/adb.exe").exists()
    assert config.read_text("utf-8") == "current user settings"
    assert install(setup, target, "reinstall", ["/TYPE=full"]) == 0
    assert config.read_text("utf-8") == "current user settings"
    assert uninstall(target, "reinstall") == 0
    standard = base / "standard"
    assert install(setup, standard, "standard", ["/TYPE=standard"]) == 0
    assert not (standard / "drivers/android/adb.exe").exists()
    assert uninstall(standard, "standard") == 0
    report = {
        "single_main_program": True,
        "legacy_window_retired": True,
        "legacy_data_preserved_and_migrated": True,
        "overwrite_install_keeps_config": True,
        "reinstall_after_uninstall_keeps_config": True,
        "tools_uninstalled_with_main": True,
        "pending_recovery_blocks_uninstall": True,
        "optional_tools_excluded_by_default": True,
        "production_software_installed": False,
        "uninstall_registry_created": False,
    }
    (base / "result.json").write_text(json.dumps(report, indent=2), "utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
