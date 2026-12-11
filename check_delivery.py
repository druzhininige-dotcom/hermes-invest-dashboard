"""Живой тест доставки: доходит ли /stats до бота — без чтения логов.

Что делает (только чтение, ничего не отправляет и не меняет):
  1. getMe — какой бот на самом деле в токене (-X utf8, без кириллицы в команде);
  2. getWebhookInfo — нет ли висящего вебхука: он и есть главная причина
     «бот молчит при живом процессе», потому что getUpdates тогда падает 409;
  3. getUpdates с timeout=0 — что ждёт в очереди (НЕ забирает: бот держит long polling).

Внимание: пункт 3 может вернуть 409 Conflict — это НЕ ошибка скрипта, а доказательство,
что процесс 6626 сейчас забирает обновления. Именно так и должно быть у живого бота.

Запуск на сервере:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_delivery.py -o /tmp/cd.py && /opt/hermes/venv/bin/python -X utf8 /tmp/cd.py
"""
import json
import os
import sys
import urllib.error
import urllib.request


def токен() -> str:
    """Токен берём из EnvironmentFile службы, а не из кода."""
    for путь in ("/opt/hermes/.env", "/opt/hermes/app/.env"):
        try:
            with open(путь, encoding="utf-8") as ф:
                for строка in ф:
                    к, _, з = строка.strip().partition("=")
                    if к.strip() in ("TG_TOKEN", "TELEGRAM_TOKEN", "BOT_TOKEN"):
                        return з.strip().strip("'\"")
        except FileNotFoundError:
            continue
    return os.environ.get("TG_TOKEN") or ""


def спросить(метод: str, данные: dict | None = None) -> tuple[int, dict]:
    т = токен()
    if not т:
        return 0, {"error": "токен не найден в /opt/hermes/.env"}
    адрес = f"https://api.telegram.org/bot{т}/{метод}"
    тело = json.dumps(данные).encode() if данные else None
    запрос = urllib.request.Request(адрес, data=тело,
                                    headers={"Content-Type": "application/json"} if тело else {})
    try:
        with urllib.request.urlopen(запрос, timeout=30) as о:
            return о.status, json.loads(о.read())
    except urllib.error.HTTPError as е:
        try:
            return е.code, json.loads(е.read())
        except Exception:
            return е.code, {"error": "не JSON"}
    except Exception as е:
        return 0, {"error": f"{type(е).__name__}: {е}"}


def main() -> int:
    проблем = 0

    print("=== 1. кто в токене ===")
    код, отв = спросить("getMe")
    if код == 200 and отв.get("ok"):
        б = отв["result"]
        print(f"бот: @{б.get('username')} (id {б.get('id')}) имя: {б.get('first_name')}")
        if б.get("username") != "hermes_invest_vl_bot":
            print("ВНИМАНИЕ: это не @hermes_invest_vl_bot")
            проблем += 1
    else:
        print("getMe НЕ ОТВЕТИЛ:", код, отв)
        проблем += 1

    print("\n=== 2. вебхук (главная причина молчания) ===")
    код, отв = спросить("getWebhookInfo")
    if код == 200 and отв.get("ok"):
        и = отв["result"]
        адрес = и.get("url") or ""
        if адрес:
            print(f"ВЕБХУК УСТАНОВЛЕН: {адрес}")
            print("  → long polling не работает: Telegram отдаёт обновления на вебхук, а не боту")
            print(f"  pending_updates: {и.get('pending_update_count')}")
            print(f"  last_error: {и.get('last_error_message')}")
            проблем += 1
        else:
            print("вебхука нет — long polling разрешён (это правильно)")
            print(f"  pending_updates: {и.get('pending_update_count')}")
    else:
        print("getWebhookInfo НЕ ОТВЕТИЛ:", код, отв)
        проблем += 1

    print("\n=== 3. очередь обновлений (кто их забирает) ===")
    код, отв = спросить("getUpdates", {"timeout": 0, "limit": 5})
    if код == 409:
        print("409 Conflict — обновления забирает ДРУГОЙ процесс или вебхук")
        print("  описание:", отв.get("description"))
        проблем += 1
    elif код == 200 and отв.get("ok"):
        обн = отв.get("result") or []
        print(f"в очереди: {len(обн)}")
        for о in обн[-5:]:
            с = о.get("message")
            if с:
                print(f"  от {с.get('from', {}).get('id')}: {(с.get('text') or '')[:60]}")
    else:
        print("getUpdates НЕ ОТВЕТИЛ:", код, отв)
        проблем += 1

    print(f"\nИТОГ: проблем: {проблем}")
    return 0 if проблем == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
