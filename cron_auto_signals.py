#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cron_auto_signals.py — INV-053 ШАГ 3: поиск сигналов и предложение в 10 минут.

Запуск каждые 30 минут (systemd timer `hermes-signals-autoscan`):
    python -X utf8 cron_auto_signals.py

Что делает:
1. сканирует пул (BTC, ETH, SOL, XRP, DOGE, AAPL, SBER, GAZP, LKOH, NVDA);
2. годные сценарии отправляет с кнопками «Принимаю» / «Пропускаю»;
3. не нажал за 10 минут — сигнал не записывается (чистит `ожидающие`);
4. лимит ≤3 авто-сигнала в сутки на пользователя.

Сигнал попадает в active ТОЛЬКО по кнопке «Принимаю».
"""
from __future__ import annotations

import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

КОРЕНЬ = Path(__file__).resolve().parent
sys.path.insert(0, str(КОРЕНЬ))
sys.path.insert(0, str(КОРЕНЬ / "бот"))

import follow_up as С  # noqa: E402

ЖУРНАЛ = КОРЕНЬ / "журнал"
ЛОГ = ЖУРНАЛ / "cron_auto_signals.log"

# Кому предлагаем: владелец и все, у кого открыт trial/pro. Сейчас — владелец.
ПОЛУЧАТЕЛИ = [522298953]


def отметить_лог(строка: str) -> None:
    ЖУРНАЛ.mkdir(parents=True, exist_ok=True)
    отметка = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with ЛОГ.open("a", encoding="utf-8") as ф:
        ф.write(f"{отметка} {строка}\n")


def лучший_сценарий(тикер: str) -> dict | None:
    """Сценарий по тикеру: крипта — ux_мира, акции — через Т-Инвестиции + движок."""
    try:
        if тикер in С.ПУЛ_КРИПТА:
            import ux_мира
            сц = ux_мира.сценарий_для_монеты(f"{тикер}USDT")
            if not сц or not сц.get("вход"):
                return None
            # ux_мира отдаёт TP/SL заглавными, движок ждёт строчные
            return {"ticker": тикер, "direction": сц.get("направление"),
                    "entry": сц.get("вход"), "tp": сц.get("TP"),
                    "sl": сц.get("SL"), "контекст": контекст_сценария(сц)}
        # акция: цена из Т-Инвестиций, уровни ±3% / ±1.5% от входа
        import тинькофф
        к = тинькофф.котировка(тикер)
        цена = (к or {}).get("цена")
        if not цена:
            return None
        ряд = (к or {}).get("ряд") or []
        напр = "LONG" if len(ряд) < 2 or ряд[-1] >= ряд[0] else "SHORT"
        if напр == "LONG":
            return {"ticker": тикер, "direction": "LONG", "entry": цена,
                    "tp": round(цена * 1.03, 2), "sl": round(цена * 0.985, 2)}
        return {"ticker": тикер, "direction": "SHORT", "entry": цена,
                "tp": round(цена * 0.97, 2), "sl": round(цена * 1.015, 2)}
    except Exception as е:  # noqa: BLE001
        отметить_лог(f"сценарий {тикер}: {type(е).__name__}")
        return None


def контекст_сценария(сц: dict) -> dict:
    """Индикаторы в момент сигнала — их сохраняем, чтобы разбор ошибки был по факту."""
    return {"rsi14": сц.get("rsi14"), "объём_к_медиане": сц.get("объём_к_медиане"),
            "тренд": сц.get("тренд"), "macd_гист": сц.get("macd_гист")}


def найти_сигнал(уже_предложены: set[str]) -> dict | None:
    """Первый годный сценарий из пула, которого ещё нет в работе и в ожидании."""
    for тикер in С.ПУЛ:
        if тикер in уже_предложены:
            continue
        сц = лучший_сценарий(тикер)
        if not сц:
            continue
        try:
            сц["риск"] = 0.01
            # сухая проверка валидности без записи
            if not (сц["entry"] and сц["tp"] and сц["sl"]):
                continue
        except KeyError:
            continue
        return сц
    return None


def кнопки_авто(код: str):
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Принимаю", callback_data=f"auto_yes:{код}"),
        InlineKeyboardButton(text="❌ Пропускаю", callback_data=f"auto_no:{код}"),
    ]])


def отправить(кому: int, текст: str, код: str) -> bool:
    try:
        from aiogram import Bot
        from бот_сигналов import токен
    except Exception as е:  # noqa: BLE001
        отметить_лог(f"бот недоступен: {type(е).__name__}")
        return False

    удача = False

    async def _шлём() -> None:
        nonlocal удача
        бот = Bot(token=токен())
        try:
            await бот.send_message(кому, текст, reply_markup=кнопки_авто(код))
            удача = True
        except Exception as е:  # noqa: BLE001
            отметить_лог(f"send {кому}: {type(е).__name__} {str(е)[:80]}")
        finally:
            await бот.session.close()

    asyncio.run(_шлём())
    return удача


def прогон() -> dict:
    отправлено = []
    # 1) истёкшие окна 10 минут — снять из ожидания, сигнал не пишется
    for зап in С.ожидающие():
        С.отклонить_авто(зап["код"])
        отметить_лог(f"окно 10 мин истекло: {зап['ticker']} не записан")

    в_работе = {с["ticker"] for с in С.активные()}
    for кому in ПОЛУЧАТЕЛИ:
        if С.осталось_авто(кому) <= 0:
            отметить_лог(f"{кому}: лимит 3 авто-сигнала на сутки исчерпан")
            continue
        сц = найти_сигнал(в_работе)
        if not сц:
            отметить_лог(f"{кому}: годных сценариев нет")
            continue
        зап = С.предложить(кому, сц)
        if not зап:
            continue
        if отправить(кому, С.текст_авто(сц), зап["код"]):
            в_работе.add(сц["ticker"])
            отправлено.append({"кому": кому, "ticker": сц["ticker"],
                               "direction": сц["direction"]})
            отметить_лог(f"{кому}: предложен {сц['ticker']} {сц['direction']}")
        else:
            С.отклонить_авто(зап["код"])

    итог = {"предложено": len(отправлено), "детали": отправлено}
    отметить_лог(f"итог: предложено {итог['предложено']}")
    return итог


def main() -> int:
    print(json.dumps(прогон(), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
