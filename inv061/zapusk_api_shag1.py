# -*- coding: utf-8 -*-
"""запуск_api_шаг1.py — лончер API, дополненный маршрутом шага 1.

Замена строки ExecStart: вместо `api_мини_апп.py` запускается этот файл.
Сам замороженный API не правится: маршрут /api/signals/filter добавляется
в память при импорте.

Раскладка бывает разной:
  * сервер: все модули лежат ПЛОСКО в одной папке (/opt/hermes/app);
  * разработка: модули разнесены по _сервер/ и корню проекта.
Поэтому в sys.path кладём ОБЕ папки — ту, где лежит этот файл, и (если есть)
родительскую с подпапкой _сервер.
"""
from __future__ import annotations

import sys
from pathlib import Path

ЗДЕСЬ = Path(__file__).resolve().parent
# порядок важен: сначала своя папка (сервер), потом _сервер (разработка)
for _п in (ЗДЕСЬ, ЗДЕСЬ.parent / "_сервер", ЗДЕСЬ.parent):
    _с = str(_п)
    if _п.is_dir() and _с not in sys.path:
        sys.path.insert(0, _с)

import api_мини_апп as api  # noqa: E402
import фильтр_сигналов as фильтр  # noqa: E402

фильтр.дополнить_маршруты(api)
фильтр.дополнить_cors(api)

if __name__ == "__main__":
    raise SystemExit(api.главный(sys.argv[1:]))
