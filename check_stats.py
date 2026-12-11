"""Проверка команд /stats /history /risk_test НА СЕРВЕРЕ — без кириллицы в консоли.

Имена функций берутся из модуля машинно (по префиксу в байтах), в команде нет
ни одной русской буквы. Если консоль VPS перебьёт раскладку — это уже неважно:
всё русское лежит внутри файла и читается в UTF-8.

Запуск на сервере:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_stats.py -o /tmp/cs.py && /opt/hermes/venv/bin/python -X utf8 /tmp/cs.py

Что печатает:
  - каким файлом запущена служба (из /proc/6626/cmdline);
  - сколько функций в signal_bot_cmds и их имена в hex (чтобы видеть без искажений);
  - результат вызова каждой *_полный / *_статистики* функции на chat_id 522298953;
  - traceback, если падает.
"""
import os
import sys
import traceback

sys.path.insert(0, "/opt/hermes/app")
os.chdir("/opt/hermes/app")


def hex_имя(и: str) -> str:
    return "".join(f"\\u{ord(с):04x}" for с in и)


def main() -> int:
    проблем = 0

    print("=== 0. кто запущен ===")
    try:
        with open("/proc/6626/cmdline", "rb") as ф:
            куски = ф.read().split(b"\0")
        print("cmdline 6626:", [к.decode("utf-8", "replace") for к in куски if к])
    except Exception as е:
        # /proc есть только на Linux; локальный прогон на Windows — это не провал
        print("cmdline недоступен (не Linux?):", е)

    print("\n=== 1. модуль signal_bot_cmds ===")
    try:
        import signal_bot_cmds as s
        print("файл:", getattr(s, "__file__", "?"))
        имена = [н for н in dir(s) if not н.startswith("_")]
        print("публичных имён:", len(имена))
        for н in имена:
            print(f"  {type(getattr(s, н)).__name__:10s} {hex_имя(н)}")
        имена_функций = [н for н in имена if callable(getattr(s, н))]
    except Exception:
        print("МОДУЛЬ НЕ ЗАГРУЗИЛСЯ:")
        traceback.print_exc()
        print(f"\nИТОГ: проблем: 1")
        return 1

    print("\n=== 2. вызов функций статистики ===")
    найдено = 0
    for н in имена_функций:
        if "статистик" not in н and "истори" not in н:
            continue
        найдено += 1
        print(f"\n--- {hex_имя(н)} ---")
        ф = getattr(s, н)
        try:
            рез = ф(522298953)
            print("ВЫЗВАНА БЕЗ ОШИБОК, ответ:")
            print(str(рез)[:800])
        except TypeError as е:
            try:
                рез = ф()
                print(f"ВЫЗВАНА БЕЗ АРГУМЕНТОВ ({е}), ответ:")
                print(str(рез)[:800])
            except Exception:
                print("ПАДАЕТ:")
                traceback.print_exc()
                проблем += 1
        except Exception:
            print("ПАДАЕТ:")
            traceback.print_exc()
            проблем += 1

    if not найдено:
        print("НЕТ функций статистики/истории в модуле")
        проблем += 1

    print(f"\nИТОГ: проблем: {проблем}")
    return 0 if проблем == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
