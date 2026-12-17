# -*- coding: utf-8 -*-
"""диагностика_бота.py — VNC: почему hermes-bot active, но getUpdates пуст.

Запуск (одной строкой):
    curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/diagnostika_bota.py -o /tmp/dg.py && python3 -X utf8 /tmp/dg.py

Что смотрим:
  1. systemctl status hermes-bot — с последними строками лога (свои print
     идут в journald, там видно «бот запущен: ...» или traceback).
  2. Возраст процесса (при пустом логе процесс мог зависнуть ДО polling).
  3. Есть ли НОВЕЕ «старт» в логе чем 15 дек.
  4. Кто держит токен: запускает ли бота ещё один процесс (двойной polling
     даёт 409, но и он бы показал updates != 0).
  5. getUpdates — ещё раз, для контроля.
"""
from __future__ import annotations

import json
import re
import subprocess
import urllib.request


def звать(арг: list[str]) -> tuple[int, str]:
    try:
        р = subprocess.run(арг, capture_output=True, text=True, timeout=40)
        return р.returncode, (р.stdout or "") + (р.stderr or "")
    except Exception as е:  # noqa: BLE001
        return -1, f"{type(е).__name__}: {е}"


print("=== 1) systemctl status hermes-bot ===")
код, в = звать(["systemctl", "status", "hermes-bot", "--no-pager", "-n", "40"])
print(в.strip()[:3000])

print("\n=== 2) журнал за сегодня (journalctl) ===")
_, ж = звать(["journalctl", "-u", "hermes-bot", "--no-pager", "-n", "60",
              "--since", "today"])
print(ж.strip()[:3000])

print("\n=== 3) процесс и его возраст ===")
_, пс = звать(["ps", "-eo", "pid,ppid,etimes,stat,cmd", "--sort=-etimes"])
for с in пс.splitlines():
    if "bot_signals" in с or "PID" in с.split():
        print(" ", с.strip()[:220])

print("\n=== 4) все python с bot_signals ===")
_, п2 = звать(["pgrep", "-af", "bot_signals"])
print(п2.strip() or "  (нет)")

print("\n=== 5) getUpdates (контроль) ===")
ток = ""
try:
    with open("/opt/hermes/.env", encoding="utf-8") as ф:
        for с in ф:
            if с.startswith("INVEST_SIGNALS_BOT_TOKEN="):
                ток = с.split("=", 1)[1].strip()
except OSError as е:
    print("  .env не прочитан:", е)

if not ток:
    print("  токен не найден в /opt/hermes/.env")
else:
    try:
        д = json.loads(urllib.request.urlopen(
            f"https://api.telegram.org/bot{ток}/getUpdates?timeout=0",
            timeout=30).read().decode())
        print(f"  ok={д.get('ok')} updates={len(д.get('result', []))} "
              f"desc={д.get('description', '')}")
    except Exception as е:  # noqa: BLE001
        print("  ошибка getUpdates:", type(е).__name__, str(е)[:120])

print("\n=== 6) что говорит systemd об автоперезапуске ===")
_, ст = звать(["systemctl", "show", "hermes-bot", "--property=ActiveState,SubState,"
               "NRestarts,ExecMainStatus,ExecMainStartTimestamp,MainPID"])
print(ст.strip()[:600])

print("\n=== 7) ошибки в журнале (последние 200 строк) ===")
_, ош = звать(["journalctl", "-u", "hermes-bot", "--no-pager", "-n", "200"])
строки = [с for с in ош.splitlines()
          if re.search(r"Traceback|Error|error|Exception|Failed|failed|409|Terminated",
                       с)]
print("\n".join(строки[-25:]) if строки else "  (строк с ошибками нет)")

print("\nГОТОВО — пришли весь вывод")
