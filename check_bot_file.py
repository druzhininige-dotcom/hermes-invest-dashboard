"""Бот: какой файл запущен, что в нём зарегистрировано, доходит ли /stats до dispatcher.

Имя файла бота на сервере — /opt/hermes/app/bot/bot_signals_cmd.py (кириллица в
имени, подпапка bot/). Угадывать его нельзя: правильный путь берём из
/proc/<pid>/cmdline, если процесс найден, иначе печатаем кандидатов из bot/.

Что делает (только чтение, в Telegram не ходит):
  0. находит процесс бота по признаку «бот» латиницей и кириллицей в cmdline;
  1. печатает полную команду и время старта;
  2. читает файл бота с диска и ищет сборка_диспетчера / регистрацию команд;
  3. импортирует signal_bot_cmds и вызывает функцию статистики напрямую;
  4. печатает вердикт: код актуален / нужен рестарт / что не так.

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_bot_file.py -o /tmp/bf.py && /opt/hermes/venv/bin/python -X utf8 /tmp/bf.py
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

APP = Path("/opt/hermes/app")
BOT_DIR = APP / "bot"


def utc(stamp: float) -> datetime:
    return datetime.fromtimestamp(stamp, timezone.utc)


def find_bot():
    """PID и cmdline процесса бота. Ищем по /opt/hermes/app и подстроке bot."""
    try:
        pids = sorted((p for p in os.listdir("/proc") if p.isdigit()), key=int)
    except OSError:
        return 0, None, None
    for pid in pids:
        try:
            raw = open(f"/proc/{pid}/cmdline", "rb").read()
        except OSError:
            continue
        text = raw.replace(b"\x00", b" ").decode("utf-8", "replace")
        if "/opt/hermes/app" not in text:
            continue
        if "api_" in text or "/tmp/" in text:
            continue
        if "bot" in text:
            try:
                started = utc(os.stat(f"/proc/{pid}").st_ctime)
            except OSError:
                started = None
            return int(pid), started, text.strip()
    return 0, None, None


def main() -> int:
    bad = 0

    print("=== 0. процесс бота ===")
    pid, started, cmd = find_bot()
    bot_file = None
    if pid:
        print(f"  PID {pid}, старт {started:%Y-%m-%d %H:%M:%S} UTC" if started else f"  PID {pid}")
        print(f"  {cmd[:180]}")
        # путь к файлу — последний аргумент, оканчивающийся на .py
        parts = [p for p in cmd.split() if p.endswith(".py")]
        if parts:
            bot_file = Path(parts[-1])
    else:
        print("  процесс не найден")
        bad += 1

    print("\n=== 1. файлы бота ===")
    for folder in (APP, BOT_DIR):
        if not folder.exists():
            continue
        for p in sorted(folder.glob("*.py")):
            print(f"  {p}: {utc(p.stat().st_mtime):%Y-%m-%d %H:%M:%S} UTC")
    if bot_file is None:
        print("\n=== 1b. кандидаты в bot/ ===")
        cands = sorted(BOT_DIR.glob("*.py")) if BOT_DIR.exists() else []
        print(f"  файлов в bot/: {len(cands)}")
        for c in cands:
            print(f"    {c.name}: {c.stat().st_size} байт")
        bad += 0 if cands else 1

    print("\n=== 2. что зарегистрировано в файле бота ===")
    target = bot_file if bot_file and bot_file.exists() else None
    if target is None:
        cands = sorted(BOT_DIR.glob("*.py")) if BOT_DIR.exists() else []
        target = next((c for c in cands if "bot" in c.name), None)
    if target is None:
        print("  файл бота не найден на диске")
        bad += 1
    else:
        try:
            src = target.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            print(f"  не прочитал: {type(e).__name__}: {e}")
            bad += 1
            src = ""
        if src:
            print(f"  файл: {target} ({len(src)} символов)")
            for probe in ("сборка_диспетчера", "зарегистрировать", 'Command("stats")',
                          "Command('stats')", "включить"):
                print(f"    {probe!r:<26} -> {'ЕСТЬ' if probe in src else 'НЕТ'}")

    print("\n=== 3. вызов функции статистики ===")
    sys.path.insert(0, str(APP))
    try:
        import signal_bot_cmds as m
        print(f"  модуль: {m.__file__}")
        names = [n for n in dir(m) if "\u0441\u0442\u0430\u0442\u0438\u0441\u0442\u0438\u043a" in n]
        if not names:
            print("  функция статистики не найдена")
            bad += 1
        else:
            fn = getattr(m, names[0])
            answer = fn(522298953)
            print(f"  функция {names[0].encode('unicode_escape').decode()}")
            print(f"  ответ ({len(answer)} симв.): {answer[:160].replace(chr(10), ' | ')}")
    except Exception as e:
        print(f"  упало: {type(e).__name__}: {e}")
        bad += 1

    print("\n=== 4. вердикт ===")
    if pid and started and target and target.stat().st_mtime <= started.timestamp():
        print("  файлы старше процесса -> в памяти актуальный код")
        print("  значит дело не в устаревших модулях")
    elif pid:
        print("  часть файлов новее процесса -> нужен рестарт")
        bad += 1
    print(f"\nИТОГ: проблем: {bad}")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
