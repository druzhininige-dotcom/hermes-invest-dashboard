"""Нужен ли рестарт бота: файлы на диске новее, чем запущенный процесс.

Правило: имена переменных и функций — ТОЛЬКО латиница. Кириллица допустима лишь
в текстах для человека: консоль VPS её искажает, а Python путает похожие буквы
(К кириллическое ≠ K латинское) — на этом скрипт уже падал.

Что делает (только чтение):
  0. находит процесс бота по ARGS (bot_signals) и печатает его PID со временем старта;
  1. сравнивает mtime bot_signals.py / signal_bot_cmds.py / follow_up.py со стартом;
  2. импортирует настоящий signal_bot_cmds и проверяет функцию статистики;
  3. вердикт: нужен рестарт или в памяти актуальный код.

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_stale.py -o /tmp/st.py && /opt/hermes/venv/bin/python -X utf8 /tmp/st.py
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

APP_DIR = Path("/opt/hermes/app")
FILES = ("bot_signals.py", "signal_bot_cmds.py", "follow_up.py")
MARK = b"bot_signals"


def bot_process() -> tuple[int, datetime | None]:
    """PID живого бота и время старта — по cmdline, имя службы не угадываем."""
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except FileNotFoundError:
        return 0, None
    for pid in pids:
        try:
            if MARK not in open(f"/proc/{pid}/cmdline", "rb").read():
                continue
            return int(pid), datetime.fromtimestamp(os.stat(f"/proc/{pid}").st_ctime, timezone.utc)
        except OSError:
            continue
    return 0, None


def mtime(path: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def main() -> int:
    problems = 0

    print("=== 0. процесс бота ===")
    pid, started = bot_process()
    print(f"PID {pid}, запущен: {started:%Y-%m-%d %H:%M:%S} UTC" if pid
          else "процесс не найден (не Linux? или бот не запущен)")

    print("\n=== 1. файлы на диске ===")
    newer = []
    for name in FILES:
        stamped = mtime(APP_DIR / name)
        if stamped is None:
            print(f"  {name}: НЕТ ФАЙЛА")
            problems += 1
            continue
        late = started and stamped > started
        print(f"  {name}: {stamped:%Y-%m-%d %H:%M:%S} UTC"
              + ("  <- НОВЕЕ ПРОЦЕССА: в памяти старая версия" if late else ""))
        if late:
            newer.append(name)

    print("\n=== 2. что реально загружено ===")
    sys.path.insert(0, str(APP_DIR))
    try:
        import signal_bot_cmds
        where = Path(getattr(signal_bot_cmds, "__file__", "?"))
        print(f"  модуль: {where}")
        print(f"  mtime:  {mtime(where)}")
        names = [n.encode("unicode_escape").decode() for n in dir(signal_bot_cmds)
                 if "stats" in n or "_" in n][:6]
        print(f"  имена:  {names}")
        has_stats = any("\u0441\u0442\u0430\u0442\u0438\u0441\u0442\u0438\u043a" in n
                        for n in dir(signal_bot_cmds))
        print(f"  функция статистики: {'ЕСТЬ' if has_stats else 'НЕТ'}")
        problems += 0 if has_stats else 1
    except Exception as e:
        print(f"  модуль не загрузился: {type(e).__name__}: {e}")
        problems += 1

    print("\n=== 3. вердикт ===")
    if newer:
        print("НУЖЕН РЕСТАРТ: файлы новее процесса ->", ", ".join(newer))
        problems += 1
    elif started:
        print("все файлы старше процесса — в памяти актуальный код")
    print(f"\nИТОГ: проблем: {problems}")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
