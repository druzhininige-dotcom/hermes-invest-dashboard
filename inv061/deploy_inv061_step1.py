# -*- coding: utf-8 -*-
"""deploy_inv061_step1.py — деплой INV-061 шага 1 (фильтр «Крипта / Биржа»).

Запускается НА СЕРВЕРЕ (VNC), пароля и SSH не требует:
  1. скачивает 6 файлов из GitHub Pages (каталог inv061/);
  2. сверяет sha256 каждого с ожидаемым — битые не ставит;
  3. делает бэкап текущих файлов;
  4. кладёт файлы в /opt/hermes/app/ под ИХ СЕРВЕРНЫМИ именами;
  5. добавляет маршрут /api/signals/filter через лончер (замороженный
     api_мини_апп.py НЕ правится: маршрут живёт в памяти);
  6. правит ExecStart юнита hermes-api на запуск_api_шаг1.py;
  7. перезапускает hermes-api;
  8. проверяет на живом API /api/signals/filter → «сохранено»: true.

Запуск (одна строка, кириллицы в URL нет):
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/deploy_inv061_step1.py -o /tmp/d1.py && python3 -X utf8 /tmp/d1.py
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

БАЗА = "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/inv061/"
АПП = Path("/opt/hermes/app")
ЮНИТ = Path("/etc/systemd/system/hermes-api.service")

# имя на сервере → имя на Pages
ФАЙЛЫ = {
    "подписчики.py":       "podpischiki.py",
    "ux_мира.py":          "ux_mira.py",
    "follow_up.py":        "follow_up.py",
    "фильтр_сигналов.py":  "filtr_signalov.py",
    "перехват_контекста_сигнала.py": "perehvat_konteksta.py",
    "запуск_api_шаг1.py":  "zapusk_api_shag1.py",
}
# отдельная статика
HTML_ЦЕЛЬ = АПП / "дашборд" / "mini_app.html"
HTML_ИСТОЧНИК = "mini_app.html"

# ожидаемые sha256 файлов НА PAGES (как их отдаёт GitHub Pages, LF).
# Сверяется с фактом скачивания: битая загрузка → отказ ставить.
ОЖИДАЕМЫЕ = {
    "podpischiki.py":      "41d137c7c3a6cdaa5c46df6ca22defc5a5e39fc8daf679b8194290bf7b626e3d",
    "ux_mira.py":          "5abad98081bc32f9735529c3a65c6d58d73a36d9390faa02deab9cfa9266bd67",
    "follow_up.py":        "70376ecf1e52475731bdc8c35144be9c1e7bb3e14fe2468a15a3beb823b20d03",
    "filtr_signalov.py":   "ee872c271db943df22a22175f8c0f21fdd3b47427e535cd0fd83b2c9fbd3d462",
    "perehvat_konteksta.py": "f67b9323eb7c988701c1c1f9e4ccc37b9c8592a6b287174553e5770f13009e1c",
    "zapusk_api_shag1.py": "edd997a2b67b360c62e6f8485b8eedd51c0a1734a4f226ac6c7a3587d44efbcb",
    "mini_app.html":       "98f9251bfb958167031652e4c43292ebb9910d2d8c2987dbbebd86efd4845755",
}


def сверить(имя_на_pages: str, байты: bytes) -> bool:
    """Сверка скачанного с ожидаемым хешем (если ожидание задано)."""
    жд = ОЖИДАЕМЫЕ.get(имя_на_pages)
    if not жд:
        return True
    факт = hashlib.sha256(байты).hexdigest()
    if факт != жд:
        print(f"  ХЕШ НЕ СОШЁЛСЯ {имя_на_pages}: ждём {жд[:16]}, пришло {факт[:16]}")
        return False
    return True


def скачать(имя: str) -> bytes:
    with urllib.request.urlopen(БАЗА + имя + "?v=" + str(int(time.time())), timeout=40) as r:
        return r.read()


def main() -> int:
    print("=== INV-061 шаг 1: фильтр Крипта / Биржа ===")
    if not АПП.exists():
        print(f"НЕТ КАТАЛОГА {АПП} — это не тот сервер")
        return 1

    метка = time.strftime("%H%M%S")
    провалов = 0

    # ── 1. скачать и сверить ────────────────────────────────────────────
    скачано: dict[str, bytes] = {}
    for имя, имя_на_pages in ФАЙЛЫ.items():
        try:
            б = скачать(имя_на_pages)
        except Exception as е:
            print(f"  СКАЧАТЬ НЕ ВЫШЛО {имя_на_pages}: {type(е).__name__} {е}")
            return 1
        if len(б) < 400:
            print(f"  ПОДОЗРИТЕЛЬНО МАЛО {имя_на_pages}: {len(б)} байт")
            return 1
        if not сверить(имя_на_pages, б):
            return 1
        скачано[имя] = б
        print(f"  скачано {имя}: {len(б)} б {hashlib.sha256(б).hexdigest()[:16]}")

    try:
        html = скачать(HTML_ИСТОЧНИК)
    except Exception as е:
        print(f"  СКАЧАТЬ НЕ ВЫШЛО {HTML_ИСТОЧНИК}: {type(е).__name__} {е}")
        return 1
    if len(html) < 50000:
        print(f"  HTML ПОДОЗРИТЕЛЬНО МАЛО: {len(html)} байт")
        return 1
    if not сверить(HTML_ИСТОЧНИК, html):
        return 1
    if "signal-category" not in html.decode("utf-8", "ignore"):
        print("  В HTML НЕТ БЛОКА ФИЛЬТРА (signal-category) — не ставим")
        return 1
    print(f"  скачано mini_app.html: {len(html)} б {hashlib.sha256(html).hexdigest()[:16]}")

    # ── 2. бэкап ────────────────────────────────────────────────────────
    for имя in скачано:
        п = АПП / имя
        if п.exists():
            shutil.copy2(п, п.with_name(п.name + f".bak_{метка}"))
            print(f"  бэкап {п.name}")
    if HTML_ЦЕЛЬ.exists():
        shutil.copy2(HTML_ЦЕЛЬ, HTML_ЦЕЛЬ.with_name(HTML_ЦЕЛЬ.name + f".bak_{метка}"))
        print(f"  бэкап {HTML_ЦЕЛЬ.name}")

    # ── 3. записать файлы ───────────────────────────────────────────────
    for имя, байты in скачано.items():
        п = АПП / имя
        п.write_bytes(байты)
        os.chmod(п, 0o644)
        ок = hashlib.sha256(п.read_bytes()).hexdigest() == hashlib.sha256(байты).hexdigest()
        print(f"  записан {имя}: {'хеш сошёлся' if ок else 'ХЕШ НЕ СОШЁЛСЯ'}")
        if not ок:
            return 1

    HTML_ЦЕЛЬ.parent.mkdir(parents=True, exist_ok=True)
    HTML_ЦЕЛЬ.write_bytes(html)
    os.chmod(HTML_ЦЕЛЬ, 0o644)
    ок = hashlib.sha256(HTML_ЦЕЛЬ.read_bytes()).hexdigest() == hashlib.sha256(html).hexdigest()
    print(f"  записан дашборд/mini_app.html: {'хеш сошёлся' if ок else 'ХЕШ НЕ СОШЁЛСЯ'}")
    if not ок:
        return 1

    # ── 4. ExecStart юнита hermes-api ───────────────────────────────────
    if not ЮНИТ.exists():
        print(f"  НЕТ ЮНИТА {ЮНИТ}")
        провалов += 1
    else:
        текст = ЮНИТ.read_text(encoding="utf-8")
        if "запуск_api_шаг1.py" in текст:
            print("  ExecStart уже на запуск_api_шаг1.py — не меняем")
        else:
            строки = текст.splitlines()
            новые = []
            заменено = False
            for с in строки:
                if с.startswith("ExecStart=") and "api_мини_апп.py" in с:
                    новые.append("ExecStart=/opt/hermes/venv/bin/python -X utf8 "
                                 "/opt/hermes/app/запуск_api_шаг1.py --порт 8091")
                    заменено = True
                else:
                    новые.append(с)
            if not заменено:
                print("  НЕ НАШЛИ ExecStart с api_мини_апп.py — юнит не тронут")
                провалов += 1
            else:
                ЮНИТ.write_text("\n".join(новые) + "\n", encoding="utf-8")
                print("  ExecStart → запуск_api_шаг1.py")

    subprocess.run(["chown", "-R", "deploy:deploy", str(АПП)], check=False)
    subprocess.run(["systemctl", "daemon-reload"], check=False)

    р = subprocess.run(["systemctl", "restart", "hermes-api"], capture_output=True, text=True)
    print(f"  restart hermes-api: код {р.returncode} {р.stderr.strip()[:80]}")
    time.sleep(6)

    р = subprocess.run(["systemctl", "is-active", "hermes-api"], capture_output=True, text=True)
    сост = р.stdout.strip()
    print(f"  hermes-api: {сост}")
    if сост != "active":
        провалов += 1

    # ── 5. проверка на живом API ────────────────────────────────────────
    база = "http://127.0.0.1:8091"
    try:
        with urllib.request.urlopen(база + "/api/signals/filter?%D0%BF%D0%BE%D0%BB%D1%8C%D0%B7%D0%BE"
                                    "%D0%B2%D0%B0%D1%82%D0%B5%D0%BB%D1%8C=%D0%B3%D0%BE%D1%81%D1%82%D1%8C",
                                    timeout=30) as r:
            д = json.loads(r.read().decode())
        print(f"  /api/signals/filter: категория={д.get('категория')}, сохранено={д.get('сохранено')}")
    except Exception as е:
        print(f"  /api/signals/filter: НЕ ОТВЕЧАЕТ — {type(е).__name__} {str(е)[:90]}")
        провалов += 1

    # штатный маршрут не потерян
    try:
        with urllib.request.urlopen(база + "/api/report/level?%D0%BF%D0%BE%D0%BB%D1%8C%D0%B7%D0%BE"
                                    "%D0%B2%D0%B0%D1%82%D0%B5%D0%BB%D1%8C=%D0%B3%D0%BE%D1%81%D1%82%D1%8C",
                                    timeout=30) as r:
            r.read()
        print("  /api/report/level: отвечает (штатные маршруты на месте)")
    except Exception as е:
        print(f"  /api/report/level: НЕ ОТВЕЧАЕТ — {type(е).__name__} {str(е)[:90]}")
        провалов += 1

    # латинский путь (в VNC кириллицу не набрать): user + category=crypto
    try:
        with urllib.request.urlopen(база + "/api/signals/filter?user=%D0%B3%D0%BE%D1%81%D1%82%D1%8C"
                                    "&category=crypto", timeout=30) as r:
            д = json.loads(r.read().decode())
        ок_лат = д.get("категория") == "крипта" and д.get("сохранено") is True
        print(f"  латиница user+category=crypto: категория={д.get('категория')}, "
              f"сохранено={д.get('сохранено')} — {'ОК' if ок_лат else 'НЕ ОК'}")
        if not ок_лат:
            провалов += 1
    except Exception as е:
        print(f"  латиница user+category=crypto: НЕ ОТВЕЧАЕТ — {type(е).__name__} {str(е)[:90]}")
        провалов += 1

    # CORS: страница на GitHub Pages ходит к нам с другого домена
    try:
        зап = urllib.request.Request(
            база + "/api/market",
            headers={"Origin": "https://druzhininige-dotcom.github.io"})
        with urllib.request.urlopen(зап, timeout=30) as r:
            cors = r.headers.get("Access-Control-Allow-Origin")
        зап2 = urllib.request.Request(
            база + "/api/market", method="OPTIONS",
            headers={"Origin": "https://druzhininige-dotcom.github.io",
                     "Access-Control-Request-Method": "GET"})
        with urllib.request.urlopen(зап2, timeout=30) as r2:
            код_опт = r2.status
        ок_cors = cors == "https://druzhininige-dotcom.github.io" and код_опт in (200, 204)
        print(f"  CORS для github.io: Allow-Origin={cors}, OPTIONS={код_опт} — "
              f"{'ОК' if ок_cors else 'НЕ ОК'}")
        if not ок_cors:
            провалов += 1
    except Exception as е:
        print(f"  CORS: НЕ ОТВЕЧАЕТ — {type(е).__name__} {str(е)[:90]}")
        провалов += 1

    print()
    print("ГОТОВО" if провалов == 0 else f"ЕСТЬ ПРОБЛЕМЫ: {провалов}")
    return 0 if провалов == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
