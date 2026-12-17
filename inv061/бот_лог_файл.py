# -*- coding: utf-8 -*-
"""бот_лог_файл.py — VNC: читает /opt/hermes/logs/bot.log (настоящий лог бота).

Почему: StandardOutput=append, и /proc/<pid>/fd/1 указывает на
/opt/hermes/logs/bot.log — print() бота уходит в файл, а не в journald.
Поэтому journalctl был пуст.

Что ищем в файле:
  1. «бот запущен» — значит код дошёл до start_polling.
  2. «расписание» — печатается строкой ниже.
  3. Traceback / Error / 409 / 401 — если polling падал.
  4. Сколько строк всего и какого размера файл.

Запуск:
    curl -s "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/%D0%B1%D0%BE%D1%82_%D0%BB%D0%BE%D0%B3_%D1%84%D0%B0%D0%B9%D0%BB.py" -o /tmp/bl.py && python3 -X utf8 /tmp/bl.py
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


путь = "/opt/hermes/logs/bot.log"

print("=== 1) файл лога ===")
try:
    ст = os.stat(путь)
    print(f"  {путь}: {ст.st_size} б")
    print("  изменён:", звать(["stat", "-c", "%y", путь]).strip()[:60])
except OSError as е:
    print("  НЕТ ФАЙЛА:", е)

строки: list[str] = []
try:
    with open(путь, encoding="utf-8", errors="replace") as ф:
        строки = ф.read().splitlines()
except OSError as е:
    print("  не прочитан:", е)

print(f"  строк: {len(строки)}")

print("\n=== 2) есть ли «бот запущен» ===")
найдено = [с for с in строки if "бот запущен" in с]
print(f"  найдено: {len(найдено)}")
for с in найдено[-5:]:
    print("   ", с.strip()[:200])

print("\n=== 3) есть ли «расписание» ===")
расп = [с for с in строки if "расписание" in с]
print(f"  найдено: {len(расп)}")
for с in расп[-3:]:
    print("   ", с.strip()[:200])

print("\n=== 4) ошибки / Traceback / 409 / 401 ===")
плохо = [с for с in строки
         if any(к in с for к in ("Traceback", "Error", "error", "Exception",
                                 "Conflict", "409", "401", "Unauthorized",
                                 "Failed", "failed", "Terminated", "aiogram"))]
print(f"  найдено: {len(плохо)}")
for с in плохо[-40:]:
    print("   ", с.strip()[:220])

print("\n=== 5) последние 40 строк лога ===")
for с in [с for с in строки if с.strip()][-40:]:
    print("   ", с.strip()[:220])

print("\n=== 6) первые 15 строк лога ===")
for с in [с for с in строки if с.strip()][:15]:
    print("   ", с.strip()[:220])

print("\nГОТОВО")
