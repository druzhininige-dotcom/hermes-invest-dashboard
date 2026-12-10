"""fix_api.py — положить новый API на имя, которое реально запускает служба.

Читает ExecStart у hermes-api, вытаскивает имя файла (а не угадывает),
делает бэкап, копирует api_mini_app.py под это имя, перезапускает и проверяет.

Запуск (из любой папки):
    curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/fix_api.py -o /tmp/fix.py && python3 -X utf8 /tmp/fix.py
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

АПП = Path("/opt/hermes/app")
ИСТОЧНИК = АПП / "api_mini_app.py"
ПРОБЫ = ("/api/stats", "/api/history", "/api/risk_test")


def execstart() -> str:
    for каталог in ("/etc/systemd/system", "/lib/systemd/system", "/usr/lib/systemd/system"):
        п = Path(каталог) / "hermes-api.service"
        if п.exists():
            т = п.read_text(encoding="utf-8")
            for строка in т.splitlines():
                if строка.startswith("ExecStart="):
                    return строка.split("=", 1)[1].strip()
    р = subprocess.run(["systemctl", "cat", "hermes-api", "--no-pager"],
                       capture_output=True, text=True)
    for строка in р.stdout.splitlines():
        if строка.strip().startswith("ExecStart="):
            return строка.strip().split("=", 1)[1].strip()
    return ""


def имя_из_execstart(строка: str) -> str:
    """Достаёт имя .py из ExecStart — кириллица или латиница, без угадывания."""
    части = строка.split()
    for ч in части:
        if ч.endswith(".py"):
            return Path(ч).name
    return ""


def проба(путь: str) -> int | str:
    try:
        with urllib.request.urlopen("http://127.0.0.1:8091" + путь, timeout=30) as r:
            return r.status
    except Exception as е:  # noqa: BLE001
        код = getattr(е, "code", None)
        return код if код else type(е).__name__


def main() -> int:
    строка = execstart()
    if not строка:
        print("НЕ НАШЁЛ ExecStart у hermes-api")
        return 1
    имя = имя_из_execstart(строка)
    print(f"ExecStart: {строка}")
    print(f"служба запускает файл: {имя}")

    if not ИСТОЧНИК.exists():
        print(f"НЕТ {ИСТОЧНИК} — установщик не положил новый API")
        return 1

    цель = АПП / имя
    if цель.resolve() != ИСТОЧНИК.resolve():
        if цель.exists():
            бэкап = цель.with_name(цель.name + ".bak_" + time.strftime("%H%M%S"))
            shutil.copy2(цель, бэкап)
            print(f"бэкап старого: {бэкап.name}")
        shutil.copyfile(ИСТОЧНИК, цель)
        print(f"скопировано: api_mini_app.py → {имя}")
    else:
        print("служба уже запускает api_mini_app.py — копия не нужна")

    р = subprocess.run(["systemctl", "restart", "hermes-api"], capture_output=True, text=True)
    print(f"restart hermes-api: код {р.returncode} {р.stderr.strip()[:80]}")
    time.sleep(6)
    р = subprocess.run(["systemctl", "is-active", "hermes-api"], capture_output=True, text=True)
    сост = р.stdout.strip()
    print(f"hermes-api: {сост}")

    провалов = 0 if сост == "active" else 1
    for путь in ПРОБЫ:
        код = проба(путь)
        print(f"{путь}: {код}")
        if код != 200:
            провалов += 1

    if провалов:
        ж = subprocess.run(["journalctl", "-u", "hermes-api", "-n", "25", "--no-pager"],
                           capture_output=True, text=True)
        print("\n--- журнал hermes-api (последние строки) ---")
        print("\n".join("  " + с for с in ж.stdout.strip().splitlines()[-20:]))

    print("\nГОТОВО" if провалов == 0 else f"\nЕСТЬ ПРОБЛЕМЫ: {провалов}")
    return 0 if провалов == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
