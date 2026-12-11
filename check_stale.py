"""Чем живой процесс 6626 отличается от файлов на диске: старые ли модули в памяти.

Гипотеза: /stats молчит, потому что процесс 6626 запущен раньше, чем на диск легли
signal_bot_cmds.py / bot_signals.py. Тогда обработчика в памяти нет, и aiogram
молча выбрасывает команду — ровно то, что видно в чате.

Что делает (только чтение):
  1. время старта процесса 6626 и mtime файлов бота;
  2. реально загруженный файл модуля signal_bot_cmds (__file__) и его mtime;
  3. есть ли в загруженном модуле функция статистики;
  4. вердикт: нужен рестарт или нет.

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_stale.py -o /tmp/st.py && /opt/hermes/venv/bin/python -X utf8 /tmp/st.py
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

КАКАТОГ = Path("/opt/hermes/app")
ФАЙЛЫ = ("bot_signals.py", "signal_bot_cmds.py", "follow_up.py")


def процесс() -> tuple[int, datetime | None]:
    """PID живого бота и время его старта — по cmdline, без угадывания имён."""
    try:
        for пид in os.listdir("/proc"):
            if not пид.isdigit():
                continue
            try:
                cmd = open(f"/proc/{пид}/cmdline", "rb").read()
            except OSError:
                continue
            if b"bot_signals" not in cmd:
                continue
            stat = os.stat(f"/proc/{пид}")
            return int(пид), datetime.fromtimestamp(stat.st_ctime, timezone.utc)
    except FileNotFoundError:
        pass
    return 0, None


def мт(путь: Path) -> datetime | None:
    try:
        return datetime.fromtimestamp(путь.stat().st_mtime, timezone.utc)
    except OSError:
        return None


def main() -> int:
    проблем = 0
    print("=== 1. процесс бота ===")
    пид, старт = процесс()
    if not пид:
        print("процесс не найден (не Linux? или бот не запущен)")
    else:
        print(f"PID {пид}, запущен: {старт:%Y-%m-%d %H:%M:%S} UTC")

    print("\n=== 2. файлы на диске ===")
    позже = []
    for имя in ФАЙЛЫ:
        в = мт(КАТАЛОГ / имя)
        if в is None:
            print(f"  {имя}: НЕТ ФАЙЛА")
            проблем += 1
            continue
        метка = ""
        if старт and в > старт:
            метка = "  ← НОВЕЕ ПРОЦЕССА: в памяти старая версия"
            позже.append(имя)
        print(f"  {имя}: {в:%Y-%m-%d %H:%M:%S} UTC{метка}")

    print("\n=== 3. что реально загружено ===")
    sys.path.insert(0, str(КАТАЛОГ))
    try:
        import signal_bot_cmds  # noqa: PLC0415
        файл = Path(getattr(signal_bot_cmds, "__file__", "?"))
        print(f"  модуль: {файл}")
        print(f"  mtime: {мт(файл)}")
        имена = [и for и in dir(signal_bot_cmds) if и.startswith("т") or и.startswith("с")]
        print(f"  функции: {[и.encode('unicode_escape').decode() for и in имена][:8]}")
        есть = any("статистик" in и for и in dir(signal_bot_cmds))
        print(f"  функция статистики: {'ЕСТЬ' if есть else 'НЕТ'}")
        if not есть:
            проблем += 1
    except Exception as е:  # noqa: BLE001
        print(f"  модуль не загрузился: {type(е).__name__}: {е}")
        проблем += 1

    print("\n=== 4. вердикт ===")
    if позже:
        print("НУЖЕН РЕСТАРТ: файлы новее процесса →", ", ".join(позже))
        проблем += 1
    elif старт:
        print("все файлы старше процесса — в памяти актуальный код")
    print(f"\nИТОГ: проблем: {проблем}")
    return 0 if проблем == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
