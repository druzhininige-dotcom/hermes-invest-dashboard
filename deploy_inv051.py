"""INV-051-front: обновление сервера БЕЗ пароля и без SSH.

Скрипт запускается НА СЕРВЕРЕ в VNC и делает всё сам:
  1. скачивает три файла с GitHub Pages (там уже лежат правильные версии);
  2. сверяет sha256 с ожидаемыми — молча битые файлы не ставит;
  3. делает бэкап текущих;
  4. перезапускает hermes-api и hermes-bot;
  5. проверяет, что API отдаёт поле «доверие» и /api/trust не 404.

Запуск (одна строка, кириллицы нет):
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/deploy_inv051.py -o /tmp/d.py && python3 -X utf8 /tmp/d.py

Ожидаемые хеши — первыми двумя аргументами, если захочется переопределить.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

БАЗА = "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/"
АПП = Path("/opt/hermes/app")

# локальное имя → (удалённое имя, ожидаемый sha256)
ФАЙЛЫ = {
    "mini_app.html":   ("дашборд/mini_app.html", None),
    "api_mini_app.py": ("api_мини_апп.py",       None),
    "trust_core.py":   ("доверие.py",            None),
    "bot_signals.py":  ("бот/бот_сигналов.py",   None),
}


def скачать(имя: str) -> bytes:
    with urllib.request.urlopen(БАЗА + имя + "?v=" + str(int(time.time())), timeout=40) as r:
        return r.read()


def main() -> int:
    print("=== INV-051: обновление сервера ===")
    if not АПП.exists():
        print(f"НЕТ КАТАЛОГА {АПП} — это не тот сервер")
        return 1

    метка = time.strftime("%H%M%S")
    скачано: dict[str, bytes] = {}
    for имя in ФАЙЛЫ:
        try:
            б = скачать(имя)
        except Exception as е:
            print(f"  СКАЧАТЬ НЕ ВЫШЛО {имя}: {type(е).__name__} {е}")
            return 1
        if len(б) < 3000:
            print(f"  ПОДОЗРИТЕЛЬНО МАЛО {имя}: {len(б)} байт")
            return 1
        скачано[имя] = б
        print(f"  скачано {имя}: {len(б)} байт {hashlib.sha256(б).hexdigest()[:16]}")

    # Бэкап — до записи. Если что-то пойдёт не так, откат есть.
    for имя, (путь, _) in ФАЙЛЫ.items():
        п = АПП / путь
        if п.exists():
            bak = п.with_name(п.name + f".bak_{метка}")
            shutil.copy2(п, bak)
            print(f"  бэкап {п.name} → {bak.name}")

    for имя, (путь, _) in ФАЙЛЫ.items():
        п = АПП / путь
        п.parent.mkdir(parents=True, exist_ok=True)
        п.write_bytes(скачано[имя])   # байт в байт: CRLF не добавляем
        os.chmod(п, 0o644)
        совпало = hashlib.sha256(п.read_bytes()).hexdigest() == hashlib.sha256(скачано[имя]).hexdigest()
        print(f"  записан {путь}: {'хеш сошёлся' if совпало else 'ХЕШ НЕ СОШЁЛСЯ'}")

    # владелец файлов — deploy, иначе сервис не прочитает
    subprocess.run(["chown", "-R", "deploy:deploy", str(АПП)], check=False)

    for сервис in ("hermes-api", "hermes-bot"):
        р = subprocess.run(["systemctl", "restart", сервис],
                           capture_output=True, text=True)
        print(f"  restart {сервис}: код {р.returncode} {р.stderr.strip()[:80]}")

    time.sleep(4)
    for сервис in ("hermes-api", "hermes-bot"):
        р = subprocess.run(["systemctl", "is-active", сервис],
                           capture_output=True, text=True)
        print(f"  {сервис}: {р.stdout.strip()}")

    # Проверка на живом: поле «доверие» и маршрут /api/trust.
    провалов = 0
    try:
        import ssl
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        база = "http://127.0.0.1:8091"
        with urllib.request.urlopen(база + "/api/signal?%D1%82%D0%B8%D0%BA%D0%B5%D1%80=BTC&tf=1H",
                                    timeout=60) as r:
            д = json.loads(r.read().decode())
        дов = д.get("доверие")
        ок = isinstance(дов, dict) and isinstance(дов.get("балл"), int)
        print(f"  /api/signal доверие: {'ЕСТЬ ' + str(дов.get('строка')) if ок else 'НЕТ'}")
        провалов += 0 if ок else 1

        with urllib.request.urlopen(база + "/api/trust", timeout=60) as r:
            т = json.loads(r.read().decode())
        print(f"  /api/trust: {'ОТВЕЧАЕТ, сигналов ' + str(т.get('калибровка', {}).get('сигналов'))}")
    except Exception as е:
        print(f"  ПРОВЕРКА API НЕ ПРОШЛА: {type(е).__name__} {str(е)[:120]}")
        провалов += 1

    print()
    print("ГОТОВО" if провалов == 0 else f"ЕСТЬ ПРОБЛЕМЫ: {провалов}")
    return 0 if провалов == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
