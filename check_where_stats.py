"""Почему /audit отвечает, а /stats нет: сравнить регистрации в живом файле бота.

Ищет все .py в /opt/hermes/app (плоский список + подкаталоги), в каждом ищет
строки с регистрацией команд: Command(...) / add_handler / filters.Regex, а также
что импортирует signal_bot_cmds. Печатает, где /stats и где /audit.

Только чтение, в Telegram не ходит.
"""
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

APP = Path("/opt/hermes/app")


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def cmdline_of(pid):
    try:
        return open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return None


def find_proc():
    """Процесс, у которого в cmdline есть /opt/hermes/app и .py, но нет /tmp."""
    try:
        pids = sorted((p for p in os.listdir("/proc") if p.isdigit()), key=int)
    except OSError:
        return []
    found = []
    for pid in pids:
        line = cmdline_of(pid)
        if not line or "/opt/hermes/app" not in line or "/tmp/" in line:
            continue
        if "venv" not in line and "python" not in line:
            continue
        try:
            started = utc(os.stat(f"/proc/{pid}").st_ctime)
        except OSError:
            started = "?"
        found.append((pid, started, line))
    return found


def main():
    print("=== 0. процессы приложения ===")
    procs = find_proc()
    if not procs:
        print("  ни одного процесса не найдено")
    for pid, started, line in procs:
        print(f"  PID {pid} | {started} | {line[:170]}")
        script = [p for p in line.split() if p.endswith(".py")]
        if script:
            path = Path(script[-1])
            print(f"    файл: {path.name} -> существует: {path.exists()}")
            if path.exists():
                print(f"    mtime: {utc(path.stat().st_mtime)}, размер: {path.stat().st_size} байт")

    print("\n=== 1. где регистрация stats и где audit ===")
    files = sorted(set(p for p in APP.rglob("*.py") if "__pycache__" not in str(p)))
    hits_stats, hits_audit = [], []
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for probe, bucket in (("stats", hits_stats), ("audit", hits_audit)):
            for i, ln in enumerate(text.splitlines(), 1):
                if probe in ln and ("Command" in ln or "Regex" in ln or "add_handler" in ln):
                    bucket.append((p, i, ln.strip()[:150]))

    print(f"  файлов просканировано: {len(files)}")
    print(f"\n  -- строки со stats ({len(hits_stats)}) --")
    for p, i, ln in hits_stats:
        print(f"    {p.name}:{i}  {ln}")
    print(f"\n  -- строки со audit ({len(hits_audit)}) --")
    for p, i, ln in hits_audit:
        print(f"    {p.name}:{i}  {ln}")

    print("\n=== 2. кто импортирует signal_bot_cmds ===")
    for p in files:
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "signal_bot_cmds" in text:
            names = re.findall(r"signal_bot_cmds[^\n]{0,90}", text)[:3]
            print(f"  {p.name}: {names}")

    print("\n=== 3. вердикт ===")
    stats_files = {p.name for p, _, _ in hits_stats}
    audit_files = {p.name for p, _, _ in hits_audit}
    if not stats_files:
        print("  регистрации stats НЕ НАЙДЕНО ни в одном файле -> отсюда и тишина")
    if stats_files and audit_files and stats_files == audit_files:
        print("  stats и audit в одних файлах -> различать надо в обработчике")
    print(f"\nИТОГ: файлов со stats: {len(stats_files)}, с audit: {len(audit_files)}")
    return 0 if stats_files and audit_files else 1


if __name__ == "__main__":
    sys.exit(main())
