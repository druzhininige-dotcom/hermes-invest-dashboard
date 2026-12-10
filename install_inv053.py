"""install_inv053.py — установка INV-053 на сервере. Запуск БЕЗ аргументов.

    curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/install_inv053.py -o /tmp/i.py
    python3 -X utf8 /tmp/i.py

Файлы берутся с GitHub Pages. Если нужно с другой машины — передай адрес:
    python3 -X utf8 /tmp/i.py 163.5.99.57 8913

Делает: копию старых файлов, запись новых, сверку хешей, два systemd-таймера,
перезапуск hermes-api и hermes-bot, проверку API на живом.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

АПП = Path("/opt/hermes/app")
ЛОГИ = Path("/opt/hermes/logs")
PAGES = "https://druzhininige-dotcom.github.io/hermes-invest-dashboard"

ФАЙЛЫ = [
    "follow_up.py", "signal_bot_cmds.py", "cron_follow_up.py", "cron_auto_signals.py",
    "test_risk_levels.py", "api_mini_app.py", "bot_signals.py", "mini_app.html",
]

ТАЙМЕРЫ = {
    "hermes-signals-track": ("cron_follow_up.py", "15min"),
    "hermes-signals-autoscan": ("cron_auto_signals.py", "30min"),
}


def скачать(база: str, имя: str) -> bytes:
    with urllib.request.urlopen(f"{база}/{имя}?v={int(time.time())}", timeout=60) as r:
        return r.read()


def служба(имя: str, скрипт: str) -> str:
    return (f"[Unit]\nDescription=Hermes Invest {имя}\n\n"
            f"[Service]\nType=oneshot\nUser=deploy\n"
            f"WorkingDirectory=/opt/hermes/app\nEnvironmentFile=/opt/hermes/.env\n"
            f"Environment=PYTHONPATH=/opt/hermes/app\n"
            f"ExecStart=/opt/hermes/venv/bin/python -X utf8 /opt/hermes/app/{скрипт}\n"
            f"StandardOutput=append:/opt/hermes/logs/{скрипт}.log\n"
            f"StandardError=append:/opt/hermes/logs/{скрипт}.log\n")


def таймер(имя: str, период: str) -> str:
    return (f"[Unit]\nDescription=Hermes Invest {имя}\n\n"
            f"[Timer]\nOnBootSec=3min\nOnUnitActiveSec={период}\nAccuracySec=30s\n\n"
            f"[Install]\nWantedBy=timers.target\n")


def main(база: str) -> int:
    print(f"=== INV-053: установка с {база} ===")
    if not АПП.exists():
        print(f"НЕТ {АПП} — это не тот сервер")
        return 1

    метка = time.strftime("%H%M%S")
    скачано: dict[str, bytes] = {}
    for имя in ФАЙЛЫ:
        try:
            б = скачать(база, имя)
        except Exception as е:
            print(f"  СКАЧАТЬ НЕ ВЫШЛО {имя}: {type(е).__name__} {str(е)[:100]}")
            print(f"  проверь, что {база}/{имя} открывается")
            return 1
        if len(б) < 500:
            print(f"  ПОДОЗРИТЕЛЬНО МАЛО {имя}: {len(б)} байт")
            return 1
        скачано[имя] = б
        print(f"  скачано {имя}: {len(б)} байт {hashlib.sha256(б).hexdigest()[:16]}")

    for имя in скачано:
        п = АПП / имя
        if п.exists():
            п.replace(п.with_name(п.name + f".bak_{метка}"))

    for имя, байты in скачано.items():
        п = АПП / имя
        п.write_bytes(байты)
        os.chmod(п, 0o644)
        сейчас = п.read_bytes()
        ок = hashlib.sha256(сейчас).hexdigest() == hashlib.sha256(байты).hexdigest()
        if not ок:
            ок = (hashlib.sha256(сейчас.replace(b"\r\n", b"\n")).hexdigest() ==
                  hashlib.sha256(байты.replace(b"\r\n", b"\n")).hexdigest())
        print(f"  записан {имя}: {'хеш сошёлся' if ок else 'ХЕШ НЕ СОШЁЛСЯ'}")
        if not ок:
            return 1

    ЛОГИ.mkdir(parents=True, exist_ok=True)
    for имя, (скрипт, период) in ТАЙМЕРЫ.items():
        Path(f"/etc/systemd/system/{имя}.service").write_text(служба(имя, скрипт), encoding="utf-8")
        Path(f"/etc/systemd/system/{имя}.timer").write_text(таймер(имя, период), encoding="utf-8")
        print(f"  таймер {имя}: каждые {период} → {скрипт}")

    subprocess.run(["chown", "-R", "deploy:deploy", str(АПП)], check=False)
    subprocess.run(["chown", "-R", "deploy:deploy", str(ЛОГИ)], check=False)
    subprocess.run(["systemctl", "daemon-reload"], check=False)
    for имя in ТАЙМЕРЫ:
        р = subprocess.run(["systemctl", "enable", "--now", f"{имя}.timer"],
                           capture_output=True, text=True)
        print(f"  enable {имя}.timer: код {р.returncode}")

    for сервис in ("hermes-api", "hermes-bot"):
        р = subprocess.run(["systemctl", "restart", сервис], capture_output=True, text=True)
        print(f"  restart {сервис}: код {р.returncode} {р.stderr.strip()[:60]}")

    time.sleep(6)
    провалов = 0
    for сервис in ("hermes-api", "hermes-bot"):
        р = subprocess.run(["systemctl", "is-active", сервис], capture_output=True, text=True)
        сост = р.stdout.strip()
        print(f"  {сервис}: {сост}")
        if сост != "active":
            провалов += 1
            ж = subprocess.run(["journalctl", "-u", сервис, "-n", "15", "--no-pager"],
                               capture_output=True, text=True)
            print("  --- последние строки журнала ---")
            print("\n".join("    " + с for с in ж.stdout.strip().splitlines()[-12:]))

    for путь in ("/api/stats", "/api/history", "/api/risk_test"):
        try:
            with urllib.request.urlopen("http://127.0.0.1:8091" + путь, timeout=90) as r:
                д = json.loads(r.read().decode())
            print(f"  {путь}: отвечает, ключей {len(д)}")
        except Exception as е:
            print(f"  {путь}: НЕ ОТВЕЧАЕТ — {type(е).__name__} {str(е)[:80]}")
            провалов += 1

    for имя in ТАЙМЕРЫ:
        р = subprocess.run(["systemctl", "is-active", f"{имя}.timer"], capture_output=True, text=True)
        сост = р.stdout.strip()
        print(f"  {имя}.timer: {сост}")
        if сост != "active":
            провалов += 1

    print("\nГОТОВО" if провалов == 0 else f"\nЕСТЬ ПРОБЛЕМЫ: {провалов}")
    return 0 if провалов == 0 else 1


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        адрес, порт = sys.argv[1], sys.argv[2]
        база = f"http://{адрес}:{порт}"
    else:
        база = PAGES
        if len(sys.argv) == 2:
            print(f"нужен и адрес, и порт (получено одно: {sys.argv[1]}), беру GitHub Pages")
    sys.exit(main(база))
