"""diag_bot.py — почему бот молчит на /stats. Запуск из VNC.

    curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/diag_bot.py -o /tmp/d.py && python3 -X utf8 /tmp/d.py

Ничего не меняет — только читает и печатает. Проверяет:
  1. найден ли модуль команд и грузится ли без ошибок;
  2. какие хэндлеры реально зарегистрированы у диспетчера;
  3. видно ли /stats среди них;
  4. что bot_signals.py импортирует модуль команд;
  5. последние ошибки в журнале бота.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

АПП = Path("/opt/hermes/app")
ВЕНВ = Path("/opt/hermes/venv/bin/python")
ПРОВЕРКИ: list[tuple[str, bool]] = []


def ок(метка: str, значение: bool, деталь: str = "") -> None:
    ПРОВЕРКИ.append((метка, значение))
    print(f"  {'ОК ' if значение else 'НЕТ'} {метка}{(' — ' + деталь) if деталь else ''}")


print("=== 1. файлы на месте ===")
for имя in ("signal_bot_cmds.py", "bot_signals.py", "follow_up.py"):
    п = АПП / имя
    ок(f"{имя} есть", п.exists(), f"{п.stat().st_size if п.exists() else 0} байт")

т = (АПП / "bot_signals.py").read_text(encoding="utf-8") if (АПП / "bot_signals.py").exists() else ""
ок("bot_signals импортирует signal_bot_cmds", "signal_bot_cmds" in т)

# что именно вызывается из модуля
импорты = re.findall(r"^(?:from signal_bot_cmds import .*|import signal_bot_cmds.*)$", т, re.M)
for с in импорты:
    print(f"     {с.strip()[:100]}")

print("\n=== 2. модуль грузится? ===")
код = (
    "import sys; sys.path.insert(0,'/opt/hermes/app')\n"
    "try:\n"
    "    import signal_bot_cmds as m\n"
    "    print('ИМПОРТ ОК')\n"
    "    print('ФУНКЦИИ:', [ф for ф in dir(m) if not ф.startswith('_') and callable(getattr(m,ф))])\n"
    "except Exception as е:\n"
    "    print('ИМПОРТ УПАЛ:', type(е).__name__, str(е)[:200])\n"
)
р = subprocess.run([str(ВЕНВ), "-X", "utf8", "-c", код], capture_output=True, text=True, timeout=120)
print(р.stdout.strip() or р.stderr.strip()[:400])
ок("импорт signal_bot_cmds без ошибок", "ИМПОРТ ОК" in р.stdout)

print("\n=== 3. что видит диспетчер ===")
код2 = r"""
import sys, os
sys.path.insert(0, '/opt/hermes/app')
os.chdir('/opt/hermes/app')
import bot_signals

dp = bot_signals.сборка_диспетчера()
print('диспетчер собран:', type(dp).__name__)

команды = []
for н in dp.message.handlers:
    for ф in getattr(н, 'filters', []) or []:
        к = getattr(ф, 'commands', None)
        if к is None:  # Command оборачивает set в .commands
            к = getattr(getattr(ф, '__dict__', {}).get('command', None), 'commands', None)
        if к:
            команды.extend(sorted(str(x) for x in к))
print('ОБРАБОТЧИКОВ message:', len(dp.message.handlers))
print('КОМАНД:', sorted(set(команды)))
for нужное in ('stats','risk_test','history','signal'):
    print(f'ЕСТЬ /{нужное}:', нужное in команды)
"""
р2 = subprocess.run([str(ВЕНВ), "-X", "utf8", "-c", код2], capture_output=True, text=True, timeout=180)
print(р2.stdout.strip()[-2000:] or р2.stderr.strip()[-1000:])
ок("диспетчер знает /stats", "ЕСТЬ /stats: True" in р2.stdout)
ок("диспетчер знает /risk_test", "ЕСТЬ /risk_test: True" in р2.stdout)

print("\n=== 4. журнал бота ===")
ж = subprocess.run(["journalctl", "-u", "hermes-bot", "-n", "40", "--no-pager"],
                   capture_output=True, text=True, timeout=60)
хвост = ж.stdout.strip().splitlines()[-25:]
print("\n".join("  " + с for с in хвост))
ошибок = [с for с in хвост if "Traceback" in с or "Error" in с or "error" in с]
ок("в журнале нет свежих ошибок", not ошибок, f"{len(ошибок)} строк с ошибкой")

итог = sum(1 for _, з in ПРОВЕРКИ if з)
print(f"\nИТОГ: {итог}/{len(ПРОВЕРКИ)}")
sys.exit(0 if итог == len(ПРОВЕРКИ) else 1)
