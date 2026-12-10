#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""follow_up.py — INV-053: активные сигналы, follow_up TP/SL, разбор ошибок.

Логика чистая (без aiogram, без прямого Telegram): бот и cron — тонкие обёртки,
тесты — без сети. Цена приходит снаружи параметром, поэтому всё проверяемо офлайн.

Файлы (каталог задаётся `данные()`):
- active_signals.json      — сигналы в работе;
- signal_history.json      — архив закрытых;
- failed_signals_analysis.json — разбор того, что не сработало;
- авто_лимиты.json         — счётчик авто-сигналов в сутки на пользователя.
"""
from __future__ import annotations

import json
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ─────────────────────────── конфигурация ───────────────────────────
# На VPS путь /opt/hermes/data; локально и в тестах — папка журнала проекта.
КАТАЛОГ_ПО_УМОЛЧАНИЮ = Path(__file__).resolve().parent / "журнал"
ЗАМОК = threading.Lock()

ЧАСОВ_ЖИЗНИ = 24          # сигнал живёт сутки, потом expired
МИНУТ_НА_ОТВЕТ = 10       # авто-сигнал ждёт «Принимаю» 10 минут
АВТО_В_СУТКИ = 3          # ≤3 авто-сигнала в день на пользователя

# Пул сканирования (шаг 3.1). Крипта — через биржи, акции — через Т-Инвестиции.
ПУЛ_КРИПТА = ["BTC", "ETH", "SOL", "XRP", "DOGE"]
ПУЛ_АКЦИИ = ["AAPL", "SBER", "GAZP", "LKOH", "NVDA"]
ПУЛ = ПУЛ_КРИПТА + ПУЛ_АКЦИИ

_STATUS = ("active", "won", "lost", "expired")


def данные(каталог: str | Path | None = None) -> Path:
    """Каталог данных: явный аргумент → HERMES_DATA → журнал рядом с модулем."""
    if каталог:
        п = Path(каталог)
    elif os.environ.get("HERMES_DATA"):
        п = Path(os.environ["HERMES_DATA"])
    else:
        п = КАТАЛОГ_ПО_УМОЛЧАНИЮ
    п.mkdir(parents=True, exist_ok=True)
    return п


def _файл(имя: str, каталог=None) -> Path:
    return данные(каталог) / имя


def _читать(имя: str, каталог=None) -> list:
    п = _файл(имя, каталог)
    if not п.exists():
        return []
    try:
        д = json.loads(п.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    return д if isinstance(д, list) else []


def _писать(имя: str, список: list, каталог=None) -> None:
    """Атомарная запись: временный файл + replace, чтобы cron не читал половину."""
    п = _файл(имя, каталог)
    with ЗАМОК:
        вр = п.with_suffix(п.suffix + ".tmp")
        вр.write_text(json.dumps(список, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(вр, п)


def сейчас() -> datetime:
    return datetime.now(timezone.utc)


def _исо(д: datetime) -> str:
    return д.strftime("%Y-%m-%dT%H:%M:%SZ")


def _разбор(с: str | None) -> datetime | None:
    if not с:
        return None
    try:
        return datetime.strptime(с, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


# ─────────────────────────── шаг 1: CRUD ───────────────────────────
def новый_сигнал(telegram_id: int | str, ticker: str, direction: str,
                 entry: float, tp: float, sl: float, риск: float = 0.01,
                 каталог=None, момент: datetime | None = None,
                 signal_id: str | None = None, контекст: dict | None = None) -> dict:
    """Создать сигнал и записать его в active_signals.json (шаг 1.2).

    direction — LONG/SHORT. Риск — доля депозита (0.01 = 1%).
    Повторный сигнал по тому же тикеру у того же человека не плодим: активный
    уже есть — возвращаем его.
    """
    напр = (direction or "").upper()
    if напр not in ("LONG", "SHORT"):
        raise ValueError(f"направление {direction!r}: допустимо LONG или SHORT")
    if not (entry and tp and sl) or min(entry, tp, sl) <= 0:
        raise ValueError("вход, TP и SL обязаны быть положительными числами")
    тик = ticker.upper().strip()
    for с in активные(каталог):
        if (с["telegram_id"] == str(telegram_id) and с["ticker"] == тик
                and с["status"] == "active"):
            return с
    момент = момент or сейчас()
    зап = {
        "signal_id": signal_id or uuid.uuid4().hex[:12],
        "telegram_id": str(telegram_id),
        "ticker": тик,
        "direction": напр,
        "entry": float(entry),
        "tp": float(tp),
        "sl": float(sl),
        "risk%": round(float(риск) * 100, 2),
        "created_at": _исо(момент),
        "status": "active",
        "closed_at": None,
        "closed_price": None,
        "result_R": None,
        # индикаторы в момент сигнала — без них разбор ошибки выдумывал бы причину
        "контекст": контекст or {},
    }
    записи = _читать("active_signals.json", каталог)
    записи.append(зап)
    _писать("active_signals.json", записи, каталог)
    return зап


def активные(каталог=None, telegram_id: int | str | None = None) -> list[dict]:
    записи = [с for с in _читать("active_signals.json", каталог)
              if с.get("status") == "active"]
    if telegram_id is not None:
        записи = [с for с in записи if с["telegram_id"] == str(telegram_id)]
    return записи


def все(каталог=None) -> list[dict]:
    return _читать("active_signals.json", каталог)


def найти(signal_id: str, каталог=None) -> dict | None:
    return next((с for с in все(каталог) if с["signal_id"] == signal_id), None)


def R_сигнала(с: dict, цена: float) -> float:
    """Прибыль в R: сколько рисков заработали/потеряли. ±1R = TP/SL.

    R = путь / риск_цены, где риск_цены = |вход − стоп|. Раньше здесь стоял
    |tp − вход|, из-за чего при TP=2×риска тейк давал 2R вместо 1R —
    и вся статистика была завышена вдвое. Источник правды — стоп.
    """
    риск_цена = abs(с["entry"] - с["sl"])
    if not риск_цена:
        return 0.0
    путь = цена - с["entry"] if с["direction"] == "LONG" else с["entry"] - цена
    return round(путь / риск_цена, 3)


def прибыль_проц(с: dict, цена: float) -> float:
    """Прибыль в % депозита: R × риск сделки."""
    return round(R_сигнала(с, цена) * (с.get("risk%") or 0.01), 3)


def закрыть(signal_id: str, статус: str, цена: float, каталог=None,
            момент: datetime | None = None) -> dict | None:
    """Перевести сигнал в won/lost/expired, записать цену и результат (шаг 1.3).

    Закрытый сигнал уезжает в signal_history.json (шаг 2.5) и стирается из
    active, чтобы cron не проверял его повторно.
    """
    if статус not in _STATUS:
        raise ValueError(f"статус {статус!r} вне {_STATUS}")
    if статус == "active":
        # «active» — не закрытие; вызывающему нужен исходник без изменений.
        return найти(signal_id, каталог)
    записи = _читать("active_signals.json", каталог)
    цель = next((с for с in записи if с["signal_id"] == signal_id), None)
    if not цель:
        return None
    момент = момент or сейчас()
    цель["status"] = статус
    цель["closed_at"] = _исо(момент)
    цель["closed_price"] = float(цена)
    цель["result_R"] = R_сигнала(цель, цена)
    _писать("active_signals.json",
            [с for с in записи if с["signal_id"] != signal_id], каталог)
    история = _читать("signal_history.json", каталог)
    история.append(цель)
    _писать("signal_history.json", история, каталог)
    return цель


def архив(каталог=None, telegram_id: int | str | None = None,
          лимит: int | None = None) -> list[dict]:
    """Закрытые сигналы, свежие сверху."""
    ист = _читать("signal_history.json", каталог)
    if telegram_id is not None:
        ист = [с for с in ист if с["telegram_id"] == str(telegram_id)]
    ист.sort(key=lambda с: с.get("closed_at") or "", reverse=True)
    return ист[:лимит] if лимит else ист


# ─────────────────────────── шаг 2: follow_up ───────────────────────────
def проверить(цена_по_тикеру: dict[str, float], каталог=None,
              момент: datetime | None = None) -> list[dict]:
    """Один проход cron: вернуть события по всем активным сигналам (шаг 2.1).

    Событие: {сигнал, статус: won|lost|expired|active, цена, текст}.
    Сигнал без цены пропускается — это не повод закрывать по ошибке.
    """
    момент = момент or сейчас()
    события = []
    актив = активные(каталог)
    # Снимок цен по тикерам — для разбора ошибки (шаг 4.1: «что было в момент сигнала»).
    for с in актив:
        цена = цена_по_тикеру.get(с["ticker"])
        if цена is None:
            continue
        статус = _статус_по_цене(с, цена)
        if статус is None:
            создан = _разбор(с["created_at"])
            if создан and момент - создан >= timedelta(hours=ЧАСОВ_ЖИЗНИ):
                статус = "expired"
        if статус is None:
            события.append({"сигнал": с, "статус": "active", "цена": цена,
                            "текст": None})
            continue
        закрытый = закрыть(с["signal_id"], статус, цена, каталог, момент)
        события.append({"сигнал": закрытый, "статус": статус, "цена": цена,
                        "текст": текст_события(закрытый, статус)})
    return события


def _статус_по_цене(с: dict, цена: float) -> str | None:
    """Дошёл до TP → won, до SL → lost, иначе None."""
    if с["direction"] == "LONG":
        if цена >= с["tp"]:
            return "won"
        if цена <= с["sl"]:
            return "lost"
    else:
        if цена <= с["tp"]:
            return "won"
        if цена >= с["sl"]:
            return "lost"
    return None


def текст_события(с: dict, статус: str) -> str:
    """Сообщения шага 2.2–2.4 ровно в формулировке задания."""
    знак = "+" if с["result_R"] >= 0 else ""
    if статус == "won":
        return (f"✅ Сигнал отработал! {с['ticker']} {с['direction']}, "
                f"прибыль {знак}{прибыль_проц(с, с['closed_price'])}% депозита "
                f"({знак}{с['result_R']}R).")
    if статус == "lost":
        return (f"❌ Сигнал не отработал. {с['ticker']} {с['direction']}, "
                f"убыток {прибыль_проц(с, с['closed_price'])}% депозита "
                f"({с['result_R']}R).")
    return (f"⏰ Сигнал истёк. {с['ticker']} {с['direction']} не дошёл до TP/SL "
            f"за {ЧАСОВ_ЖИЗНИ} часа.")


# ─────────────────────────── шаг 4: разбор ошибок ───────────────────────────
def разбор_ошибки(с: dict, контекст: dict | None = None,
                  каталог=None) -> dict:
    """Почему не сработало + что добавить в фильтр (шаг 4.1–4.2).

    Контекст — индикаторы в момент сигнала и после: rsi14, rsi_после,
    объём_к_медиане, тренд. Если контекста нет, честно пишем «данных нет»,
    а не выдумываем причину.
    """
    к = контекст or {}
    причины, рекомендации = [], []
    rsi = к.get("rsi14")
    rsi_п = к.get("rsi_после")
    объём = к.get("объём_к_медиане")
    тренд = (к.get("тренд") or "").lower()

    if с["direction"] == "LONG" and (rsi or 0) >= 70:
        причины.append(f"вход на перекупленности (RSI {rsi})")
        рекомендации.append("не входить в LONG при RSI ≥ 70")
    if с["direction"] == "SHORT" and (rsi or 100) <= 30:
        причины.append(f"вход на перепроданности (RSI {rsi})")
        рекомендации.append("не входить в SHORT при RSI ≤ 30")
    if rsi and rsi_п:
        разворот = (с["direction"] == "LONG" and rsi_п < rsi - 12) or \
                   (с["direction"] == "SHORT" and rsi_п > rsi + 12)
        if разворот:
            причины.append(f"разворот импульса (RSI {rsi} → {rsi_п})")
            рекомендации.append("закрывать сигнал при развороте RSI на 12 пунктов")
    if объём is not None and объём < 0.7:
        причины.append(f"низкий объём ({объём:.2f} к медиане)")
        рекомендации.append("требовать объём ≥ 0.7 медианы")
    if тренд and (("вниз" in тренд and с["direction"] == "LONG")
                  or ("вверх" in тренд and с["direction"] == "SHORT")):
        причины.append(f"вход против старшего тренда ({тренд})")
        рекомендации.append("брать только сигналы по старшему тренду")
    if с["status"] == "expired" and not причины:
        причины.append("цена топталась в диапазоне, ни TP ни SL не достигнуты")
        рекомендации.append(f"сократить срок жизни сигнала до "
                            f"{ЧАСОВ_ЖИЗНИ // 2} часов")
    if not причины:
        причины.append("причина не определена: индикаторы в момент сигнала не сохранены")
        рекомендации.append("сохранять RSI и объём при создании сигнала")

    зап = {
        "signal_id": с["signal_id"],
        "ticker": с["ticker"],
        "direction": с["direction"],
        "status": с["status"],
        "result_R": с.get("result_R"),
        "причины": причины,
        "рекомендации": рекомендации,
        "контекст": к,
        "проанализировано": _исо(сейчас()),
    }
    # один сигнал — одна запись: повторный разбор перезаписывает, а не дублирует
    журнал = [з for з in _читать("failed_signals_analysis.json", каталог)
              if з.get("signal_id") != с["signal_id"]]
    журнал.append(зап)
    _писать("failed_signals_analysis.json", журнал, каталог)
    return зап


def текст_разбора(р: dict) -> str:
    return (f"Разбор {р['ticker']} {р['direction']} ({р['result_R']}R):\n"
            f"Причина: {'; '.join(р['причины'])}.\n"
            f"Рекомендация: {'; '.join(р['рекомендации'])}.")


# ─────────────────────────── шаг 3: авто-сигналы ───────────────────────────
def _лимиты_файл(каталог=None) -> Path:
    return _файл("авто_лимиты.json", каталог)


def _лимиты(каталог=None) -> dict:
    п = _лимиты_файл(каталог)
    if not п.exists():
        return {}
    try:
        д = json.loads(п.read_text(encoding="utf-8"))
        return д if isinstance(д, dict) else {}
    except (json.JSONDecodeError, OSError):
        return {}


def _записать_лимиты(д: dict, каталог=None) -> None:
    п = _лимиты_файл(каталог)
    with ЗАМОК:
        вр = п.with_suffix(".tmp")
        вр.write_text(json.dumps(д, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(вр, п)


def осталось_авто(telegram_id: int | str, каталог=None,
                  момент: datetime | None = None) -> int:
    """Сколько авто-сигналов ещё можно отправить сегодня (шаг 3.5, ≤3/сутки)."""
    день = (момент or сейчас()).strftime("%Y-%m-%d")
    запись = _лимиты(каталог).get(str(telegram_id)) or {}
    отправлено = запись.get("отправлено", 0) if запись.get("день") == день else 0
    return max(0, АВТО_В_СУТКИ - отправлено)


def отметить_авто(telegram_id: int | str, каталог=None,
                  момент: datetime | None = None) -> int:
    """Списать один авто-сигнал из суточного лимита. Возвращает остаток."""
    момент = момент or сейчас()
    день = момент.strftime("%Y-%m-%d")
    д = _лимиты(каталог)
    запись = д.get(str(telegram_id)) or {}
    отправлено = запись.get("отправлено", 0) if запись.get("день") == день else 0
    д[str(telegram_id)] = {"день": день, "отправлено": отправлено + 1}
    _записать_лимиты(д, каталог)
    return max(0, АВТО_В_СУТКИ - отправлено - 1)


def ожидающие(каталог=None, момент: datetime | None = None) -> list[dict]:
    """Авто-сигналы, ждущие «Принимаю», у которых вышло окно 10 минут (шаг 3.4)."""
    момент = момент or сейчас()
    п = _файл("авто_ожидание.json", каталог)
    if not п.exists():
        return []
    try:
        ожид = json.loads(п.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []
    протухшие = []
    for зап in ожид if isinstance(ожид, list) else []:
        отправлен = _разбор(зап.get("отправлен"))
        if отправлен and момент - отправлен >= timedelta(minutes=МИНУТ_НА_ОТВЕТ):
            протухшие.append(зап)
    return протухшие


def предложить(telegram_id: int | str, сценарий: dict, каталог=None,
               момент: datetime | None = None) -> dict | None:
    """Положить авто-сигнал в ожидание подтверждения (шаг 3.2–3.4).

    Возвращает запись или None, если суточный лимит исчерпан.
    Сигнал НЕ попадает в active, пока человек не нажал «Принимаю».
    """
    if осталось_авто(telegram_id, каталог, момент) <= 0:
        return None
    момент = момент or сейчас()
    зап = {
        "код": uuid.uuid4().hex[:10],
        "telegram_id": str(telegram_id),
        "ticker": сценарий["ticker"].upper(),
        "direction": (сценарий.get("direction") or "").upper(),
        "entry": float(сценарий["entry"]),
        "tp": float(сценарий["tp"]),
        "sl": float(сценарий["sl"]),
        "риск": float(сценарий.get("риск", 0.01)),
        "контекст": сценарий.get("контекст") or {},
        "отправлен": _исо(момент),
    }
    п = _файл("авто_ожидание.json", каталог)
    ожид = []
    if п.exists():
        try:
            ожид = json.loads(п.read_text(encoding="utf-8")) or []
        except (json.JSONDecodeError, OSError):
            ожид = []
    ожид.append(зап)
    _писать("авто_ожидание.json", ожид, каталог)
    return зап


def принять_авто(код: str, каталог=None, момент: datetime | None = None) -> dict | None:
    """«Принимаю» → сигнал записывается в active и тратит лимит."""
    п = _файл("авто_ожидание.json", каталог)
    ожид = []
    if п.exists():
        try:
            ожид = json.loads(п.read_text(encoding="utf-8")) or []
        except (json.JSONDecodeError, OSError):
            ожид = []
    зап = next((з for з in ожид if з["код"] == код), None)
    if not зап:
        return None
    момент = момент or сейчас()
    if момент - _разбор(зап["отправлен"]) >= timedelta(minutes=МИНУТ_НА_ОТВЕТ):
        _писать("авто_ожидание.json", [з for з in ожид if з["код"] != код], каталог)
        return None
    _писать("авто_ожидание.json", [з for з in ожид if з["код"] != код], каталог)
    отметить_авто(зап["telegram_id"], каталог, момент)
    return новый_сигнал(зап["telegram_id"], зап["ticker"], зап["direction"],
                        зап["entry"], зап["tp"], зап["sl"], зап["риск"],
                        каталог, момент, контекст=зап.get("контекст"))


def отклонить_авто(код: str, каталог=None) -> bool:
    """«Пропускаю» → сигнал не записывается, лимит не тратится."""
    п = _файл("авто_ожидание.json", каталог)
    if not п.exists():
        return False
    try:
        ожид = json.loads(п.read_text(encoding="utf-8")) or []
    except (json.JSONDecodeError, OSError):
        return False
    было = len(ожид)
    осталось = [з for з in ожид if з["код"] != код]
    _писать("авто_ожидание.json", осталось, каталог)
    return len(осталось) != было


def текст_авто(сц: dict) -> str:
    return (f"🔥 Новый сигнал! {сц['ticker'].upper()} {сц['direction'].upper()}, "
            f"вход ${сц['entry']:g}, TP ${сц['tp']:g}, SL ${сц['sl']:g}. "
            f"Риск {round(float(сц.get('риск', 0.01)) * 100, 1)}%.\n"
            f"Подтверди за {МИНУТ_НА_ОТВЕТ} минут, иначе сигнал не запишется.")


# ─────────────────────────── шаг 7: статистика ───────────────────────────
def статистика(каталог=None, telegram_id: int | str | None = None) -> dict:
    """Свод по закрытым сигналам: win rate, средний R, серии, крайние сделки."""
    ист = архив(каталог, telegram_id)
    окна = [с for с in ист if с["status"] == "won"]
    провалы = [с for с in ист if с["status"] == "lost"]
    истёкшие = [с for с in ист if с["status"] == "expired"]
    решённые = len(окна) + len(провалы)   # expired в win rate не считаем
    р_значения = [с["result_R"] for с in ист if с.get("result_R") is not None]
    лучшая = max(ист, key=lambda с: с.get("result_R") or 0, default=None)
    худшая = min(ист, key=lambda с: с.get("result_R") or 0, default=None)

    серия_побед = серия_поражений = тек_побед = тек_пор = 0
    for с in sorted(ист, key=lambda с: с.get("closed_at") or ""):
        if с["status"] == "won":
            тек_побед += 1
            тек_пор = 0
        elif с["status"] == "lost":
            тек_пор += 1
            тек_побед = 0
        серия_побед = max(серия_побед, тек_побед)
        серия_поражений = max(серия_поражений, тек_пор)

    return {
        "всего": len(ист),
        "закрыто_решённых": решённые,
        "выиграно": len(окна),
        "проиграно": len(провалы),
        "истекло": len(истёкшие),
        "win_rate": round(len(окна) / решённые * 100, 1) if решённые else None,
        "средний_R": round(sum(р_значения) / len(р_значения), 3) if р_значения else None,
        "сумма_R": round(sum(р_значения), 3) if р_значения else None,
        "лучшая": лучшая,
        "худшая": худшая,
        "серия_побед": серия_побед,
        "серия_поражений": серия_поражений,
    }


def текст_статистики(ст: dict) -> str:
    if not ст["всего"]:
        return ("Статистика пуста: ни один сигнал ещё не закрыт. "
                "Цифры появятся после первых результатов — выдумывать не буду.")
    винрейт = f"{ст['win_rate']}%" if ст["win_rate"] is not None else "нет решённых"
    средний = f"{ст['средний_R']}R" if ст["средний_R"] is not None else "—"
    строки = [
        f"Всего сигналов: {ст['всего']} (выиграно {ст['выиграно']}, "
        f"проиграно {ст['проиграно']}, истекло {ст['истекло']})",
        f"Win rate: {винрейт} · средний R: {средний}",
        f"Лучшая / худшая: {_сделка(ст['лучшая'])} / {_сделка(ст['худшая'])}",
        f"Серия побед / поражений: {ст['серия_побед']} / {ст['серия_поражений']}",
    ]
    return "\n".join(строки)


def _сделка(с: dict | None) -> str:
    if not с:
        return "—"
    return f"{с['ticker']} {с['result_R']:+}R"


def текст_истории(каталог=None, telegram_id: int | str | None = None,
                  лимит: int = 10) -> str:
    ист = архив(каталог, telegram_id, лимит)
    if not ист:
        return "История пуста: закрытых сигналов пока нет."
    метки = {"won": "✅", "lost": "❌", "expired": "⏰"}
    строки = [f"{метки.get(с['status'], '·')} {с['closed_at'][:10]} "
              f"{с['ticker']} {с['direction']} {с['result_R']:+}R" for с in ист]
    return "Последние сигналы:\n" + "\n".join(строки)
