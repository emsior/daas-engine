"""append_audit_line trzyma zamek systemu: dwa procesy nie przeplataja linii JSON."""
from __future__ import annotations

import json
import os
import sys
import time
from multiprocessing import get_context
from pathlib import Path

from app.core.policy import append_audit_line, audit_os_lock_file
from tests.support import append_audit_line_signaled, append_audit_lines

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl


def _lock(fd: int) -> None:
    if sys.platform == "win32":
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return
    fcntl.flock(fd, fcntl.LOCK_EX)


def _unlock(fd: int) -> None:
    if sys.platform == "win32":
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        return
    fcntl.flock(fd, fcntl.LOCK_UN)


def test_concurrent_processes_do_not_interleave_lines(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    ctx = get_context("spawn")
    procs = [ctx.Process(target=append_audit_lines, args=(str(log), proc, 25)) for proc in range(4)]
    for proc in procs:
        proc.start()
    for proc in procs:
        proc.join(30)
        assert proc.exitcode == 0
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 100
    assert {(row["proc"], row["i"]) for row in rows} == {(p, i) for p in range(4) for i in range(25)}


def test_append_waits_until_the_os_lock_is_released(tmp_path: Path):
    log = tmp_path / "audit.jsonl"
    log.write_text("", encoding="utf-8")
    target = audit_os_lock_file(log)
    if target != log:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.stat().st_size < 1:
            target.write_bytes(b"\0")
    started = tmp_path / "started"
    finished = tmp_path / "finished"
    fd = os.open(target, os.O_RDWR)
    try:
        _lock(fd)
        proc = get_context("spawn").Process(
            target=append_audit_line_signaled, args=(str(log), str(started), str(finished)))
        proc.start()
        deadline = time.monotonic() + 20
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert started.exists()
        time.sleep(0.4)
        assert not finished.exists()
        assert proc.is_alive()
        _unlock(fd)
        proc.join(15)
        assert proc.exitcode == 0
        assert finished.exists()
    finally:
        os.close(fd)
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line]
    assert rows == [{"proc": 1, "i": 0, "pad": "x" * 40}]
    # sam watek nadal dopisuje po zwolnieniu zamka systemu
    append_audit_line(log, {"proc": 0, "i": 1})
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
