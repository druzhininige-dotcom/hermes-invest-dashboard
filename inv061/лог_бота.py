# -*- coding: utf-8 -*-
"""лог_бота.py — VNC: что бот написал в журнал за всё время.

Зачем: процесс в epoll (event loop живой), но getUpdates пуст.
Значит polling либо упал (aiogram 3 при сбое не роняет процесс —
планировщик работает дальше), либо не дошёл до цикла.
Строка «бот запущен» печатается ПЕРЕД start_polling — её наличие
в журнале сразу скажет, дошёл ли код до polling.

Запуск:
    curl -s "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/%D0%BB%D0%BE%D0%B3_%D0%B1%D0%BE%D1%82%D0%B0.py" -o /tmp/lg.py && python3 -X utf8 /tmp/lg.py
"""
from __future__ import annotations

import subprocess


def звать(арг: list[str]) -> str:
    try:
        р = subprocess.run(арг, capture_output=True, text=True, timeout=30)
        return (р.stdout or "") + (р.stderr or "")
    except Exception as е:  # noqa: BLE001
        return f"ошибка: {type(е).__name__}: {е}"


лог = звать(["journalctl", "-u", "hermes-bot", "--no-pager", "-n", "300"])

print("=== 1) есть ли «бот запущен» (печатается перед start_polling) ===")
строки = [с for с in лог.splitlines() if "бот запущен" in с]
print(f"  найдено: {len(строки)}")
for с in строки[-5:]:
    print("   ", с.strip()[:200])

print("\n=== 2) есть ли «расписание» (строка сразу после «бот запущен») ===")
расп = [с for с in лог.splitlines() if "расписание" in с]
print(f"  найдено: {len(расп)}")
for с in расп[-3:]:
    print("   ", с.strip()[:200])

print("\n=== 3) ошибки и предупреждения за всё время ===")
плохо = [с for с in лог.splitlines()
         if any(к in с for к in ("Traceback", "Error", "error", "Exception",
                                 "Conflict", "409", "401", "Unauthorized",
                                 "Failed", "failed", "Terminated", "Coroutine"))]
print(f"  найдено: {len(плохо)}")
for с in плохо[-40:]:
    print("   ", с.strip()[:220])

print("\n=== 4) последние 30 строк журнала (хвост) ===")
хвост = [с for с in лог.splitlines() if с.strip()][-30:]
for с in хвост:
    print("   ", с.strip()[:220])

print("\n=== 5) что ещё есть в journald от процесса (stdout python) ===")
вывод = [с for с in лог.splitlines()
         if "python" in с.lower() and "systemd" not in с.lower()]
print(f"  строк с python: {len(вывод)}")
for с in вывод[-15:]:
    print("   ", с.strip()[:220])

print("\n=== 6) systemd: последние 3 записи о запусках ===")
print(звать(["journalctl", "-u", "hermes-bot", "--no-pager",
             "-n", "20", "-o", "short-precise"]).strip()[-1200:])

print("\n=== 7) если журнал пуст — за какой период он вообще ===")
print(звать(["journalctl", "-u", "hermes-bot", "--no-pager", "-n", "1",
             "--reverse", "--output=short-iso"]).strip()[:400])

print("\nГОТОВО")
