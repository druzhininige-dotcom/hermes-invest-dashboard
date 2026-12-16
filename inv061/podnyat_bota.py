# -*- coding: utf-8 -*-
"""поднять_бота.py — VNC-команда: поднять hermes-bot и проверить, что он жив.

Что делать на сервере (VNC):
    curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/podnyat_bota.py -o /tmp/b.py && python3 -X utf8 /tmp/b.py

Скрипт:
  1) показывает systemctl status hermes-bot (кратко);
  2) делает systemctl start hermes-bot (если не активен) — только если не active;
  3) ждёт 4 с и печатает is-active;
  4) читает токен из /opt/hermes/app/.env и спрашивает Telegram getUpdates:
     • «409 Conflict» = бот ЗАБИРАЕТ сообщения (жив) — это и есть цель;
     • «ok: True, 0 updates» = НИКТО НЕ ЗАБИРАЕТ (бот всё ещё мёртв).
"""
from __future__ import annotations

import json
import subprocess
import time
import urllib.request

СЕРВИС = "hermes-bot"
ENV = "/opt/hermes/app/.env"


def systemctl(*арг: str) -> subprocess.CompletedProcess:
    return subprocess.run(["systemctl", *арг], capture_output=True, text=True)


def активен() -> str:
    return (systemctl("is-active", СЕРВИС).stdout or "").strip()


def токен() -> str:
    try:
        with open(ENV, encoding="utf-8") as ф:
            for стр in ф:
                if стр.startswith("INVEST_SIGNALS_BOT_TOKEN="):
                    return стр.split("=", 1)[1].strip()
    except OSError:
        pass
    return ""


def проверка_telegram() -> tuple[str, bool]:
    """Возвращает (описание, жив_ли_бот)."""
    т = токен()
    if not т:
        return "токен не найден в " + ENV, False
    try:
        with urllib.request.urlopen(
            f"https://api.telegram.org/bot{т}/getUpdates?timeout=1&limit=1",
            timeout=25,
        ) as r:
            д = json.loads(r.read().decode())
        return f"getUpdates ok={д.get('ok')}, updates={len(д.get('result', []))}", False
    except urllib.error.HTTPError as е:
        тело = е.read().decode("utf-8", "replace")
        if "409" in тело or "terminated by other getUpdates" in тело:
            return "409 Conflict — бот ЗАБИРАЕТ сообщения (ЖИВ)", True
        return f"HTTP {е.code}: {тело[:120]}", False
    except Exception as е:  # noqa: BLE001
        return f"ошибка запроса: {type(е).__name__} {str(е)[:80]}", False


def main() -> int:
    print("1) было:", активен())

    if активен() != "active":
        р = systemctl("start", СЕРВИС)
        print(f"   systemctl start: код {р.returncode} {р.stderr.strip()[:80]}")
        time.sleep(4)

    стало = активен()
    print("2) стало:", стало)

    # подробный статус — последние 5 строк, чтобы видеть причину падения
    ст = systemctl("status", "no-pager", "-n", "5", СЕРВИС)
    for строка in (ст.stdout or "").splitlines()[-5:]:
        print("   ", строка.strip())

    if стало != "active":
        print("\nИТОГ: бот НЕ поднялся")
        return 1

    описание, жив = проверка_telegram()
    print("3) Telegram:", описание)
    print("\nИТОГ:", "бот ЖИВ" if жив else "бот поднят как процесс, но Telegram сообщения НЕ забирает")
    return 0 if жив else 1


if __name__ == "__main__":
    raise SystemExit(main())
