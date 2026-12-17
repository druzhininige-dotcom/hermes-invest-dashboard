# -*- coding: utf-8 -*-
"""где_висит_бот.py — VNC: точно показать, на какой строке стоит процесс бота.

Почему нужно: journald пуст, строки «бот запущен» нет, при этом
getMe/setMyCommands отвечают за 0.1 с. Значит процесс стоит до
start_polling, но на ЧЁМ — видно только по стеку.

Что делает (только чтение, ничего не запускает):
  1. Находит PID бота.
  2. Читает /proc/<pid>/wchan — символ ядра, на котором процесс спит
     (обычно futex/futex_wait — значит ждёт поток).
  3. Читает /proc/<pid>/stack (нужен root) — стек вызовов.
  4. Читает /proc/<pid>/syscall — текущий системный вызов с номером.
  5. Считает потоки и их состояния (/proc/<pid>/task/*/stat).
  6. Читает лог службы за ВСЁ время (не только сегодня) — ищет
     «бот запущен» и любые сообщения.
  7. Проверяет, не пуст ли stdout: ls -l /proc/<pid>/fd/1.

Запуск:
    curl -s "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/%D0%B3%D0%B4%D0%B5_%D0%B2%D0%B8%D1%81%D0%B8%D1%82_%D0%B1%D0%BE%D1%82.py" -o /tmp/gv.py && python3 -X utf8 /tmp/gv.py
"""
from __future__ import annotations

import glob
import os
import subprocess


def звать(арг: list[str]) -> str:
    try:
        р = subprocess.run(арг, capture_output=True, text=True, timeout=30)
        return (р.stdout or "") + (р.stderr or "")
    except Exception as е:  # noqa: BLE001
        return f"ошибка: {type(е).__name__}: {е}"


# 1) PID бота
pid = ""
р = subprocess.run(["pgrep", "-f", "bot_signals.py"], capture_output=True, text=True)
п = (р.stdout or "").strip().splitlines()
if п:
    pid = п[0].strip()
print(f"=== 1) PID бота: {pid or 'НЕ НАЙДЕН'} ===")

if not pid:
    print("бот не запущен — больше нечего смотреть")
    raise SystemExit

# 2) на чём спит
print("\n=== 2) /proc/<pid>/wchan (на чём спит) ===")
try:
    print(" ", open(f"/proc/{pid}/wchan", encoding="utf-8").read().strip())
except OSError as е:
    print("  не прочитано:", е)

print("\n=== 3) /proc/<pid>/syscall (текущий системный вызов) ===")
try:
    print(" ", open(f"/proc/{pid}/syscall", encoding="utf-8").read().strip()[:200])
except OSError as е:
    print("  не прочитано:", е)

print("\n=== 4) /proc/<pid>/stack (стек ядра, нужен root) ===")
try:
    print(open(f"/proc/{pid}/stack", encoding="utf-8").read().strip()[:1500])
except OSError as е:
    print("  не прочитано:", е)

print("\n=== 5) потоки ===")
потоки = sorted(glob.glob(f"/proc/{pid}/task/*/stat"))
print(f"  всего потоков: {len(потоки)}")
for т in потоки[:12]:
    try:
        с = open(т, encoding="utf-8").read()
        # поле 2 — имя в скобках, поле 3 — состояние
        имя = с[s.index("(") + 1:с.rindex(")")]
        после = с[s.rindex(")") + 2:].split()
        print(f"    {т.split('/')[-2]:>6} {имя[:20]:20} состояние={после[0]} "
              f"utime={после[12] if len(после) > 12 else '?'}")
    except OSError:
        pass

print("\n=== 6) journald за ВСЁ время (последние 50 строк) ===")
print(звать(["journalctl", "-u", "hermes-bot", "--no-pager", "-n", "50"])[:3000])

print("\n=== 7) есть ли вообще «бот запущен» в логе за всё время ===")
в = звать(["journalctl", "-u", "hermes-bot", "--no-pager", "--since", "2026-12-14"])
есть = [с for с in в.splitlines() if "бот запущен" in с]
print("  найдено:", len(есть))
for с in есть[-5:]:
    print("   ", с.strip()[:160])

print("\n=== 8) куда смотрит stdout процесса ===")
print(звать(["ls", "-l", f"/proc/{pid}/fd/1"]).strip()[:300])

print("\n=== 9) сколько раз перезапускался (последние 3 запуска) ===")
print(звать(["journalctl", "-u", "hermes-bot", "--no-pager",
             "-t", "systemd"]).strip()[-800:])

print("\nГОТОВО")
