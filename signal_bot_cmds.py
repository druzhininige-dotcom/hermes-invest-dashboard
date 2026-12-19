#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""signal_bot_cmds.py — INV-053: команды бота для сопровождения сигналов.

Отдельный модуль, чтобы `бот_сигналов.py` не распухал: регистрация — одной
функцией `зарегистрировать(дп)`.

Команды:
- кнопка «⚡ Сигнал» → случайный тикер из топ-10 (ШАГ 5.1–5.2);
- /signal BTC → сигнал по конкретному тикеру (ШАГ 5.3);
- /stats, /history, /risk_test → статистика (ШАГ 7);
- /paper_summary → прогон рисков 1–30% (INV-053-paper);
- callback auto_yes/auto_no → «Принимаю»/«Пропускаю» (ШАГ 3.3).
"""
from __future__ import annotations

import random
import sys
from pathlib import Path

КОРЕНЬ = Path(__file__).resolve().parent.parent
if str(КОРЕНЬ) not in sys.path:
    sys.path.insert(0, str(КОРЕНЬ))

import follow_up as С  # noqa: E402
# INV-058: единый источник TP/SL
import геометрия

ПОМЕТКА = "БУМАГА/ИЗУЧИТЬ · без плеча · не сигнал"
ТОП_10 = list(С.ПУЛ)


def _суть_риска(ид: int | str) -> float:
    """Риск на сделку из настроек человека, дефолт 1% (INV-049)."""
    try:
        import подписчики
        return float(подписчики.настройки(ид).get("риск_на_сделку") or 0.01)
    except Exception:  # noqa: BLE001
        return 0.01


def _сценарий(тикер: str) -> dict | None:
    """Готовый сценарий по тикеру: крипта — ux_мира, акции — Т-Инвестиции."""
    тик = тикер.upper().strip()
    try:
        if тик in С.ПУЛ_КРИПТА:
            import ux_мира
            сц = ux_мира.сценарий_для_монеты(f"{тик}USDT")
            if not сц or not сц.get("вход"):
                return None
            return {"ticker": тик, "direction": сц["направление"],
                    "entry": сц["вход"], "tp": сц["TP"], "sl": сц["SL"],
                    "свечи": сц.get("свечи"), "обоснование": сц.get("обоснование"),
                    "контекст": {"rsi14": сц.get("rsi14"),
                                 "объём_к_медиане": сц.get("объём_к_медиане"),
                                 "тренд": сц.get("тренд")}}
        import тинькофф
        к = тинькофф.котировка(тик)
        цена = (к or {}).get("цена")
        if not цена:
            return None
        ряд = (к or {}).get("ряд") or []
        напр = "LONG" if len(ряд) < 2 or ряд[-1] >= ряд[0] else "SHORT"
        # INV-058: геометрия в одном месте (геометрия.py).
        tp, sl = геометрия.уровни(цена, напр)
        return {"ticker": тик, "direction": напр, "entry": цена, "tp": tp, "sl": sl,
                "обоснование": f"цена {цена}, {'рост' if напр == 'LONG' else 'падение'} за сутки"}
    except Exception:  # noqa: BLE001
        return None


def текст_сигнала_дня(сц: dict, риск: float, случайный: bool = True) -> str:
    """Формулировка ШАГ 5.2; для /signal BTC — та же, без «дня».

    Горизонт 1H–4H (просьба Егора 18.12.2026): сигнал построен по 1H-свечам,
    цель 4% / стоп 2% (геометрия.py). На 15-минутке такие цели не ловятся —
    поэтому в карточке прямо сказано, на каком таймфрейме его смотреть.
    """
    шапка = "🎲 Сигнал дня" if случайный else f"🎯 Сигнал по запросу: {сц['ticker']}"
    return (f"{шапка}: {сц['ticker']} {сц['direction']}, "
            f"вход ${сц['entry']:g}, TP ${сц['tp']:g}, SL ${сц['sl']:g}.\n"
            f"Риск {round(риск * 100, 1)}% депозита · горизонт 1H–4H "
            f"(свечи 1H, до TP/SL или 24 ч).\n"
            f"{сц.get('обоснование') or ''}\n{ПОМЕТКА}")


def текст_статистики_полный(ид: int | str) -> str:
    """Статистика по ЧИСТОЙ истории + отдельная строка про записи до фикса.

    INV-059: 1115 записей созданы при двух багах учёта (шорт не мог
    выиграть, дедуп не работал). Они убраны в signal_history_dirty.json.
    Считать по ним win rate нельзя, но и молчать о них нечестно — поэтому
    они идут отдельной строкой с пометкой «не для расчёта».
    """
    ст = С.статистика(telegram_id=ид)
    текст = f"📊 Статистика сигналов\n{С.текст_статистики(ст)}"
    try:
        св = С.сводка_чистых()
        if св["решённых"]:
            текст += (f"\n\nчистых: {св['решённых']} решённых "
                      f"(won {св['won']} / lost {св['lost']}), "
                      f"win rate {св['win_rate']}%")
        else:
            текст += "\n\nчистых решённых: 0 — набор начинается с нуля"
        пометка = С.строка_грязных()
        if пометка:
            текст += f"\n{пометка}"
    except Exception:
        pass
    return f"{текст}\n\n{ПОМЕТКА}"


def текст_риск_теста() -> str:
    """Результат бэктеста по уровням риска (ШАГ 7.3). Нет прогона — так и говорим."""
    п = КОРЕНЬ / "журнал" / "risk_test_results.json"
    if not п.exists():
        return ("Тест на разных рисках ещё не прогонялся. "
                "Запуск: python test_risk_levels.py — 30 дней × 9 уровней.")
    import json
    try:
        д = json.loads(п.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return "Файл теста рисков повреждён — прогони заново."
    строки = [f"Тест на разных рисках (за {д.get('дней', '?')} дней)\n"
              f"Риск | Win Rate | Средний R | Просадка | Итог $"]
    for р in д.get("результаты", []):
        строки.append(f"{р['риск']}% | {р['win_rate']}% | {р['средний_R']}R | "
                      f"{р['просадка']}% | ${р['итог']}")
    опт = д.get("оптимум")
    if опт:
        строки.append(f"\nОптимум: риск {опт}% — win rate {д['оптимум_винрейт']}%, "
                      f"просадка {д['оптимум_просадка']}%")
    строки.append("\nБумага. Реальные деньги — только после гейтов Этапа 4.")
    return "\n".join(строки)


def зарегистрировать(дп, бот_обёртка) -> None:
    """Регистрирует команды в диспетчере бота.

    бот_обёртка — функция (чат, текст, клавиатура=None) → отправка сообщения,
    чтобы этот модуль не зависел от aiogram напрямую.
    """
    from aiogram import F
    from aiogram.filters import Command
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

    @дп.message(Command("signal"))
    async def команда_signal(м):
        """/signal BTC — сигнал по конкретному тикеру (ШАГ 5.3)."""
        части = (м.text or "").split(maxsplit=1)
        if len(части) < 2:
            await м.answer("Укажи тикер: /signal BTC или /signal SBER")
            return
        сц = _сценарий(части[1])
        if not сц:
            await м.answer(f"По {части[1].upper()} сейчас нет готовой точки входа.")
            return
        риск = _суть_риска(м.chat.id)
        клав = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Взять сигнал",
                                 callback_data=f"take:{сц['ticker']}")]])
        await м.answer(текст_сигнала_дня(сц, риск, случайный=False),
                       reply_markup=клав)

    @дп.message(Command("stats"))
    async def команда_stats(м):
        await м.answer(текст_статистики_полный(м.chat.id))

    @дп.message(Command("history"))
    async def команда_history(м):
        тело = С.текст_истории(telegram_id=м.chat.id, лимит=10)
        await м.answer(f"{тело}\n\n{ПОМЕТКА}")

    @дп.message(Command("risk_test"))
    async def команда_risk_test(м):
        await м.answer(текст_риск_теста())

    @дп.message(Command("paper_summary"))
    async def команда_paper_summary(м):
        await м.answer(С.текст_сводки())

    # ── кнопка «⚡ Сигнал»: случайный тикер из топ-10 (ШАГ 5.1–5.2) ──
    async def сигнал_дня(чат: int) -> None:
        пул = list(ТОП_10)
        random.shuffle(пул)
        for тик in пул:
            сц = _сценарий(тик)
            if c := сц:
                риск = _суть_риска(чат)
                клав = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="✅ Взять сигнал",
                                         callback_data=f"take:{c['ticker']}")]])
                await бот_обёртка(чат, текст_сигнала_дня(c, риск), клав)
                return
        await бот_обёртка(чат, "Сейчас нет готовых точек входа ни по одному "
                               "инструменту из топ-10. Проверь позже.")

    # ── «✅ Взять сигнал»: запись в active_signals ──
    @дп.callback_query(F.data.startswith("take:"))
    async def кб_взять(к):
        тик = к.data.split(":", 1)[1]
        сц = _сценарий(тик)
        if not сц:
            await к.answer("Сценарий уже неактуален", show_alert=True)
            return
        риск = _суть_риска(к.message.chat.id)
        зап = С.новый_сигнал(к.message.chat.id, тик, сц["direction"],
                             сц["entry"], сц["tp"], сц["sl"], риск,
                             # реплай результата — на сообщение с сигналом
                             message_id=к.message.message_id,
                             контекст=сц.get("контекст"))
        await к.answer("Сигнал взят на follow_up")
        await к.message.answer(
            f"📌 Взял на follow_up: {зап['ticker']} {зап['direction']}\n"
            f"вход ${зап['entry']:g} · TP ${зап['tp']:g} · SL ${зап['sl']:g} · "
            f"риск {зап['risk%']}%\n"
            f"Горизонт 1H–4H. Сообщу, когда сработает TP/SL или истекут 24 часа.\n{ПОМЕТКА}")

    # ── авто-сигнал: «Принимаю» / «Пропускаю» (ШАГ 3.3) ──
    @дп.callback_query(F.data.startswith("auto_yes:"))
    async def кб_авто_да(к):
        код = к.data.split(":", 1)[1]
        зап = С.принять_авто(код)
        if not зап:
            await к.answer("Окно 10 минут истекло — сигнал не записан", show_alert=True)
            await к.message.edit_reply_markup(reply_markup=None)
            return
        await к.answer("Принято")
        await к.message.edit_reply_markup(reply_markup=None)
        await к.message.answer(
            f"📌 Взял на follow_up: {зап['ticker']} {зап['direction']}, "
            f"вход ${зап['entry']:g}, TP ${зап['tp']:g}, SL ${зап['sl']:g}.\n"
            f"Осталось авто-сигналов на сегодня: {С.осталось_авто(зап['telegram_id'])}.\n"
            f"{ПОМЕТКА}")

    @дп.callback_query(F.data.startswith("auto_no:"))
    async def кб_авто_нет(к):
        код = к.data.split(":", 1)[1]
        С.отклонить_авто(код)
        await к.answer("Пропущено")
        await к.message.edit_reply_markup(reply_markup=None)

    return сигнал_дня
