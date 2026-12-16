"""Optional per-user macOS delivery for local_steward.py."""

from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

import kit_io
import paths

LABEL = "ai.allla.skillforge.weekly"
SCRIPT = Path(__file__).resolve().with_name("local_steward.py")


def job(store: Path, language: str, extra=()) -> dict:
    spec = {
        "Label": LABEL,
        "ProgramArguments": [
            sys.executable,
            "-I",
            "-B",
            str(SCRIPT),
            "--weekly",
            "--deliver",
            "--store",
            str(store),
            "--language",
            language,
            *extra,
        ],
        "RunAtLoad": True,
        "StartCalendarInterval": {"Weekday": 1, "Hour": 9, "Minute": 0},
        # Recover a missed login, failed scan or failed launch. A completed week is a no-op.
        "StartInterval": 3600,
        "EnvironmentVariables": {
            "PATH": os.environ.get("PATH", os.defpath),
            "SKILLFORGE_DATA": str(paths.data_dir()),
            "SKILLFORGE_STATE": str(paths.state_dir()),
            "SKILLFORGE_LOG": str(paths.skill_log_path()),
        },
    }

    if "--legacy-mac" in extra:
        home = paths.data_dir() / "local-steward"
        spec["EnvironmentVariables"].update(TZ="America/Sao_Paulo", LANG="pt_BR.UTF-8")
        spec["StandardOutPath"] = str(home / "delivery.log")
        spec["StandardErrorPath"] = str(home / "errors.log")
    return spec


def launch(action: str, plist: Path):
    domain = f"gui/{os.getuid()}"
    done = subprocess.run(["/bin/launchctl", action, domain, str(plist)], check=False, timeout=30)
    if done.returncode == 0:
        return
    # launchctl also fails to unload a job that is not loaded (unloaded by hand, or left behind by a
    # failed start). That is the state bootout was asked for, so the schedule can still be removed.
    if action == "bootout" and not _loaded(domain):
        return
    raise subprocess.CalledProcessError(done.returncode, done.args)


def _loaded(domain: str) -> bool:
    probe = subprocess.run(["/bin/launchctl", "print", f"{domain}/{LABEL}"], check=False, timeout=30,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return probe.returncode == 0


def configure(plist: Path, store: Path, language: str, remove: bool, *, extra=(), migrate=False):
    """Never overwrite another service. A failed upgrade restores the previous job."""
    if plist.is_symlink():
        raise ValueError("Refusing to replace a linked LaunchAgent.")
    old = None
    if plist.exists():
        try:
            old = plist.read_text(encoding="utf-8")
            current = plistlib.loads(old.encode())
        except Exception as exc:  # plistlib raises its own error or the XML parser's, which is no ValueError
            raise ValueError("The existing schedule cannot be read. It was left untouched.") from exc
        if not isinstance(current, dict):
            raise ValueError("The existing schedule cannot be read. It was left untouched.")
        args = current.get("ProgramArguments", [])
        home = paths.data_dir() / "local-steward"
        legacy = [
            "-B",
            "-I",
            str(home / "weekly.py"),
            "--agents",
            str(store.parent),
            "--reports",
            str(home / "reports"),
            "--deliver",
        ]
        same = args[1:6] == ["-I", "-B", str(SCRIPT), "--weekly", "--deliver"]
        if (
            current.get("Label") == LABEL
            and args[1:] == legacy
            and migrate
            and not remove
            and "--legacy-mac" in extra
            and store.name == "skills"
        ):
            backup = plist.with_suffix(".plist.bak")
            if backup.is_symlink() or (backup.exists() and backup.read_bytes() != plist.read_bytes()):
                raise ValueError("A different migration backup already exists")
            if not backup.exists():
                kit_io.atomic_write_text(backup, old)
        elif current.get("Label") != LABEL or not same:
            raise ValueError("Another local steward already owns this schedule. It was left untouched.")
        launch("bootout", plist)
    if remove:
        if old is not None:
            plist.unlink()
        return
    try:
        kit_io.atomic_write_text(plist, plistlib.dumps(job(store, language, extra)).decode())
        launch("bootstrap", plist)
    except (OSError, ValueError, subprocess.SubprocessError):
        if old is None:
            plist.unlink(missing_ok=True)
        else:
            kit_io.atomic_write_text(plist, old)
            launch("bootstrap", plist)
        raise


def deliver(path: Path, language: str, summary: str = ""):
    subprocess.run(["/usr/bin/open", "-g", str(path)], check=True, timeout=30)
    notify(
        summary
        or (
            "Seu relatório semanal de skills está pronto."
            if language == "pt-BR"
            else "Your weekly skill report is ready."
        )
    )


def notify(message):
    script = 'on run argv\n display notification (item 1 of argv) with title "allla Skill-Forge"\nend run'
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script, message], check=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        # Reopening a delivered report every hour would be worse than a missing banner.
        print("The report opened but macOS could not display a notification.", file=sys.stderr)
