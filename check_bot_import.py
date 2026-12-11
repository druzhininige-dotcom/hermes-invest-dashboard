"""Есть ли в запущенном файле бота подключение signal_bot_cmds.

Проверяет bot/бот_сигналов.py (PID 9705): импорт модуля, вызов зарегистрировать,
а также какие ещё команды зарегистрированы. Только чтение.

Запуск на сервере:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_bot_import.py -o /tmp/bi.py && /opt/hermes/venv/bin/python -X utf8 /tmp/bi.py
"""
import os
import re
import sys
from pathlib import Path

BOT = Path("/opt/hermes/app/bot/\u0431\u043e\u0442_\u0441\u0438\u0433\u043d\u0430\u043b\u043e\u0432.py")
ALT = Path("/opt/hermes/app/bot_signals.py")


def show(path, title):
    print(f"\n=== {title} ===")
    print(f"  {path}")
    if not path.exists():
        print("  файла нет")
        return False
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    print(f"  строк: {len(lines)}, байт: {path.stat().st_size}")
    marks = {
        "импорт signal_bot_cmds": "signal_bot_cmds",
        "вызов зарегистрировать": "\u0437\u0430\u0440\u0435\u0433\u0438\u0441\u0442\u0440\u0438\u0440\u043e\u0432\u0430\u0442\u044c",
        "вызов сборка": "\u0441\u0431\u043e\u0440\u043a\u0430",
    }
    for name, needle in marks.items():
        hits = [(i, ln.strip()[:120]) for i, ln in enumerate(lines, 1) if needle in ln]
        print(f"\n  -- {name}: {len(hits)} --")
        for i, ln in hits[:6]:
            print(f"     :{i}  {ln}")
    cmds = sorted(set(re.findall(r'Command\("([a-z_]+)"\)', text)))
    print(f"\n  команды в файле ({len(cmds)}): {', '.join(cmds) if cmds else 'нет'}")
    return True


def main():
    ok_bot = show(BOT, "0. запущенный файл бота (PID 9705)")
    show(ALT, "1. незапущенный двойник")

    print("\n=== 2. вердикт ===")
    if not ok_bot:
        print("  файл бота не прочитан — проверку не сделал")
        print("\nИТОГ: проверка не выполнена")
        return 1
    text = BOT.read_text(encoding="utf-8", errors="replace")
    has_import = "signal_bot_cmds" in text
    has_call = "\u0437\u0430\u0440\u0435\u0433\u0438\u0441\u0442\u0440\u0438\u0440\u043e\u0432\u0430\u0442\u044c" in text
    print(f"  импорт signal_bot_cmds: {'ЕСТЬ' if has_import else 'НЕТ'}")
    print(f"  вызов зарегистрировать(): {'ЕСТЬ' if has_call else 'НЕТ'}")
    if not has_import and not has_call:
        print("  -> ПРИЧИНА: бот вообще не подключает модуль команд")
        print("  -> ЛЕЧЕНИЕ: добавить импорт и вызов зарегистрировать() перед polling")
    elif has_import and not has_call:
        print("  -> импорт есть, вызова нет: модуль загружен, но команды не навешены")
    elif has_call:
        print("  -> подключение есть: причина глубже, смотреть фильтры и порядок хендлеров")
    print(f"\nИТОГ: подключение {'ОТСУТСТВУЕТ' if not has_call else 'ЕСТЬ'}")
    return 0 if has_call else 1


if __name__ == "__main__":
    sys.exit(main())
