"""Pomocniki wspolne dla testow (importowane jawnie: `from tests.support import ...`)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app.core.policy import append_audit_line

#: Zmienne srodowiska, bez ktorych interpreter/narzedzia nie startuja; reszta jest celowo odcinana
#: (test ma dowiesc, ze podproces nie polega na innych zmiennych DAAS_*).
_OS_ESSENTIAL_ENV = ("PATH", "HOME") if os.name != "nt" else (
    "PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC", "PATHEXT", "TEMP", "TMP",
    "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PROGRAMDATA", "USERNAME", "USERDOMAIN")


def minimal_subprocess_env(home: Path, **extra: str) -> dict[str, str]:
    """Srodowisko dla podprocesu: tylko zmienne systemowe + `extra`; `HOME`/`USERPROFILE` wskazuje `home`."""
    env = {k: os.environ[k] for k in _OS_ESSENTIAL_ENV if k in os.environ}
    env.setdefault("PATH", "/usr/bin:/bin" if os.name != "nt" else os.environ.get("PATH", ""))
    exe_dir = str(Path(sys.executable).parent)
    if exe_dir not in env["PATH"].split(os.pathsep):
        env["PATH"] = exe_dir + os.pathsep + env["PATH"]
    env["HOME"] = str(home)
    if os.name == "nt":
        env["USERPROFILE"] = str(home)
    env.update(extra)
    return env


def append_audit_lines(path: str, proc_id: int, count: int) -> None:
    """Dopisuje `count` linii audytu. Cel `multiprocessing` (musi byc importowalny przy starcie `spawn`)."""
    log = Path(path)
    for i in range(count):
        append_audit_line(log, {"proc": proc_id, "i": i, "pad": "x" * 80})


def append_audit_line_signaled(path: str, started: str, finished: str) -> None:
    """Sygnalizuje start, dopisuje jedna linie, sygnalizuje koniec. Do testu zamka miedzy procesami."""
    Path(started).write_text("1", encoding="utf-8")
    append_audit_line(Path(path), {"proc": 1, "i": 0, "pad": "x" * 40})
    Path(finished).write_text("1", encoding="utf-8")


def assert_private_file(path: Path) -> None:
    """Plik czyta i zapisuje tylko wlasciciel: POSIX = tryb 0600, Windows = DACL z jednym wpisem (R,W)."""
    assert path.is_file()
    if os.name != "nt":
        assert oct(path.stat().st_mode & 0o777) == "0o600"
        return
    out = subprocess.run(["icacls", str(path)], capture_output=True, text=True, check=True).stdout  # noqa: S603, S607
    aces = [line for line in out.splitlines() if ":(" in line]
    assert len(aces) == 1 and "(R,W)" in aces[0], out
