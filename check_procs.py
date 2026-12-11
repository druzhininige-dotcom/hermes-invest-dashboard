"""Кто на самом деле крутит бота: полный список python-процессов и их cmdline.

Почему: третий раз не могу найти процесс по имени файла. Значит имя не угадывается.
Печатаем ВСЕ процессы, где в cmdline есть python или hermes, с PID, временем старта
и полной командой. Дальше имя берём из вывода, а не из головы.

Только чтение, только латинские идентификаторы.

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_procs.py -o /tmp/pr.py && /opt/hermes/venv/bin/python -X utf8 /tmp/pr.py
"""
import os
import sys
from datetime import datetime, timezone

APP = "/opt/hermes/app"
KEYS = (b"python", b"hermes")


def main() -> int:
    print("=== процессы с python/hermes в cmdline ===")
    try:
        pids = sorted((p for p in os.listdir("/proc") if p.isdigit()), key=int)
    except OSError as e:
        print(f"  /proc недоступен: {type(e).__name__}: {e}")
        return 1

    rows = []
    for pid in pids:
        try:
            raw = open(f"/proc/{pid}/cmdline", "rb").read()
        except OSError:
            continue
        if not raw.strip():
            continue
        if not any(k in raw.lower() for k in KEYS):
            continue
        try:
            started = datetime.fromtimestamp(os.stat(f"/proc/{pid}").st_ctime, timezone.utc)
        except OSError:
            started = None
        args = raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        rows.append((int(pid), started, args))

    if not rows:
        print("  ни одного процесса с python/hermes не найдено")
        print("  (значит /proc неполный — например, читаем не хост, а контейнер)")
        return 1

    for pid, started, args in rows:
        when = f"{started:%Y-%m-%d %H:%M:%S} UTC" if started else "?"
        print(f"\n  PID {pid} | старт {when}")
        print(f"    {args[:200]}")
        # отметки: работает ли из APP и есть ли signal в пути
        marks = []
        if APP in args:
            marks.append("из /opt/hermes/app")
        if "signal" in args.lower():
            marks.append("В ИМЕНИ ЕСТЬ signal")
        if marks:
            print(f"    -> {', '.join(marks)}")

    print(f"\nИТОГ: процессов с python/hermes: {len(rows)}")
    print("какой из них бот — видно по строке, где есть signal или scheduler")
    return 0


if __name__ == "__main__":
    sys.exit(main())
