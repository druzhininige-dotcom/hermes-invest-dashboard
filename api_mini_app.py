#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""api_мини_апп.py — INV-038: JSON-API для настоящего Telegram WebApp.

Данные отдаются из тех же модулей, что и бот (биржи = Bybit, тинькофф = Т-Инвестиции).
Рамка БУМАГА/ИЗУЧИТЬ прошита в каждый ответ.

Запуск: python api_мини_апп.py [--порт 8091] [--время 900]
Снаружи публикуется туннелем (см. поднять_туннель.py), не локальной ссылкой.
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

import биржи
import визуал

КОРЕНЬ = Path(__file__).resolve().parent
ВЛ = ZoneInfo("Asia/Vladivostok")
ПОМЕТКА = "БУМАГА/ИЗУЧИТЬ · без плеча · не сигнал"

КРИПТА = ("BTC", "ETH", "SOL", "XRP", "DOGE", "ADA", "ZEC")
АКЦИИ = ("SBER", "GAZP", "LKOH", "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA")

_КЭШ: dict[str, tuple[float, object]] = {}
_ЗАМОК = threading.Lock()


def _кэш(ключ: str, фабрика, ttl: float = 30.0):
    сейчас = time.monotonic()
    with _ЗАМОК:
        запись = _КЭШ.get(ключ)
        if запись and сейчас - запись[0] < ttl:
            return запись[1]
    знач = фабрика()
    with _ЗАМОК:
        _КЭШ[ключ] = (сейчас, знач)
    return знач


def _тикер(монета: str) -> dict:
    символ = f"{монета}USDT"
    т = биржи.тикер_24ч(символ)
    ряд = биржи.свечи_24ч(символ)
    return {"тикер": монета, "вид": "крипта", "цена": т["цена"],
            "объём": т["объём_usd"], "изм": т["изменение_%"], "ряд": ряд}


def _акция(тикер: str) -> dict:
    try:
        import тинькофф
        к = тинькофф.котировка(тикер)
    except Exception:
        к = {"цена": None, "изменение_%": None, "ряд": []}
    return {"тикер": тикер, "вид": "акция", "цена": к["цена"], "объём": None,
            "изм": к["изменение_%"], "ряд": к["ряд"]}


def рынок() -> dict:
    строки: list[dict] = []
    задачи = [("крипта", м, _тикер) for м in КРИПТА] + [("акция", т, _акция) for т in АКЦИИ]
    # Параллельно: 17 последовательных запросов к Bybit/Тинькофф дают >20 сек.
    with ThreadPoolExecutor(max_workers=12) as пул:
        будущие = [(вид, тикер, пул.submit(фn, тикер)) for вид, тикер, фn in задачи]
        for вид, тикер, буд in будущие:
            try:
                строки.append(буд.result(timeout=20))
            except Exception as е:  # noqa: BLE001
                строки.append({"тикер": тикер, "вид": вид, "цена": None, "объём": None,
                               "изм": None, "ряд": [], "ошибка": str(е)[:60]})
    return {"обновлено": datetime.now(ВЛ).strftime("%d.%m.%Y %H:%M:%S"),
            "пояс": "Asia/Vladivostok (UTC+10)", "пометка": ПОМЕТКА, "строки": строки}


def rsi(ряд: list[float], период: int = 14) -> float | None:
    if len(ряд) < период + 1:
        return None
    выигрыши = проигрыши = 0.0
    for а, б in zip(ряд[-период - 1:-1], ряд[-период:]):
        д = б - а
        выигрыши += max(д, 0.0)
        проигрыши += max(-д, 0.0)
    if проигрыши == 0:
        return 100.0
    rs = выигрыши / проигрыши
    return round(100 - 100 / (1 + rs), 1)


