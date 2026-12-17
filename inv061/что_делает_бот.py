# -*- coding: utf-8 -*-
"""что_делает_бот.py — VNC: проверить, дошёл ли бот до start_polling.

Главный вопрос: в журнале НЕТ строки «бот запущен» (печатается прямо перед
start_polling), но wchan=ep_poll (event loop работает).

Проверяем:
  1. Полный журнал службы за сегодня, без фильтров (есть ли хоть какие-то
     строки от Python).
  2. Обычные print-строки на небуферизованном stdout: смотрим, не перехвачен
     ли stdout (StandardOutput=null в юните — тогда print уходит в /dev/null).
  3. /proc/<pid>/fd/1 — куда реально смотрит stdout процесса.
  4. Юнит: StandardOutput / Environment.
  5. Есть ли «GET https://api.telegram.org» в любом виде (вообще любые
     строки, кроме systemd-сообщений).

Запуск:
    curl -s "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/%D1%87%D1%82%D0%BE_%D0%B4%D0%B5%D0%BB%D0%B0%D0%B5%D1%82_%D0%B1%D0%BE%D1%82.py" -o /tmp/ch.py && python3 -X utf8 /tmp/ch.py
"""
from __future__ import annotations

import os
import subprocess


def звать(арг: list[str]) -> str:
    try:
        р = subprocess.run(арг, capture_output=True, text=True, timeout=30)
        return (р.stdout or "") + (р.stderr or "")
    except Exception as е:  # noqa: BLE001
        return f"ошибка: {type(е).__name__}: {е}"


print("=== 1) журнал hermes-bot, строки НЕ от systemd ===")
лог = звать(["journalctl", "-u", "hermes-bot", "--no-pager", "-n", "2000"])
строки = [с for с in лог.splitlines()
          if с.strip() and "systemd[1]" not in с]
print(f"  всего строк: {len(лог.splitlines())}, не-systemd: {len(строки)}")
for с in строки[-25:]:
    print("   ", с.strip()[:200])

print("\n=== 2) настройки юнита: куда идёт stdout/stderr ===")
print(звать(["systemctl", "show", "hermes-bot",
             "-p", "StandardOutput", "-p", "StandardError",
             "-p", "SyslogIdentifier", "-p", "Environment"]).strip()[:800])

print("\n=== 3) куда реально смотрит stdout процесса ===")
pid = звать(["pgrep", "-f", "bot_signals.py"]).strip().splitlines()
if pid:
    п = pid[0].strip()
    print(f"  PID {п}:")
    print("   ", звать(["ls", "-l", f"/proc/{п}/fd/1"]).strip()[:200])
    print("   ", звать(["ls", "-l", f"/proc/{п}/fd/2"]).strip()[:200])
else:
    print("  PID не найден")

print("\n=== 4) есть ли строки от python вообще в journalctl (любой юнит) ===")
все = звать(["journalctl", "--no-pager", "-n", "500", "--since", "today"])
п = [с for с in все.splitlines()
     if "бот запущен" in с or "расписание" in с or "меню WebApp" in с]
print(f"  найдено: {len(п)}")
for с in п[-10:]:
    print("   ", с.strip()[:200])

print("\n=== 5) установлен ли aiogram и какая версия ===")
print(звать(["/opt/hermes/venv/bin/python", "-c",
             "import aiogram; print('aiogram', aiogram.__version__)"]).strip()[:200])

print("\n=== 6) пробный запуск main() с таймаутом 15 с — что скажет бот ===")
# безопасно: poller не подключим — вызываем только старт и печать
код = (
    "import sys, asyncio, atexit;"
    "sys.path.insert(0, '/opt/hermes/app');"
    "print('importing bot_signals...', flush=True);"
    "import bot_signals;"
    "print('imported ok', flush=True);"
    "print('has main:', hasattr(bot_signals, 'main'), flush=True);"
    "from aiogram import Bot;"
    "b = Bot(token=bot_signals.токен());"
    "print('Bot ок', flush=True)"
)
print(звать(["/opt/hermes/venv/bin/python", "-X", "utf8", "-c", код])[:800])

print("\nГОТОВО")
