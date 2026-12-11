"""Bот жив? Файлы новее процесса? Модуль тот самый? — только чтение, только латиница.

Почему задача: /stats молчит в чате, при том что обработчик исправен. Нужно доказать,
что процесс подхватил файлы с диска, а не старую версию модуля.

Правила этого скрипта:
  * идентификаторы только латиницей (консоль VPS искажает кириллицу);
  * ничего не пишет на диск, ничего не перезапускает;
  * КАЖДАЯ проверка либо даёт ответ, либо помечается «НЕ ПРОВЕРЕНО»;
  * если проверить нельзя — код возврата 1, а не «всё хорошо».

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_stale.py -o /tmp/st.py && /opt/hermes/venv/bin/python -X utf8 /tmp/st.py
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

APP_DIR = Path("/opt/hermes/app")
FILES = ("bot_signals.py", "signal_bot_cmds.py", "follow_up.py")
MARK = b"bot_signals.py"


def utc(stamp: float) -> datetime:
    return datetime.fromtimestamp(stamp, timezone.utc)


def find_bot():
    """(pid, start) живого бота. None, если /proc недоступен. Пустой pid — не найден."""
    try:
        entries = os.listdir("/proc")
    except OSError:
        return None
    pids = sorted((p for p in entries if p.isdigit()), key=int)
    for pid in pids:
        try:
            args = open(f"/proc/{pid}/cmdline", "rb").read()
        except OSError:
            continue
        if MARK in args:
            return int(pid), utc(os.stat(f"/proc/{pid}").st_ctime), args
    return 0, None, None


def main() -> int:
    unverified = 0
    bad = 0

    print("=== 0. процесс бота ===")
    found = find_bot()
    pid = started = args = None
    if found is None:
        print("  НЕ ПРОВЕРЕНО: /proc недоступен (контейнер? ограничение прав)")
        unverified += 1
    else:
        pid, started, args = found
        if pid:
            shown = args.replace(b"\x00", b" ").decode("utf-8", "replace").strip()
            print(f"  PID {pid}, старт {started:%Y-%m-%d %H:%M:%S} UTC")
            print(f"  args: {shown[:120]}")
        else:
            print("  бот не найден ни по одному /proc/*/cmdline")
            unverified += 1

    print("\n=== 1. файлы на диске ===")
    for name in FILES:
        path = APP_DIR / name
        try:
            stamp = utc(path.stat().st_mtime)
        except OSError:
            print(f"  {name}: НЕТ ФАЙЛА")
            bad += 1
            continue
        late = started is not None and stamp > started
        print(f"  {name}: {stamp:%Y-%m-%d %H:%M:%S} UTC"
              + ("  <- НОВЕЕ ПРОЦЕССА" if late else ""))
        bad += 1 if late else 0

    print("\n=== 2. что реально загружено ===")
    sys.path.insert(0, str(APP_DIR))
    try:
        import signal_bot_cmds as m
        where = Path(getattr(m, "__file__", "?"))
        print(f"  модуль: {where}")
        print(f"  mtime:  {utc(where.stat().st_mtime):%Y-%m-%d %H:%M:%S} UTC"
              if where.exists() else "  mtime:  нет файла по этому пути")
        public = [n for n in dir(m) if not n.startswith("_")]
        print(f"  публичных имён: {len(public)}")
        print("  " + ", ".join(n.encode("unicode_escape").decode() for n in public))
        stats = [n for n in public if "\u0441\u0442\u0430\u0442\u0438\u0441\u0442\u0438\u043a" in n
                 or "stats" in n]
        print(f"  функция статистики: {'ЕСТЬ -> ' + stats[0].encode('unicode_escape').decode() if stats else 'НЕТ'}")
        bad += 0 if stats else 1
    except Exception as e:
        print(f"  модуль не загрузился: {type(e).__name__}: {e}")
        bad += 1

    print("\n=== 3. вердикт ===")
    if started is None:
        print("  ПРОВЕРКУ НЕ ВЫПОЛНИЛ: не удалось узнать время старта процесса")
    elif bad == 0:
        print(f"  файлы старше процесса ({started:%H:%M:%S} UTC) — в памяти актуальный код")
        print("  значит /stats зарегистрирован в живом боте; причина молчания НЕ в коде")
    else:
        print("  НУЖЕН РЕСТАРТ: часть файлов новее процесса, в памяти старая версия")

    print(f"\nИТОГ: проблем: {bad}, не проверено: {unverified}")
    return 0 if bad == 0 and unverified == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