def перспективные(параметры: dict | None = None) -> dict:
    """INV-050-mega2: фильтр зависит от выбранного риска.

    Раньше функция не принимала риск и отдавала один и тот же список при 2% и
    при 30% — это баг, а не задумка: при высоком риске пользователь ищет
    волатильные инструменты, при низком — устойчивые.

    Правило отбора (чем выше риск, тем шире допуск):
      риск ≤ 3%  — только ликвидные (объём > $100 млн), спокойные (|изм| < 8%)
      риск ≤ 15% — ликвидные, движение 3–15%
      риск > 15% — допускается объём от $20 млн, движение от 5%
    """
    параметры = параметры or {}
    try:
        проц = float(параметры.get("риск") or параметры.get("процент") or 1)
    except (TypeError, ValueError):
        проц = 1.0

    if проц <= 3:
        порог_объёма, порог_движ, макс_движ, метка = 100_000_000, None, 8.0, "спокойные и ликвидные"
    elif проц <= 15:
        порог_объёма, порог_движ, макс_движ, метка = 100_000_000, 3.0, 15.0, "умеренно активные"
    else:
        порог_объёма, порог_движ, макс_движ, метка = 20_000_000, 5.0, None, "волатильные"

    р = рынок()
    отобрано = []
    for с in р["строки"]:
        об = с.get("объём")
        изм = с.get("изм")
        ряд = с.get("ряд") or []
        индекс = rsi(ряд)
        медиана = sorted(ряд)[len(ряд) // 2] if ряд else None
        модуль = abs(изм) if изм is not None else None

        # Цена обязана быть: инструмент без данных не показываем ни при каком риске.
        if модуль is None:
            continue

        if порог_движ is None:
            # низкий риск: интересен спокойный ликвидный инструмент с любым
            # сигналом (RSI или объём), но без резких движений
            движ = False
            спокойно = модуль < макс_движ
        else:
            движ = модуль >= порог_движ
            спокойно = (макс_движ is None) or (модуль <= макс_движ)

        объём_аном = (медиана and с.get("объём") and индекс is not None and
                      len(ряд) > 4 and max(ряд) > 2 * медиана)
        перегрев = индекс is not None and (индекс < 30 or индекс > 70)
        ликвидн = об is None or об > порог_объёма

        критерии = [д for д, ф in (("движение", движ), ("RSI", перегрев),
                                  ("аномальный объём", bool(объём_аном))) if ф]
        if ликвидн and спокойно and критерии:
            отобрано.append({**с, "rsi": индекс, "почему": ", ".join(критерии)})

    отобрано.sort(key=lambda с: abs(с.get("изм") or 0), reverse=True)
    отобрано = _с_доверием(отобрано)
    return {"обновлено": р["обновлено"], "пометка": ПОМЕТКА,
            "риск": проц, "профиль": метка,
            "пояснение": f"Фильтр под риск {проц:g}% ({метка}), не сигнал",
            "строки": отобрано[:12]}


def _с_доверием(строки: list[dict]) -> list[dict]:
    """INV-051 шаг 11.2: доверие к анализу + раскладка по факторам.

    Считает отдельный модуль доверие.py. Если его нет — список отдаётся без
    доверия, а не падает: фильтр важнее украшения.
    """
    try:
        import доверие
    except ImportError:
        return строки
    итог = []
    for с in строки:
        try:
            д = доверие.confidence(с)
            итог.append({**с, "доверие": д["балл"], "доверие_метка": д["метка"],
                         "доверие_значок": д["значок"],
                         "доверие_раскладка": д["раскладка"],
                         "доверие_строка": д["строка"]})
        except Exception:  # noqa: BLE001 — украшение не должно ломать фильтр
            итог.append(с)
    return итог


def свечи(монета: str, tf: str = "1H") -> dict:
    """INV-047: ряд под выбранный таймфрейм. Пустой ряд — честно, без подмены."""
    tf = tf if tf in биржи.ТАЙМФРЕЙМЫ else "1H"
    монета = (монета or "BTC").upper()
    if монета in АКЦИИ:
        return {"тикер": монета, "tf": tf, "ряд": [], "пометка": ПОМЕТКА,
                "акция": True,
                "ошибка": "График для акций не строится — только цена в Т-Инвестициях"}
    ряд = биржи.свечи(f"{монета}USDT", tf)
    ответ = {"тикер": монета, "tf": tf, "ряд": ряд, "пометка": ПОМЕТКА, "точек": len(ряд)}
    if not ряд:
        ответ["ошибка"] = НЕДОСТАТОЧНО.format(tf=tf)
    return ответ


def профиль(user: dict | None = None) -> dict:
    user = user or {}
    имя = (user.get("first_name") or "гость").strip()
    return {"имя": имя, "uid": user.get("id"),
            "тариф": "Trial · 7 дней", "баллы": 0,
            "пояс": "Asia/Vladivostok (UTC+10)",
            "время": datetime.now(ВЛ).strftime("%d.%m.%Y %H:%M"),
            "статистика": {"сделок": 0, "winrate": None, "pnl": None, "invited": 0},
            "пометка": "Статистика виртуальная (БУМАГА-режим). Реальные сделки не ведутся.",
            "рамка": ПОМЕТКА}


def карта(монета: str = "BTC") -> dict:
    т = биржи.тикер_24ч(f"{монета}USDT")
    цена = т["цена"] or 0
    уровни = []
    for плечо in (20, 50, 100):
        уровни.append({"плечо": плечо, "лонг": round(цена * (1 - 0.8 / плечо), 2),
                       "шорт": round(цена * (1 + 0.8 / плечо), 2)})
    return {"тикер": монета, "цена": цена, "уровни": уровни,
            "пометка": "Карта ликвидаций — аналитика рынка (чужие позиции с плечом). "
                       "У вас без плеча. Не сигнал."}


АКЦИИ = ("SBER", "AAPL", "MSFT", "NVDA", "TSLA", "GAZP", "LKOH", "YNDX")
НЕДОСТАТОЧНО = ("Недостаточно данных для {tf}, попробуйте 1h")


def _акция_сигнал(монета: str, tf: str) -> dict:
    """INV-047 ШАГ 3 / INV-048: акции не дают сигналов — объясняем честно, с ценой.

    Аналитика по акциям идёт через Т-Инвестиции (только просмотр). Торгового
    сигнала нет, потому что стратегия проверена только на крипте Bybit/Binance.

    Имя отличается от `_акция(тикер)` намеренно: в INV-047 обе функции назывались
    `_акция`, вторая затирала первую, и `рынок()` падал с TypeError на всех
    акциях — на фронте это выглядело как «Н/Д» при живом токене.
    """
    цена, изменение, ряд = None, None, []
    try:
        import тинькофф
        к = тинькофф.котировка(монета)
        цена = к.get("цена")
        изменение = к.get("изменение_%")
        ряд = к.get("ряд") or []   # уже пришёл в котировке — второй запрос не нужен
    except Exception:  # noqa: BLE001 — цена акции не обязательна для ответа
        цена = None
    return {
        "тикер": монета, "tf": tf, "цена": цена, "изменение_24ч": изменение,
        "акция": True, "сигнал_есть": False, "тренд": None, "rsi": None,
        "вход": None, "sl": None, "tp": None, "надпись": "Акция",
        "пометка": ПОМЕТКА, "live": False,
        # INV-051: доверие считаем по часовому ряду, а не молчим — задача
        # требует блок на карточках AAPL/SBER/NVDA. Торгового сигнала по
        # акциям по-прежнему нет, метка в блоке это повторяет.
        "доверие": _доверие_акции(ряд, изменение),
        "почему_live": ("Сигнал доступен только для крипты (Bybit/Binance). "
                        "Для акций — только цена и аналитика из Т-Инвестиций."),
    }


def _доверие_акции(ряд: list, изменение: float | None) -> dict | None:
    """Доверие по акции: объёма нет — фактор честно нейтрален, не выдуман."""
    try:
        import доверие as д
    except ImportError:
        return None
    if not ряд and изменение is None:
        return None
    try:
        return д.confidence({"ряд": ряд or [], "объём": None, "изм": изменение})
    except Exception:  # noqa: BLE001
        return None


def сигнал(монета: str = "BTC", tf: str = "1H") -> dict:
    """INV-047: сигнал по выбранному таймфрейму; для акций — честное объяснение."""
    tf = tf if tf in биржи.ТАЙМФРЕЙМЫ else "1H"
    монета = (монета or "BTC").upper()
    if монета in АКЦИИ:
        return _акция_сигнал(монета, tf)

    символ = f"{монета}USDT"
    т = биржи.тикер_24ч(символ)
    ряд = биржи.свечи(символ, tf)
    цена = т.get("цена") or (ряд[-1] if ряд else None)

    # Нет цены и нет свечей — честно говорим «данных нет», не рисуем нули.
    if not цена:
        return {"тикер": монета, "tf": tf, "цена": None, "тренд": None, "rsi": None,
                "вход": None, "sl": None, "tp": None, "надпись": "Нет данных",
                "акция": False, "сигнал_есть": False, "пометка": ПОМЕТКА,
                "live": False, "ошибка": НЕДОСТАТОЧНО.format(tf=tf),
                "почему_live": "источник цен не ответил — повторите позже"}

    if len(ряд) < 3:
        return {"тикер": монета, "tf": tf, "цена": цена, "тренд": None,
                "rsi": rsi(ряд) if ряд else None, "вход": None, "sl": None, "tp": None,
                "надпись": "Мало данных", "акция": False, "сигнал_есть": False,
                "пометка": ПОМЕТКА, "live": False,
                "ошибка": НЕДОСТАТОЧНО.format(tf=tf),
                "почему_live": f"свечей {len(ряд)} — ряд короче 3, тренд не считается"}

    тренд = "вверх" if ряд[-1] > ряд[0] else "вниз"
    индекс = rsi(ряд)
    # SL/TP от реальной цены: R:R 1:2 (стоп 2%, цель 4%) — как в риск-политике.
    вход = цена
    if тренд == "вверх":
        сл = round(вход * 0.98, 6)
        тп = round(вход * 1.04, 6)
    else:
        сл = round(вход * 1.02, 6)
        тп = round(вход * 0.96, 6)
    return {"тикер": монета, "tf": tf, "цена": цена, "тренд": тренд, "rsi": индекс,
            "вход": вход, "sl": сл, "tp": тп, "акция": False, "сигнал_есть": True,
            "направление": "Лонг" if тренд == "вверх" else "Шорт",
            "пометка": ПОМЕТКА, "надпись": "Лонг" if тренд == "вверх" else "Шорт",
            "свечей": len(ряд), "доверие": _доверие(ряд, т.get("объём_usd"), цена),
            "live": False, "почему_live": "live-замок 0<50 — реальных сигналов нет"}


def _доверие(ряд: list, объём: float | None, цена: float | None) -> dict | None:
    """INV-051 шаг 1.4: доверие берём из расчёта, а не хардкодим в фронте.

    None вместо исключения: карточка обязана открыться, даже если модуль
    доверия сломан — сигнал важнее украшения.
    """
    try:
        import доверие as д
    except ImportError:
        return None
    try:
        изм = (ряд[-1] - ряд[0]) / ряд[0] * 100 if ряд and ряд[0] else None
        return д.confidence({"ряд": ряд, "объём": объём, "изм": изм, "цена": цена})
    except Exception:  # noqa: BLE001
        return None


# Пути — только ASCII: кириллица ломается в туннелях и в WebApp.
def _диагностика() -> dict:
    """Почему акции без цены: виден ли токен и что отвечает Т-Инвестиции.
    Значение токена не печатается — только факт наличия и длина."""
    ответ: dict = {"сервис": "hermes-invest-api"}
    try:
        import os
        import тинькофф
        токен = тинькофф._env().get("TINKOFF_TOKEN", "")
        ответ["токен_есть"] = bool(токен)
        ответ["токен_длина"] = len(токен)
        ответ["окружение"] = bool(os.environ.get("TINKOFF_TOKEN"))
        if not токен:
            ответ["вывод"] = "TINKOFF_TOKEN не задан в окружении Render"
            return ответ
        ответ["ca_файл"] = тинькофф._ca()
        ответ["ca_есть"] = bool(тинькофф._ca())
        и = тинькофф.найти("SBER")
        ответ["тикер_найден"] = bool(и)
        ответ["класс"] = (и or {}).get("classCode")
        ответ["цена"] = тинькофф.цена(и["uid"]) if и else None
        ответ["вывод"] = "всё работает" if ответ["цена"] else "токен есть, но цена пустая"
    except Exception as е:  # noqa: BLE001
        ответ["ошибка"] = f"{type(е).__name__}: {str(е)[:200]}"
        ответ["вывод"] = "исключение при чтении Т-Инвестиций"
    return ответ


# ───────────────── INV-041: watchlist и анализ рентабельности ─────────────────
def _польз(параметры: dict) -> str:
    """Кто спрашивает: id из Telegram (initDataUnsafe) или «гость» в браузере."""
    return (параметры.get("пользователь") or параметры.get("user")
            or параметры.get("ид") or "гость")[:32]


def подсказки_тикеров(параметры: dict) -> dict:
    """INV-050 ШАГ 3.2: поиск тикера по всей вселенной, а не по базовому пулу.

    Крипта — полный список spot-пар Bybit (600+), акции — FindInstrument
    Т-Инвестиций по подстроке. Совпадения с начала строки идут первыми.
    """
    запрос = (параметры.get("q") or параметры.get("тикер") or "").strip().upper()[:20]
    if not запрос:
        return {"запрос": "", "крипта": [], "акции": [], "всего": 0}

    крипта = []
    try:
        import биржи
        подходящие = [п for п in биржи.все_пары() if запрос in п]
        подходящие.sort(key=lambda п: (п != запрос, not п.startswith(запрос), len(п), п))
        крипта = [{"тикер": п, "источник": "Bybit", "рынок": "крипта"}
                  for п in подходящие[:12]]
    except Exception:  # noqa: BLE001 — нет сети: акции всё равно попробуем
        pass

    акции = []
    try:
        import тинькофф
        акции = тинькофф.подсказки(запрос, 8)
    except Exception:  # noqa: BLE001
        pass

    return {"запрос": запрос, "крипта": крипта, "акции": акции,
            "всего": len(крипта) + len(акции)}


def проверить_инструмент(параметры: dict) -> dict:
    import watchlist
    return watchlist.проверить(параметры.get("тикер") or параметры.get("ticker") or "")


def мой_список(параметры: dict) -> dict:
    import watchlist
    return {"список": watchlist.список(_польз(параметры)),
            "лимит": watchlist.ЛИМИТ,
            "снимок_на_диске": Path(watchlist.снимок_путь()).exists(),
            "пометка": watchlist.ПОМЕТКА}


def добавить_инструмент(параметры: dict) -> dict:
    import watchlist
    итог = watchlist.добавить(_польз(параметры),
                              параметры.get("тикер") or параметры.get("ticker") or "")
    if итог.get("ок") and итог.get("причина") != "уже в списке":
        итог["проверка"] = watchlist.проверить(итог.get("тикер", ""))
    elif итог.get("причина") == "уже в списке":
        итог["проверка"] = watchlist.проверить(итог.get("тикер", ""))
    итог["пометка"] = watchlist.ПОМЕТКА
    return итог


def удалить_инструмент(параметры: dict) -> dict:
    import watchlist
    итог = watchlist.удалить(_польз(параметры),
                             параметры.get("тикер") or параметры.get("ticker") or "")
    итог["пометка"] = watchlist.ПОМЕТКА
    return итог


def анализ_инструмента(параметры: dict) -> dict:
    import watchlist
    return watchlist.анализ(параметры.get("тикер") or параметры.get("ticker") or "")


def анализ_списка(параметры: dict) -> dict:
    import watchlist
    return watchlist.анализ_списка(_польз(параметры))


def экспорт_списка(параметры: dict) -> dict:
    """Текст для копирования + готовый xlsx на диске."""
    import watchlist
    кто = _польз(параметры)
    данные = watchlist.анализ_списка(кто)
    строки = ["тикер;источник;цена;изм24ч_%;R:R;Expectancy_R;Winrate_%;MaxDD_R;Вердикт"]
    for к in данные["карточки"]:
        строки.append(";".join(str(к.get(поле) if к.get(поле) is not None else "") for поле in
                               ("тикер", "источник", "цена", "изм", "rr", "expectancy_r",
                                "winrate_%", "max_dd_r", "вердикт")))
    данные["csv"] = "\n".join(строки)
    файл = _xlsx_списка(данные["карточки"])
    данные["xlsx"] = f"/api/export.xlsx?пользователь={кое(кто)}"
    данные["файл"] = str(файл) if файл else None
    return данные


def _xlsx_списка(карточки: list[dict]) -> Path | None:
    """Книга с числами-константами: ожидаемые значения, без формул."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
    except ImportError:
        return None

    папка = КОРЕНЬ / "журнал" / "экспорт" / datetime.now(ВЛ).strftime("%Y-%m-%d")
    папка.mkdir(parents=True, exist_ok=True)
    файл = папка / f"watchlist_{datetime.now(ВЛ):%H%M%S}.xlsx"

    кн = Workbook()
    лст = кн.active
    лст.title = "Watchlist"
    шапка = ["Тикер", "Источник", "Цена", "Изм. 24ч, %", "R:R",
             "Expectancy, R", "Winrate, %", "MaxDD, R", "Сделок", "Вердикт"]
    лст.append(шапка)
    for я in лст[1]:
        я.font = Font(bold=True)
        я.fill = PatternFill("solid", fgColor="E8E8E8")
        я.alignment = Alignment(horizontal="center", wrap_text=True)
    for к in карточки:
        лст.append([к.get("тикер"), к.get("источник"), к.get("цена"), к.get("изм"),
                    к.get("rr"), к.get("expectancy_r"), к.get("winrate_%"),
                    к.get("max_dd_r"), к.get("сделок"), к.get("вердикт")])
        for столбец in ("C", "F"):
            лст[f"{столбец}{лст.max_row}"].number_format = "# ##0.00"
    for столбец, ширина in zip("ABCDEFGHIJ", (10, 16, 12, 12, 8, 13, 11, 10, 8, 22)):
        лст.column_dimensions[столбец].width = ширина
    лст.append([])
    лст.append(["БУМАГА/ИЗУЧИТЬ · без плеча · это аналитика, не сигнал"])
    лст.append(["Expectancy и Winrate — на истории 90 дней, не гарантия будущего"])
    кн.save(файл)
    return файл


def кое(значение: str) -> str:
    return urllib.parse.quote(str(значение), safe="")


def риск_состояние(параметры: dict) -> dict:
    """INV-042: текущий риск, зона, математика, согласие с офертой."""
    import риск
    return риск.состояние(_польз(параметры))


def риск_математика(параметры: dict) -> dict:
    """INV-042: живой пересчёт при движении ползунка, без записи в файл."""
    import риск
    try:
        проц = float(параметры.get("процент") or параметры.get("p") or 3)
    except (TypeError, ValueError):
        проц = 3.0
    м = риск.математика(проц)
    return {"процент": м["процент"], "зона": м["зона"],
            "предупреждение": м["предупреждение"], "математика": м,
            "оферта_нужна": м["процент"] > риск.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ}


def риск_оферта(параметры: dict) -> dict:
    """INV-042: текст оферты для выбранного процента."""
    import риск
    try:
        проц = float(параметры.get("процент") or параметры.get("p") or 30)
    except (TypeError, ValueError):
        проц = 30.0
    м = риск.математика(проц)
    return {"процент": м["процент"], "текст": риск.текст_оферты(проц),
            "зона": м["зона"], "потеря_серия_проц": м["серия_потеря_проц"],
            "потеря_серия_деньги": м["серия_потеря_деньги"]}


def риск_принять(параметры: dict) -> dict:
    """INV-042: «Принимаю» → сохранить риск + риск_accepted в subscribers.json."""
    import риск
    ид = _польз(параметры)
    try:
        проц = float(параметры.get("процент") or параметры.get("p") or риск.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ)
    except (TypeError, ValueError):
        проц = float(риск.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ)
    зап = риск.отметить_согласие(ид, проц)
    return {"принято": True, "процент": зап.get("риск_на_сделку", 0) * 100,
            "risk_accepted": зап.get("risk_accepted"),
            "risk_accepted_date": зап.get("risk_accepted_date"),
            "пометка": "Оферта принята. Ответственность за решения — на вас."}


def риск_отменить(параметры: dict) -> dict:
    """INV-042: «Отмена» → риск возвращается к 3%, согласие снимается."""
    import риск
    зап = риск.вернуть_к_рекомендации(_польз(параметры))
    return {"отменено": True, "процент": зап.get("риск_на_сделку", 0) * 100,
            "risk_accepted": зап.get("risk_accepted"),
            "пометка": f"Риск возвращён к {риск.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ}%."}


def отчёт_уровень(параметры: dict) -> dict:
    """INV-048 ШАГ 3: «Новичок» / «Профи» — глубина отчёта.

    Сервер мини-аппа принимает только GET (do_GET, без do_POST), поэтому
    и чтение, и запись идут параметрами в query:
      GET /api/report/level?пользователь=гость
      GET /api/report/level?пользователь=гость&уровень=профи
    """
    import подписчики
    ид = _польз(параметры)
    запрос = (параметры.get("уровень") or параметры.get("level") or "").strip()
    if запрос:
        итог = подписчики.уровень_отчёта(ид, запрос)
        итог["сохранено"] = итог["уровень"] == запрос.strip().lower()
        return итог
    return подписчики.уровень_отчёта(ид)


def риск_сохранить(параметры: dict) -> dict:
    """INV-042: установить риск. Выше 3% без согласия — вернуть «нужна оферта».

    Контракт: {сохранено, оферта_нужна, процент} — фронт по `оферта_нужна`
    открывает модалку. При отказе запись НЕ делается, риск остаётся прежним.
    """
    import риск
    ид = _польз(параметры)
    try:
        проц = float(параметры.get("процент") or параметры.get("p") or 3)
    except (TypeError, ValueError):
        проц = 3.0
    if риск.нужна_оферта(ид, проц):
        return {"сохранено": False, "оферта_нужна": True, "процент": проц,
                "зона": риск.зона(проц), "risk_accepted": False,
                "пометка": "Сначала примите оферту — риск пока не изменён."}
    зап = риск.обновить_настройки(ид, процент=проц)
    итог = риск.состояние(ид)
    return {"сохранено": True, "процент": итог["процент"], "зона": итог["зона"],
            "математика": итог["математика"], "risk_accepted": итог["risk_accepted"],
            "оферта_нужна": False, "запись": зап}


def риск_монте_карло(параметры: dict) -> dict:
    """INV-042: кривые «депозит после N сделок» для графика."""
    import риск
    try:
        проц = float(параметры.get("процент") or параметры.get("p") or 3)
    except (TypeError, ValueError):
        проц = 3.0
    return риск.монте_карло(проц)


def риск_счётчик() -> dict:
    """INV-042 ШАГ 5.2: сколько клиентов приняли оферту — данные для решения через месяц."""
    import риск
    return риск.счётчик_превышений()


def отчёт_доверия(параметры: dict | None = None) -> dict:
    """Шаг 12.4: /trust — насколько верить анализу, по калибровке, а не по обещанию."""
    try:
        import доверие
    except ImportError:
        return {"ошибка": "модуль доверия.py не найден", "пометка": ПОМЕТКА}
    в = доверие.вердикт()
    return {"уровень": в["уровень"], "калибровка": в["калибровка"],
            "текст": в["текст"], "пометка": ПОМЕТКА,
            "версия_логики": в["версия_логики"]}


def отчёт_аудита(параметры: dict | None = None) -> dict:
    """Шаг 13.4: корреляция фактор → результат и предложения по весам."""
    try:
        import доверие
    except ImportError:
        return {"ошибка": "модуль доверия.py не найден", "пометка": ПОМЕТКА}
    а = доверие.самоаудит()
    return {**а, "пометка": ПОМЕТКА,
            "текст": ("; ".join(п["текст"] for п in а["предложения"])
                      or "слабых звеньев не найдено")}


def маршруты_с_параметрами() -> dict:
    return {
        "/api/risk/state": риск_состояние,
        "/api/risk/math": риск_математика,
        "/api/risk/offer": риск_оферта,
        "/api/risk/accept": риск_принять,
        "/api/risk/cancel": риск_отменить,
        "/api/risk/save": риск_сохранить,
        "/api/risk/monte": риск_монте_карло,
        "/api/report/level": отчёт_уровень,
        "/api/check": проверить_инструмент,
        "/api/tickers": подсказки_тикеров,
        "/api/watchlist": мой_список,
        "/api/watchlist/add": добавить_инструмент,
        "/api/watchlist/remove": удалить_инструмент,
        "/api/watchlist/clear": lambda п: (__import__("watchlist").очистить(_польз(п)),
                                           {"список": [], "пометка": ПОМЕТКА})[1],
        "/api/watchlist/save": lambda п: {"сохранён": __import__("watchlist").сохранить(),
                                          "снимок": __import__("watchlist").снимок_путь()},
        "/api/analysis": анализ_инструмента,
        "/api/analysis/list": анализ_списка,
        "/api/export": экспорт_списка,
        "/api/trust": отчёт_доверия,
        "/api/audit": отчёт_аудита,
    }


# INV-053 ШАГ 7: маршруты статистики сопровождения (обрабатываются отдельно)
СИГНАЛЬНЫЕ_МАРШРУТЫ = ("/api/stats", "/api/history", "/api/risk_test")

МАРШРУТЫ = {
    "/api/market": рынок,
    "/api/promising": перспективные,
    "/api/liqmap": карта,
    "/api/profile": профиль,
    "/api/signal": сигнал,
    "/api/candles": свечи,
    "/api/health": lambda: {"ок": True, "время": datetime.now(ВЛ).isoformat()},
    "/api/risk/counter": риск_счётчик,
    "/api/diag": _диагностика,
}


class Обработчик(BaseHTTPRequestHandler):
    server_version = "HermesInvest/1.0"

    def log_message(self, формат, *арг):  # тише в логах
        pass

    def _json(self, данные, код: int = 200) -> None:
        тело = json.dumps(данные, ensure_ascii=False).encode()
        self.send_response(код)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        # CORS ставится в end_headers() подкласса — один раз, чтобы не было
        # двух заголовков Access-Control-Allow-Origin в ответе.
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(тело)))
        self.end_headers()
        self.wfile.write(тело)

    def _отдать_xlsx(self, параметры: dict) -> None:
        """Скачивание книги watchlist. Пустой список — честная ошибка, не пустой файл."""
        import watchlist
        данные = watchlist.анализ_списка(_польз(параметры))
        if not данные["карточки"]:
            self._json({"ошибка": "список пуст — нечего экспортировать"}, 400)
            return
        файл = _xlsx_списка(данные["карточки"])
        if not файл or not файл.exists():
            self._json({"ошибка": "не удалось собрать книгу (openpyxl недоступен)"}, 500)
            return
        тело = файл.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",
                         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        self.send_header("Content-Disposition",
                         f'attachment; filename="watchlist_{файл.stem[-6:]}.xlsx"')
        self.send_header("Content-Length", str(len(тело)))
        self.end_headers()
        self.wfile.write(тело)

    def do_GET(self):  # noqa: N802
        разбор = urllib.parse.urlparse(self.path)
        путь = urllib.parse.unquote(разбор.path).rstrip("/").lower() or "/"
        параметры = dict(urllib.parse.parse_qsl(разбор.query))
        if путь == "/api/export.xlsx":
            self._отдать_xlsx(параметры)
            return
        if "oferta" in путь or "оферта" in путь:
            # INV-043: полный текст оферты для скачивания из мини-аппа.
            # Расширение не зависит от регистра; имя файла ищется в папке «оферта».
            имя_файла = urllib.parse.unquote(разбор.path).lstrip("/").rsplit("/", 1)[-1]
            расширение = ".docx" if имя_файла.lower().endswith(".docx") else ".md"
            файл = КОРЕНЬ / "оферта" / f"оферта_hermes_invest{расширение}"
            if not файл.exists():
                self._json({"ошибка": "оферта не собрана", "искали": str(файл)}, 404)
                return
            тело = файл.read_bytes()
            тип = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                   if расширение == ".docx" else "text/markdown; charset=utf-8")
            self.send_response(200)
            self.send_header("Content-Type", тип)
            self.send_header("Content-Disposition",
                             f'attachment; filename="oferta_hermes_invest{расширение}"')
            self.send_header("Content-Length", str(len(тело)))
            self.end_headers()
            self.wfile.write(тело)
            return
        if путь == "/":
            файл = КОРЕНЬ / "дашборд" / "mini_app.html"
            if not файл.exists():
                self._json({"ошибка": "mini_app.html не собран"}, 404)
                return
            тело = файл.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(тело)))
            self.end_headers()
            self.wfile.write(тело)
            return
        # INV-053: статистика сигналов — не в МАРШРУТЫ (считается из файлов), но
        # обязана пройти белый список, иначе 404 ещё до обработки.
        if путь not in МАРШРУТЫ and путь not in СИГНАЛЬНЫЕ_МАРШРУТЫ:
            с_параметрами = маршруты_с_параметрами()
            if путь not in с_параметрами:
                self._json({"ошибка": "нет такого адреса", "путь": путь}, 404)
                return
            try:
                self._json(с_параметрами[путь](параметры))
            except Exception as е:  # noqa: BLE001
                self._json({"ошибка": str(е)[:200]}, 500)
            return
        try:
            if путь == "/api/market":
                данные = _кэш(путь, МАРШРУТЫ[путь], ttl=45)
            elif путь == "/api/promising":
                # Ключ кэша обязан включать риск: иначе ответ для 2% уедет
                # пользователю с риском 30% — список не изменится никогда.
                try:
                    _риск = float(параметры.get("риск") or параметры.get("процент") or 1)
                except (TypeError, ValueError):
                    _риск = 1.0
                данные = _кэш(f"{путь}:{_риск:g}",
                              lambda р=_риск: перспективные({"риск": р}), ttl=45)
            elif путь == "/api/candles":
                тикер = параметры.get("тикер", "BTC").upper()
                tf = параметры.get("tf", "1H")
                данные = _кэш(f"{путь}:{тикер}:{tf}",
                              lambda: свечи(тикер, tf), ttl=30)
            elif путь in ("/api/signal", "/api/liqmap"):
                монета = параметры.get("тикер", "BTC").upper()
                tf = параметры.get("tf", "1H")
                ключ = f"{путь}:{монета}:{tf}"
                данные = _кэш(ключ, lambda: (сигнал(монета, tf)
                                             if путь == "/api/signal"
                                             else карта(монета)), ttl=30)
            elif путь in СИГНАЛЬНЫЕ_МАРШРУТЫ:
                # INV-053 ШАГ 7: статистика сопровождения сигналов.
                # Кэш 20 с — данные меняются редко, но и не должны быть стухшими.
                данные = _кэш(путь, lambda р=путь: _сигнальная_статистика(р), ttl=20)
            else:
                данные = _кэш(путь, МАРШРУТЫ[путь], ttl=15)
            self._json(данные)
        except Exception as е:  # noqa: BLE001
            self._json({"ошибка": str(е)[:200]}, 500)


def _сигнальная_статистика(путь: str) -> dict:
    """INV-053 ШАГ 7: /api/stats, /api/history, /api/risk_test для вкладки мини-аппа.

    Числа берутся из archive/history риск-теста, а не считаются на фронте —
    фронт не должен уметь «нарисовать» винрейт, которого нет.
    """
    import follow_up
    if путь == "/api/stats":
        ст = follow_up.статистика()
        return {"статистика": ст, "текст": follow_up.текст_статистики(ст),
                "пометка": "БУМАГА/ИЗУЧИТЬ · без плеча · не сигнал"}
    if путь == "/api/history":
        записи = follow_up.архив(лимит=10)
        return {"сигналы": записи, "текст": follow_up.текст_истории(лимит=10)}
    # /api/risk_test
    файл = КОРЕНЬ / "журнал" / "risk_test_results.json"
    if not файл.exists():
        return {"есть": False, "результаты": [],
                "текст": "Тест на разных рисках ещё не прогонялся."}
    import json as _json
    try:
        д = _json.loads(файл.read_text(encoding="utf-8"))
    except (_json.JSONDecodeError, OSError):
        return {"есть": False, "результаты": [], "текст": "Файл теста повреждён."}
    д["есть"] = True
    return д


def главный(argv: list[str]) -> int:
    ап = argparse.ArgumentParser()
    ап.add_argument("--порт", type=int, default=8091)
    ап.add_argument("--хост", default="127.0.0.1",
                    help="адрес прослушивания; на VPS за nginx — 127.0.0.1")
    арг = ап.parse_args(argv)
    сервер = ThreadingHTTPServer((арг.хост, арг.порт), Обработчик)
    print(f"API мини-аппа: http://{арг.хост}:{арг.порт}/  "
          f"(маршрутов: {len(МАРШРУТЫ) + 2})", flush=True)
    try:
        сервер.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(главный(sys.argv[1:]))
