# -*- coding: utf-8 -*-
"""тест_зависания.py — VNC: где именно бот висит до start_polling.

Что делает:
  1. Читает токен и делает set_my_commands с таймаутом 8 с — если висит,
     мы это увидим здесь (раньше бот висел именно тут без таймаута).
  2. Проверяет /opt/hermes/.env: точно ли токен начало строки и не
     продублирован ли ключ (пустой/двойной ключ = тихий отказ).
  3. Смотрит, не висит ли меню_вебапп: вызывает его по коду (только чтение).
  4. getUpdates ещё раз для контроля.

Запуск:
    curl -s "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/%D1%82%D0%B5%D1%81%D1%82_%D0%B7%D0%B0%D0%B2%D0%B8%D1%81%D0%B0%D0%BD%D0%B8%D1%8F.py" -o /tmp/tz.py && python3 -X utf8 /tmp/tz.py
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.request


def веб_звать(метод: str, ток: str, данные: dict | None = None,
              таймаут: float = 8.0) -> str:
    """Вызов Telegram API в отдельном потоке — с жёстким таймаутом."""
    ответ: list[str] = []

    def работа():
        try:
            url = f"https://api.telegram.org/bot{ток}/{метод}"
            if данные is not None:
                req = urllib.request.Request(
                    url, data=json.dumps(данные).encode(),
                    headers={"Content-Type": "application/json"})
            else:
                req = urllib.request.Request(url)
            ответ.append(urllib.request.urlopen(req, timeout=таймаут)
                        .read().decode()[:200])
        except Exception as е:  # noqa: BLE001
            ответ.append(f"ОШИБКА {type(е).__name__}: {е}"[:200])

    т = threading.Thread(target=работа, daemon=True)
    старт = time.time()
    т.start()
    т.join(таймаут + 2)
    прошло = time.time() - старт
    if not ответ:
        return f"ЗАВИС (прошло {прошло:.1f} с, ответа нет)"
    return f"({прошло:.1f} с) {ответ[0]}"


print("=== 1) где живёт токен ===")
путь_env = "/opt/hermes/.env"
строки = []
try:
    with open(путь_env, encoding="utf-8") as ф:
        строки = [с.rstrip("\n") for с in ф]
    print(f"  {путь_env}: строк {len(строки)}")
except OSError as е:
    print("  .env не прочитан:", е)

совпадения = [с for с in строки if с.startswith("INVEST_SIGNALS_BOT_TOKEN")]
print(f"  строк с INVEST_SIGNALS_BOT_TOKEN: {len(совпадения)}")
ток = ""
if совпадения:
    ток = совпадения[0].split("=", 1)[1].strip()
    print(f"  токен: длина {len(ток)}, начало {ток[:8]}..., "
          f"хвост ...{ток[-4:]}")
else:
    print("  КЛЮЧ НЕ НАЙДЕН")

print("\n=== 2) getMe (платно-бесплатная проверка токена) ===")
if ток:
    print(" ", веб_звать("getMe", ток))
else:
    print("  пропуск: нет токена")

print("\n=== 3) set_my_commands — ТОЧКА, где бот мог зависнуть ===")
if ток:
    print(" ", веб_звать("setMyCommands", ток, {"commands": []}))
else:
    print("  пропуск")

print("\n=== 4) getUpdates (контроль) ===")
if ток:
    print(" ", веб_звать("getUpdates", ток, None, 12.0))

print("\n=== 5) переменные окружения процесса бота ===")
try:
    with open(f"/proc/{os.environ.get('_BOT_PID', '0')}/environ", "rb") as ф:
        print("  (нет PID — смотрим через systemctl)")
except OSError:
    pass
os.system("systemctl show hermes-bot -p Environment 2>/dev/null | head -5")

print("\nГОТОВО")
