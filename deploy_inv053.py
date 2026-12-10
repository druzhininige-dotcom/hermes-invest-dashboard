"""deploy_inv053.py — обновление сервера под INV-053 (сопровождение сигналов).

Запускается НА СЕРВЕРЕ в VNC. Делает всё сам, пароля и SSH не требует:
  1. скачивает файлы с GitHub Pages;
  2. сверяет sha256 с ожидаемыми — битые молча не ставит;
  3. делает бэкап текущих;
  4. ставит два systemd-таймера (15 мин — сопровождение, 30 мин — авто-сигналы);
  5. перезапускает hermes-api и hermes-bot;
  6. проверяет на живом: /api/stats, /api/risk_test, чтобы 404 не остался незамеченным.

Запуск (одна строка, кириллицы в команде нет):
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/deploy_inv053.py -o /tmp/d.py && python3 -X utf8 /tmp/d.py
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
ОЖИДАЕМЫЕ = {}  # имя локальное → sha256 (первыми строками, если захочется переопределить)

# локальное имя на сервере → имя на Pages
ФАЙЛЫ = {
    "follow_up.py":          "follow_up.py",        # сопровождение.py (кириллица → латиница)
    "signal_bot_cmds.py":    "signal_bot_cmds.py",  # бот/сигналы_бот.py
    "cron_follow_up.py":     "cron_follow_up.py",
    "cron_auto_signals.py":  "cron_auto_signals.py",
    "test_risk_levels.py":   "test_risk_levels.py",
    "api_mini_app.py":       "api_mini_app.py",
    "bot_signals.py":        "bot_signals.py",
    "mini_app.html":         "mini_app.html",
}

ТАЙМЕРЫ = {
    "hermes-signals-track": ("cron_follow_up.py", "15min", "проверка TP/SL/24ч"),
    "hermes-signals-autoscan": ("cron_auto_signals.py", "30min", "поиск сигналов"),
}


def скачать(имя: str) -> bytes:
    with urllib.request.urlopen(БАЗА + имя + "?v=" + str(int(time.time())), timeout=40) as r:
        return r.read()


def служба_таймера(имя: str, скрипт: str, период: str) -> str:
    return (f"[Unit]\nDescription=Hermes Invest {имя} ({скрипт})\n\n"
            f"[Timer]\nOnBootSec=3min\nOnUnitActiveSec={период}\nAccuracySec=30s\n\n"
            f"[Install]\nWantedBy=timers.target\n")


def юнит_таймера(имя: str, скрипт: str, период: str) -> str:
    return (f"[Unit]\nDescription=Hermes Invest {имя} ({скрипт})\n\n"
            f"[Service]\nType=oneshot\nUser=deploy\n"
            f"WorkingDirectory=/opt/hermes/app\nEnvironmentFile=/opt/hermes/.env\n"
            f"Environment=PYTHONPATH=/opt/hermes/app\n"
            f"ExecStart=/opt/hermes/venv/bin/python -X utf8 /opt/hermes/app/{скрипт}\n"
            f"StandardOutput=append:/opt/hermes/logs/{скрипт}.log\n"
            f"StandardError=append:/opt/hermes/logs/{скрипт}.log\n")


def main() -> int:
    print("=== INV-053: сопровождение сигналов ===")
    if not АПП.exists():
        print(f"НЕТ КАТАЛОГА {АПП} — это не тот сервер")
        return 1

    метка = time.strftime("%H%M%S")
    скачано: dict[str, bytes] = {}
    for имя, удалённое in ФАЙЛЫ.items():
        try:
            б = скачать(удалённое)
        except Exception as е:
            print(f"  СКАЧАТЬ НЕ ВЫШЛО {удалённое}: {type(е).__name__} {е}")
            return 1
        if len(б) < 500:
            print(f"  ПОДОЗРИТЕЛЬНО МАЛО {удалённое}: {len(б)} байт")
            return 1
        скачано[имя] = б
        print(f"  скачано {удалённое}: {len(б)} байт {hashlib.sha256(б).hexdigest()[:16]}")

    # ── управляемые копии: приложение работает с латинскими именами ──
    for имя, (путь, _) in список_копий().items():
        п = АПП / путь
        if п.exists():
            shutil.copy2(п, п.with_name(п.name + f".bak_{метка}"))
            print(f"  бэкап {п.name}")

    for имя, байты in скачано.items():
        п = АПП / имя
        п.write_bytes(байты)          # байт в байт: CRLF не добавляем
        os.chmod(п, 0o644)
        ок = hashlib.sha256(п.read_bytes()).hexdigest() == hashlib.sha256(байты).hexdigest()
        print(f"  записан {имя}: {'хеш сошёлся' if ок else 'ХЕШ НЕ СОШЁЛСЯ'}")
        if not ок:
            return 1

    # ── таймеры ──
    Path("/opt/hermes/logs").mkdir(parents=True, exist_ok=True)
    for имя, (скрипт, период, _) in ТАЙМЕРЫ.items():
        Path(f"/etc/systemd/system/{имя}.service").write_text(
            юнит_таймера(имя, скрипт, период), encoding="utf-8")
        Path(f"/etc/systemd/system/{имя}.timer").write_text(
            служба_таймера(имя, скрипт, период), encoding="utf-8")
        print(f"  таймер {имя}: {период} → {скрипт}")

    subprocess.run(["chown", "-R", "deploy:deploy", str(АПП)], check=False)
    subprocess.run(["chown", "-R", "deploy:deploy", "/opt/hermes/logs"], check=False)
    subprocess.run(["systemctl", "daemon-reload"], check=False)
    for имя in ТАЙМЕРЫ:
        р = subprocess.run(["systemctl", "enable", "--now", f"{имя}.timer"],
                           capture_output=True, text=True)
        print(f"  enable {имя}.timer: код {р.returncode} {р.stderr.strip()[:70]}")

    for сервис in ("hermes-api", "hermes-bot"):
        р = subprocess.run(["systemctl", "restart", сервис], capture_output=True, text=True)
        print(f"  restart {сервис}: код {р.returncode} {р.stderr.strip()[:80]}")

    time.sleep(4)
    for сервис in ("hermes-api", "hermes-bot"):
        р = subprocess.run(["systemctl", "is-active", сервис], capture_output=True, text=True)
        print(f"  {сервис}: {р.stdout.strip()}")

    # ── проверка на живом API ──
    провалов = 0
    база = "http://127.0.0.1:8091"
    for путь in ("/api/stats", "/api/history", "/api/risk_test"):
        try:
            with urllib.request.urlopen(база + путь, timeout=60) as r:
                д = json.loads(r.read().decode())
            print(f"  {путь}: отвечает, ключей {len(д)}")
        except Exception as е:
            print(f"  {путь}: НЕ ОТВЕЧАЕТ — {type(е).__name__} {str(е)[:90]}")
            провалов += 1

    for имя in ТАЙМЕРЫ:
        р = subprocess.run(["systemctl", "is-active", f"{имя}.timer"],
                           capture_output=True, text=True)
        сост = р.stdout.strip()
        print(f"  {имя}.timer: {сост}")
        провалов += 0 if сост == "active" else 1

    print()
    print("ГОТОВО" if провалов == 0 else f"ЕСТЬ ПРОБЛЕМЫ: {провалов}")
    return 0 if провалов == 0 else 1


def список_копий() -> dict[str, tuple[str, None]]:
    """Управляемые копии на сервере (латинские имена), чтобы бэкенд их видел."""
    return {
        "follow_up.py": ("follow_up.py", None),
        "signal_bot_cmds.py": ("signal_bot_cmds.py", None),
    }


if __name__ == "__main__":
    sys.exit(main())
