"""diag_bot2.py — почему бот не отвечает на /stats. Запуск из VNC, только чтение.

    curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/diag_bot2.py -o /tmp/d2.py && python3 -X utf8 /tmp/d2.py

Прошлый диагностик ошибался в разборе фильтров. Здесь вместо угадывания
вызываются НАСТОЯЩИЕ обработчики с поддельным сообщением: если функция
не падает — команда работает; если падает — печатается traceback.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

АПП = Path("/opt/hermes/app")
ВЕНВ = "/opt/hermes/venv/bin/python"
ПРОБЫ = ("stats", "risk_test", "history", "signal")
ПРОВЕРКИ: list[tuple[str, bool]] = []


def ок(метка: str, значение: bool, деталь: str = "") -> None:
    ПРОВЕРКИ.append((метка, значение))
    print(f"  {'ОК ' if значение else 'НЕТ'} {метка}{(' — ' + деталь) if деталь else ''}")


print("=== 0. окружение ===")
print("  cwd:", os.getcwd(), "| python:", sys.executable)
if not АПП.is_dir():
    print(f"  КАТАЛОГА НЕТ: {АПП} — раздел 2 не сможет работать")
    sys.exit(2)
sys.path.insert(0, str(АПП))
os.chdir(АПП)
print("  файлов .py в каталоге:", len(list(АПП.glob("*.py"))))
for имя in ("bot_signals.py", "signal_bot_cmds.py", "follow_up.py"):
    файл = АПП / имя
    print(f"  {имя}: {'есть' if файл.exists() else 'НЕТ'}"
          + (f", {файл.stat().st_size} байт" if файл.exists() else ""))

print("\n=== 1. кто держит long polling ===")
# VENV-питон на сервере запускает бота НЕ как "python bot_signals.py": в ps видно
# /opt/hermes/venv/bin/python -X utf8 /opt/hermes/app/bot_signals.py, а бывает и
# python -m bot_signals. Поэтому ищем процесс по любому признаку: имя файла, каталог,
# имя службы. Раньше шаблон '[b]ot_signals.py' исключал и сам grep — и находил 0.
try:
    # В ps видно только "python -X utf8 .../bot_signals.py" — там НЕТ ни «hermes-bot»,
    # ни имени службы. Шаблон 'bot_signals|hermes-bot' дал 0 при живом процессе.
    # Поэтому берём все питоновские процессы и решаем по ARGS, а не по grep.
    р = subprocess.run(["bash", "-c",
                        "ps -eo pid,ppid,rss,args --no-headers | grep -E 'python' | grep -v grep"],
                       capture_output=True, text=True, timeout=60)
except Exception as е:
    print(f"     ps недоступен ({type(е).__name__}) — раздел 1 только для Linux")
    р = subprocess.CompletedProcess([], 1, "", "")
все = [л for л in (р.stdout or "").strip().splitlines() if л.strip()]
# бот — только тот процесс, чей ARGS содержит bot_signals.py (строка «все процессы»
# ниже печатается как справка и в подсчёт не идёт)
строки = [л for л in все if "bot_signals.py" in л and "/tmp/d2.py" not in л]
procs = len(строки)
ок("работает ровно один процесс бота", procs == 1, f"найдено {procs}")
for л in строки:
    ч = л.split(None, 3)
    print(f"     PID {ч[0]} (родитель {ч[1]}) {int(ч[2]) // 1024} МБ: {ч[3][:110]}")
if not строки:
    print("     процесс не найден")
    # подсказка: кто вообще занимает очередь Telegram (может быть другой модуль)
    р2 = subprocess.CompletedProcess([], 0, "\n".join(все[:8]), "")
    if (р2.stdout or "").strip():
        print("     все питоновские процессы на машине:")
        for л in р2.stdout.strip().splitlines()[:8]:
            print("       " + л.strip()[:110])

print("\n=== 2. вызов настоящих обработчиков ===")
код = r'''
import asyncio, os, sys, traceback
sys.path.insert(0, "/opt/hermes/app")
os.chdir("/opt/hermes/app")

отправлено = []

class Чат:
    id = 522298953
class Отправитель:
    chat = Чат()
    from_user = type("U", (), {"id": 522298953, "first_name": "Арт", "username": "art"})()
    text = ""
    async def answer(self, text, reply_markup=None):
        отправлено.append(str(text)[:120])
        return type("M", (), {"message_id": 1})()

try:
    import bot_signals
    print("модуль:", bot_signals.__file__)
    дп = bot_signals.сборка_диспетчера()
    print("диспетчер:", type(дп).__name__)
except Exception as е:
    print("ОШИБКА ЗАГРУЗКИ:", type(е).__name__, str(е)[:300])
    traceback.print_exc(limit=4)
    sys.exit(2)

ловцы = []
for н in дп.message.handlers:
    for ф in н.filters:
        # aiogram 3: фильтр обёрнут в FilterObject, а сам Command лежит в .callback
        for объект in (ф, getattr(ф, "callback", None)):
            if объект is None:
                continue
            ком = getattr(объект, "commands", None)
            if isinstance(ком, (set, tuple, list, frozenset)):
                ловцы.append((set(map(str, ком)), н.callback))
            elif isinstance(ком, str):
                ловцы.append(({ком}, н.callback))
print("найдено обработчиков с командами:", len(ловцы))
print("все команды:", sorted({к for ком, _ in ловцы for к in ком}))

for имя in ("stats", "risk_test", "history", "signal"):
    обработчик = next((cb for ком, cb in ловцы if имя in ком), None)
    if обработчик is None:
        print(f"  {имя}: НЕ ЗАРЕГИСТРИРОВАН")
        continue
    м = Отправитель()
    м.text = "/" + имя + (" BTC" if имя == "signal" else "")
    отправлено.clear()
    try:
        asyncio.run(обработчик(м))
        print(f"  {имя}: вызван без ошибок, ответ {len(отправлено)} симв.")
        if отправлено:
            print("     ", отправлено[0].replace("\n", " ")[:110])
    except Exception as е:
        print(f"  {имя}: УПАЛ {type(е).__name__}: {str(е)[:160]}")
        traceback.print_exc(limit=3)
'''
р = subprocess.run([ВЕНВ, "-X", "utf8", "-c", код], capture_output=True, text=True,
                   timeout=240, encoding="utf-8", errors="replace")
вывод = (р.stdout or "") + (("\nSTDERR:\n" + р.stderr[-1200:]) if р.stderr.strip() else "")
вывод_бота = р.stdout or ""      # сохраняем ДО раздела 3: ниже `р` перезапишется journalctl
# Первый фрагмент вывода — сбой самой загрузки, а не раздел 2. Поэтому маркер
# начала раздела 2 берём из ПЕРВОГО появления строки обработчиков, а не из заголовка.
print(вывод.strip()[:3000] or "пустой вывод")
# Никаких проверок «не падает» при пустом разделе 2: молчание — это не успех.
for имя in ПРОБЫ:
    ок(f"/{имя} отвечает", f"  {имя}: вызван без ошибок" in р.stdout)
    ок(f"/{имя} падает с ошибкой", f"  {имя}: УПАЛ" in р.stdout)

print("\n=== 3. что бот делал последние 20 минут ===")
р = subprocess.run(["bash", "-c",
                    "journalctl -u hermes-bot --since '20 min ago' --no-pager | tail -20"],
                   capture_output=True, text=True, timeout=90)
print("     " + ("\n     ".join(р.stdout.strip().splitlines())
                 or "нет записей (бот не пишет в journalctl без ошибок — это норма)"))

# Итог — по выводу РАЗДЕЛА 2. Раньше сюда попадал stdout последней команды
# (journalctl из раздела 3), и итог врал: «ни одна не вызвана» при живых командах.
# Границы раздела 2: от его заголовка до раздела 3.
_вывод = вывод_бота
# Вывод дочернего вызова НЕ содержит заголовка «=== 2.» (он печатается здесь, в родителе).
# Поэтому признак раздела 2 — строка «найдено обработчиков», а признак раздела 3 — «ОК  /».
_н = _вывод.find("найдено обработчиков")
_к = _вывод.find("ОК  /", _н) if _н >= 0 else -1
раздел2 = _вывод[_н:_к] if _н >= 0 else ""
провалов = sum(раздел2.count(м) for м in ("НЕ ЗАРЕГИСТРИРОВАН", "УПАЛ "))
if not any(f"{и}: вызван без ошибок" in раздел2 for и in ПРОБЫ):
    print("НИ ОДНА КОМАНДА НЕ ВЫЗВАНА — смотрите ОШИБКА ЗАГРУЗКИ выше")
    провалов = max(провалов, 1)
# ВАЖНО: ненулевой код возврата дочернего вызова — это НЕ провал команд.
# Скрипт внутри намеренно завершается 1, когда нашёл проблему и уже напечатал её.
# Поэтому код возврата здесь не учитываем: считаем только явные метки в выводе.
if "найдено обработчиков с командами" not in раздел2:
    print("РАЗДЕЛ 2 НЕ ОТРАБОТАЛ — причина выше")
    print("  " + ("stderr пуст" if not (р.stderr or "").strip()
                  else (р.stderr or "").strip().splitlines()[-1][:200]))
    провалов = max(провалов, 1)
print(f"\nИТОГ: {'все команды работают' if not провалов else f'проблем: {провалов}'}")
sys.exit(0 if not провалов else 1)
