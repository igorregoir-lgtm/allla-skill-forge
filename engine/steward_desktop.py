"""Native per-user scheduling, delivery and retry alerts. No shell-evaluated paths."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import kit_io
import steward_macos as mac

UNIT = "skill-forge-weekly"
OWNER = "# Managed by allla Skill-Forge weekly reports\n"


def systemctl(*args):
    subprocess.run(["systemctl", "--user", *args], timeout=30, check=True)


def quote(value):
    if any(ord(ch) < 32 for ch in value):
        raise ValueError("Control characters in a scheduled argument")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%").replace("$", "$$") + '"'


def linux(folder, argv, remove):
    service = folder / (UNIT + ".service")
    timer = folder / (UNIT + ".timer")
    old = {}
    for path in (service, timer):
        if path.is_symlink():
            raise ValueError("Refusing to replace a linked unit")
        if path.exists():
            text = path.read_text(encoding="utf-8")
            if not text.startswith(OWNER):
                raise ValueError("Another service owns this schedule")
            old[path] = text
    if remove:
        if not old:
            return
        if timer in old:
            systemctl("disable", "--now", timer.name)
        for path in old:
            path.unlink()
        systemctl("daemon-reload")
        return
    runner = OWNER + "[Unit]\nDescription=Skill-Forge weekly report\n[Service]\nType=oneshot\n"
    runner += "UMask=0077\nExecStart=" + " ".join(quote(v) for v in argv) + "\n"
    clock = (
        OWNER
        + """[Unit]
Description=Skill-Forge weekly report schedule
[Timer]
OnCalendar=Mon *-*-* 09:00:00
OnCalendar=hourly
OnStartupSec=1min
Persistent=true
AccuracySec=1s
[Install]
WantedBy=timers.target
"""
    )
    try:
        kit_io.atomic_write_text(service, runner)
        kit_io.atomic_write_text(timer, clock)
        systemctl("daemon-reload")
        systemctl("enable", "--now", timer.name)
        systemctl("start", "--no-block", service.name)
    except (OSError, subprocess.SubprocessError):
        if timer not in old and timer.is_file():
            try:
                systemctl("disable", "--now", timer.name)
            except (OSError, subprocess.SubprocessError):
                pass
        for path in (timer, service):
            if path in old:
                kit_io.atomic_write_text(path, old[path])
            else:
                path.unlink(missing_ok=True)
        systemctl("daemon-reload")
        raise


# Only fixed PowerShell code is evaluated. Paths travel through the child environment.
WINDOWS_TASK = r"""
$ErrorActionPreference = 'Stop'
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$name = 'allla Skill-Forge weekly ' + $identity.User.Value
$marker = 'Managed by allla Skill-Forge weekly reports'
$old = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name }
if ($old -and $old.Description -ne $marker) { throw 'Another task owns this schedule' }
if ($env:SF_MODE -eq 'remove') {
    if ($old) { Unregister-ScheduledTask -TaskPath '\' -TaskName $name -Confirm:$false }
    exit 0
}
$action = New-ScheduledTaskAction -Execute $env:SF_PROGRAM -Argument $env:SF_ARGUMENTS
$login = New-ScheduledTaskTrigger -AtLogOn -User $identity.Name
$weekly = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At ([datetime]::Today.AddHours(9))
$retry = New-ScheduledTaskTrigger -Once -At ((Get-Date).AddHours(1)) -RepetitionInterval (New-TimeSpan -Hours 1)
$user = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$task = New-ScheduledTask -Action $action -Principal $user -Trigger @($login, $weekly, $retry) -Settings $settings -Description $marker
if ($task.Triggers.Count -ne 3 -or $task.Actions[0].Arguments -ne $env:SF_ARGUMENTS) { throw 'Invalid schedule' }
if ($env:SF_MODE -eq 'validate') { exit 0 }
if ($old) { $previous = Export-ScheduledTask -TaskPath '\' -TaskName $name }
Register-ScheduledTask -TaskPath '\' -TaskName $name -InputObject $task -Force:([bool]$old) | Out-Null
try { Start-ScheduledTask -TaskPath '\' -TaskName $name }
catch {
    if ($old) { Register-ScheduledTask -TaskPath '\' -TaskName $name -Xml $previous -Force | Out-Null }
    else { Unregister-ScheduledTask -TaskPath '\' -TaskName $name -Confirm:$false }
    throw
}
"""


def powershell(script, values):
    exe = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run(
        [str(exe), "-NoProfile", "-NonInteractive", "-Command", script],
        check=True,
        timeout=60,
        env={**os.environ, **values},
    )


def windows(argv, remove, *, validate=False):
    powershell(
        WINDOWS_TASK,
        {
            "SF_PROGRAM": argv[0],
            "SF_ARGUMENTS": subprocess.list2cmdline(argv[1:]),
            "SF_MODE": "validate" if validate else "remove" if remove else "install",
        },
    )


def configure(store, language, remove, extra, migrate):
    if sys.platform == "darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / (mac.LABEL + ".plist")
        mac.configure(plist, store, language, remove, extra=extra, migrate=migrate)
        return
    job = mac.job(store, language, extra)
    argv = job["ProgramArguments"]
    env = job["EnvironmentVariables"]
    for key in ("DATA", "STATE", "LOG"):
        argv.extend(["--" + key.lower() + "-path", env["SKILLFORGE_" + key]])
    if sys.platform == "win32":
        windowless = Path(argv[0]).with_name("pythonw.exe")
        if windowless.is_file():
            argv[0] = str(windowless)
        windows(argv, remove)
    elif sys.platform.startswith("linux"):
        config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        if not remove and not shutil.which("xdg-open"):
            raise ValueError("Desktop delivery needs xdg-open.")
        linux(config / "systemd/user", argv, remove)
    else:
        raise ValueError("Automatic delivery requires macOS, Windows or a Linux desktop")


def notify(message):
    try:
        if sys.platform == "darwin":
            mac.notify(message)
        elif sys.platform == "win32":
            powershell(
                "$null = (New-Object -ComObject WScript.Shell).Popup($env:SF_MESSAGE,10,'allla Skill-Forge',64)",
                {"SF_MESSAGE": message},
            )
        else:
            subprocess.run(["notify-send", "allla Skill-Forge", message], timeout=15, check=True)
    except (OSError, subprocess.SubprocessError):
        if sys.stderr:
            print("Desktop notification unavailable", file=sys.stderr)


def deliver(target, language, summary):
    if sys.platform == "darwin":
        mac.deliver(target, language, summary)
        return
    if sys.platform == "win32":
        os.startfile(str(target))
    else:
        subprocess.run(["xdg-open", str(target)], timeout=30, check=True)
    notify(summary)


def failure(home, now, language):
    home.mkdir(mode=0o700, exist_ok=True, parents=True)
    marker = home / "falha.txt"
    day = now.date().isoformat()
    with kit_io.exclusive_lock(home / ".alert.lock"):
        if marker.is_file() and not marker.is_symlink() and marker.read_text(encoding="utf-8").startswith(day):
            return
        kit_io.atomic_write_text(marker, day + "\n")
        notify(
            "Não consegui concluir o relatório de skills. Tentarei novamente em uma hora."
            if language == "pt-BR"
            else "Could not deliver your skill report. Retrying in an hour."
        )
