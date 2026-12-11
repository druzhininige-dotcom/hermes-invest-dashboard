"""Живой тест доставки — токен берётся у процесса бота, а не угадывается по имени.

Источники токена по порядку (первый успешный):
  1. /proc/<pid>/environ — окружение ЖИВОГО процесса: там токен точно есть,
     потому что бот работает; имя переменной не угадываем, ищем по значению
     «<цифры>:<35 символов>» — формат токена Telegram;
  2. файлы .env службы, все переменные подряд, тоже поиском по значению.

Дальше только чтение Telegram: getMe, getWebhookInfo, getUpdates(timeout=0).
Ничего не отправляется и не меняется.

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_delivery.py -o /tmp/cd.py && /opt/hermes/venv/bin/python -X utf8 /tmp/cd.py
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request

ОБРАЗЕЦ = re.compile(r"\b(\d{6,}:[A-Za-z0-9_-]{30,})\b")


def из_процессов() -> tuple[str, str]:
    """Ищем токен в окружении процессов питона. Понимает и \0-разделённый, и обычный текст."""
    try:
        пиды = [п for п in os.listdir("/proc") if п.isdigit()]
    except FileNotFoundError:
        return "", "нет /proc (не Linux)"
    for пид in пиды:
        try:
            with open(f"/proc/{пид}/cmdline", "rb") as ф:
                if b"bot_signals" not in ф.read():
                    continue
            with open(f"/proc/{пид}/environ", "rb") as ф:
                сырое = ф.read().replace(b"\0", b"\n").decode("utf-8", "replace")
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        if м := ОБРАЗЕЦ.search(сырое):
            имя = next((с.split("=", 1)[0] for с in сырое.splitlines()
                        if м.group(1) in с and "=" in с), "?")
            return м.group(1), f"/proc/{пид}/environ, переменная {имя}"
    return "", "в процессах бота токен не найден"


def из_файлов() -> tuple[str, str]:
    for путь in ("/opt/hermes/.env", "/opt/hermes/app/.env"):
        try:
            with open(путь, encoding="utf-8") as ф:
                текст = ф.read()
        except FileNotFoundError:
            continue
        if м := ОБРАЗЕЦ.search(текст):
            имя = next((с.split("=", 1)[0] for с in текст.splitlines()
                        if м.group(1) in с and "=" in с), "?")
            return м.group(1), f"{путь}, переменная {имя}"
    return "", "в .env токен не найден"


def взять_токен() -> tuple[str, str]:
    if т := os.environ.get("CD_TOKEN"):
        return т, "переменная окружения CD_TOKEN"
    for источник in (из_процессов, из_файлов):
        т, где = источник()
        if т:
            return т, где
    return "", "токен не найден нигде"


def спросить(токен: str, метод: str, данные: dict | None = None) -> tuple[int, dict]:
    адрес = f"https://api.telegram.org/bot{токен}/{метод}"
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

    print("=== 0. откуда токен ===")
    токен, где = взять_токен()
    if not токен:
        print("НЕ НАЙДЕН:", где)
        print("\nИТОГ: проблем: 1")
        return 1
    print(f"найден: {где}, длина {len(токен)}")

    print("\n=== 1. кто в токене ===")
    код, отв = спросить(токен, "getMe")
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
    код, отв = спросить(токен, "getWebhookInfo")
    if код == 200 and отв.get("ok"):
        и = отв["result"]
        if и.get("url"):
            print(f"ВЕБХУК УСТАНОВЛЕН: {и['url']}")
            print("  → Telegram отдаёт обновления на вебхук, а не боту")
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
    код, отв = спросить(токен, "getUpdates", {"timeout": 0, "limit": 5})
    if код == 409:
        print("409 Conflict — обновления забирает ДРУГОЙ процесс")
        print("  описание:", отв.get("description"))
        проблем += 1
    elif код == 200 and отв.get("ok"):
        обн = отв.get("result") or []
        print(f"в очереди: {len(обн)}")
        for о in обн[-5:]:
            if с := о.get("message"):
                print(f"  от {с.get('from', {}).get('id')}: {(с.get('text') or '')[:60]}")
    else:
        print("getUpdates НЕ ОТВЕТИЛ:", код, отв)
        проблем += 1

    print(f"\nИТОГ: проблем: {проблем}")
    return 0 if проблем == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
