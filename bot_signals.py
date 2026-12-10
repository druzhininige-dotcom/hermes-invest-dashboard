#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""бот_сигналов.py — INV-027 этап 2: Telegram-бот «Hermes Invest Signals».

Режим: СИГНАЛ-ТОЛЬКО, ручное исполнение. Bybit — СТРОГО read-only.
Источники: аналитика.py (Bybit REST public, FRED, AlphaVantage, yfinance, RSS).
Движок: сигналы.py (guard + gates) — до открытия гейта в тексте нет слов
КУПИТЬ/ПРОДАТЬ, все сценарии помечены [БУМАГА/ИЗУЧИТЬ].

Формат отчёта (ТЗ Задача 3, с поправкой владельца «1 ДА»):
  1) простыми словами 2–3 предложения;
  2) метрики: RSI/MACD/объём/фандинг/VIX/поддержка-сопротивление;
  3) блок сигналов: 🟢 СЦЕНАРИЙ [БУМАГА/ИЗУЧИТЬ]: актив | Вход | SL | TP | RR | Обоснование;
  4) дисклеймер «Торгуешь сам на своих ключах — отвечаешь сам. Это не финсовет»;
  5) ссылка на dashboard.

Риск (вшито жёстко): 1% на сделку, 3% портфель, максимум 3 позиции, без плеча.
LIVE запрещён до Этапа 4 (Expectancy_R>0 на 50–100 бумажных сделках).

Планировщик: digest 09:00/13:00/17:00/20:00 МСК; алерты каждые 15 минут.
Алерты: критический risk-off (VIX>40) шлётся всегда; funding-аномалия — только
в окне 10:00–21:00 МСК. Дисбаланс стакана отдельным сообщением НЕ шлётся
(INV-031) — только строкой «Стакан: дисбаланс …» в дайджесте.

Запуск:
  env -u PYTHONPATH бот/.venv/Scripts/python.exe -X utf8 бот/бот_сигналов.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

if TYPE_CHECKING:  # INV-048: pyflakes F821 на строковых аннотациях кнопок
    from aiogram.types import InlineKeyboardMarkup

КОРЕНЬ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(КОРЕНЬ))

import аналитика  # noqa: E402
import биржи  # noqa: E402
import карточка_сигнала  # noqa: E402
import подписчики  # noqa: E402
import сигналы  # noqa: E402
import ux_мира  # noqa: E402
import визуал  # noqa: E402  (INV-035-v2: sparkline, TZ UTC+10, переключатели)
import тинькофф  # noqa: E402  (INV-037: акции read-only + песочница)

МСК = ZoneInfo("Europe/Moscow")

# INV-038/INV-039: настоящее Telegram WebApp. Адрес — GitHub Pages (постоянный HTTPS);
# меняется одной переменной окружения без правки кода.
АДРЕС_МИНИ_АППА = os.environ.get(
    "MINI_APP_URL",
    "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/mini_app.html").strip()

# INV-050: техподдержка. @Dexi9221 — личный аккаунт (проверено 10.12.2026:
# страница t.me отдаёт «Send Message», кнопки «Start Bot» нет), поэтому
# ссылка ведёт прямо в переписку, а не на /start бота.
ССЫЛКА_ПОДДЕРЖКИ = "https://t.me/Dexi9221"
ПОДДЕРЖКА_ПОДПИСЬ = "🆘 Техподдержка"

# Платёжные/торговые проверки — не нужны.
ВЛАДИВОСТОК = ZoneInfo("Asia/Vladivostok")
ЧАТ_ВЛАДЕЛЬЦА = 522298953
ГРУППА = -5503668698  # «Крипта ИИ»
ДАШБОРД = "https://druzhininige-dotcom.github.io/hermes-invest-dashboard/"
ОКНО_РАБОТЫ = (10, 21)  # МСК, для алертов вне графика
РАСПИСАНИЕ = [(9, 0), (13, 0), (17, 0), (20, 0)]  # МСК
ЛИМИТ_ТГ = 3500

WATCHLIST = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]  # крипто; акции: IBM
АКЦИИ = ["IBM"]

БД_ПУТЬ = КОРЕНЬ / "бот" / "бот_сигналов.db"

ТЕКСТ_START = (
    "Hermes Invest Signals — рынок, сценарии, учебные сигналы.\n"
    "Все сигналы помечены [БУМАГА/ИЗУЧИТЬ] — это не финсовет. "
    "Без плеча. Торгуешь сам — отвечаешь сам.\n"
    "Выбери монету:"
)

ТЕКСТ_HELP = (
    "Команды:\n"
    "/start — выбор монеты и карточка-сигнал\n"
    "/digest — отчёт по рынку и сценариям прямо сейчас\n"
    "/profile — личный кабинет: настройки, история сигналов, подписка\n"
    "/settings — настройки: риск, частота, биржа\n"
    "/subscribe — подписка после trial (QR DEXI)\n"
    "/risk — риск-политика системы\n"
    "/gates — статус гейтов (когда появятся live-сигналы)\n"
    "/dashboard — ссылка на веб-дашборд\n"
    "/app — мини-приложение: sparkline-список, живой график, карта ликвидаций\n"
    "\nОграничения:\n"
    "· все сигналы БУМАГА/ИЗУЧИТЬ, без плеча; автоисполнения нет;\n"
    "· trial 7 дней, потом Free (топ-монеты, только сильные сигналы);\n"
    "· время — Владивосток (UTC+10);\n"
    "· дайджесты: 09:00, 13:00, 17:00, 20:00 по Владивостоку;\n"
    "· алерты: критический risk-off (VIX>40) всегда; остальные — только днём.\n"
    "\nПлюс бот экономит тебе время:\n"
    "✨ Утренний дайджест — экономит 15 минут утром →\n"
    "✨ Анализ рынка — экономит 30 минут на исследование →\n"
    "✨ Алерты риска — экономит 1 час на мониторинг →"
)


# ─────────────────────────────── SQLite ───────────────────────────────
def бд() -> sqlite3.Connection:
    соед = sqlite3.connect(БД_ПУТЬ)
    соед.execute("""CREATE TABLE IF NOT EXISTS сигналы (
        ts TEXT, тикер TEXT, трек TEXT, направление TEXT,
        вход REAL, sl REAL, tp REAL, rr REAL, пометка TEXT)""")
    соед.execute("""CREATE TABLE IF NOT EXISTS алерты (
        ts TEXT, тип TEXT, текст TEXT)""")
    соед.execute("""CREATE TABLE IF NOT EXISTS watchlist (
        символ TEXT PRIMARY KEY, рынок TEXT)""")
    соед.commit()
    return соед


def сохранить_сигналы(сценарии: list[dict]) -> None:
    соед = бд()
    тс = datetime.now(МСК).isoformat(timespec="minutes")
    for с in сценарии:
        соед.execute(
            "INSERT INTO сигналы VALUES (?,?,?,?,?,?,?,?,?)",
            (тс, с["тикер"], с["трек"], с["направление"], с["вход"],
             с["SL"], с["TP"], с["RR"], с["пометка"]))
    соед.commit()
    соед.close()


def сохранить_алерт(тип: str, текст: str) -> None:
    соед = бд()
    соед.execute("INSERT INTO алерты VALUES (?,?,?)",
                 (datetime.now(МСК).isoformat(timespec="minutes"), тип, текст))
    соед.commit()
    соед.close()


def стакан_строка(вола: dict) -> str:
    """INV-031: строка «Стакан: дисбаланс X.XX, спред Y%» для дайджеста.

    Без алерта и без отдельного сообщения — дисбаланс упоминается только здесь.
    """
    дис = вола.get("дисбаланс")
    if not isinstance(дис, (int, float)):
        return "Стакан: нет данных."
    спред = вола.get("спред_проц")
    спред_т = f"{спред:.4f}%" if isinstance(спред, (int, float)) else "н/д"
    return f"Стакан: дисбаланс {дис:+.2f}, спред {спред_т}"


# ─────────────────────────────── отчёт ───────────────────────────────
def собрать_отчёт() -> str:
    """Отчёт по формату Задачи 3 (с поправкой БУМАГА). Один текст, затем режется."""
    # с_акциями=False: дневной отчёт — про BTC/рынок, блок акций в нём не выводится,
    # а yfinance держит 28 с (замер 09.12.2026: 43,7 с → 8,4 с).
    с = аналитика.сводка("BTCUSDT", с_акциями=False)
    # 1) простыми словами
    вола = с["п6_волатильность"]
    дер = с["п7_деривативы"]
    тф = с["п4_multitf"]
    та = с["п2_ta"]

    def нд(зн, ед=""):
        return f"{зн}{ед}" if зн is not None else "нет данных"

    вола_викс = вола.get("vix")
    викс_стр = (f"VIX {вола_викс} ({вола.get('vix_источник')})"
                if вола_викс is not None else "VIX нет данных — источник не ответил")
    вступление = (
        f"Рынок сейчас: BTC {с['п1_котировки']['свечи'][-1]['c'] if с['п1_котировки']['свечи'] else 'н/д'} "
        f"USDT, {викс_стр}. {тф.get('вывод', 'тренд не определён')}. "
        f"Фандинг {нд(дер.get('funding'))} — {'нейтральный' if дер.get('funding') else 'н/д'}."
    )
    # 2) метрики — молчащий источник = «нет данных», не None и не 0
    ур = та.get("уровни", {})
    цена_тек = (с["п1_котировки"]["свечи"][-1]["c"]
                if с["п1_котировки"]["свечи"] else None)
    подд = [у["уровень"] for у in ур.get("поддержка", [])
            if цена_тек is None or у["уровень"] <= цена_тек]
    сопр = [у["уровень"] for у in ур.get("сопротивление", [])
            if цена_тек is None or у["уровень"] >= цена_тек]
    метрики = (
        f"RSI {нд(та.get('rsi14'))} · MACD гистограмма {нд(та.get('macd', {}).get('гистограмма') if та.get('macd') else None)} · "
        f"объём к медиане {нд(вола.get('объём_последний_к_медиане'), '×')} · ATR {нд(вола.get('atr_проц_14'), '%')} · "
        f"фандинг {нд(дер.get('funding'))} · {викс_стр}.\n"
        f"{стакан_строка(вола)}\n"
        f"Поддержка: {подд[:2] if подд else 'нет данных'} · "
        f"сопротивление: {сопр[:2] if сопр else 'нет данных'}."
    )
    # 3) сигналы — через движок (guard сам решает пометку)
    сценарии = сигналы.сценарии_актуальные()
    сохранить_сигналы(сценарии)
    блоки = []
    for сц in сценарии:
        эмодзи = "🟢" if сц["направление"] == "LONG" else "🔴"
        пометка = сц["пометка"]
        if сц["тип"] == "carry":
            блоки.append(f"{эмодзи} СЦЕНАРИЙ [{пометка}] carry: {сц['тикер']} | "
                         f"окно фандинга | Обоснование: {сц['обоснование'][:90]}")
        else:
            блоки.append(
                f"{эмодзи} СЦЕНАРИЙ [{пометка}]: {сц['тикер']} | "
                f"Вход: {сц['вход']} | SL: {сц['SL']} | TP: {сц['TP']} | "
                f"RR: {сц['RR']} | Обоснование: {сц['обоснование'][:90]}"
            )
    # 4) дисклеймер 5) ссылка
    текст = (вступление + "\n\n" + метрики + "\n\n"
             + "\n".join(блоки) + "\n\n"
             + "Торгуешь сам на своих ключах — отвечаешь сам. Это не финсовет.\n"
             + сигналы.ДИСКЛЕЙМЕР + "\n"
             + "Дашборд: " + ДАШБОРД)
    # guard по каждому сценарию: пока gates закрыты — запретная лексика вырезана
    for сц in сценарии:
        текст = сигналы.guard(текст, сц["трек"])
    return текст


def нарезать(текст: str, лимит: int = ЛИМИТ_ТГ) -> list[str]:
    """Разбить на части ≤3500 символов с пометками [1/N] по границам абзацев."""
    if len(текст) <= лимит:
        return [текст]
    части = []
    абзацы = текст.split("\n\n")
    буфер = ""
    for абз in абзацы:
        if len(буфер) + len(абз) + 2 > лимит and буфер:
            части.append(буфер)
            буфер = абз
        else:
            буфер = (буфер + "\n\n" + абз) if буфер else абз
    if буфер:
        части.append(буфер)
    n = len(части)
    return [f"[{i + 1}/{n}] {ч}" for i, ч in enumerate(части)]


def окно_работы() -> bool:
    ч = datetime.now(МСК).hour
    return ОКНО_РАБОТЫ[0] <= ч < ОКНО_РАБОТЫ[1]


def алерт_отправлять(а: dict, сейчас_час: int | None = None) -> bool:
    """INV-031: решает, слать ли алерт.

    Критические (risk-off/VIX>40) шлются всегда, независимо от времени.
    Некритические (funding-аномалия) — только в окне 10:00–21:00 МСК.
    Дисбаланс стакана сюда уже не попадает: триггер отключён в аналитика.алерты().
    """
    if а.get("критический"):
        return True
    ч = datetime.now(МСК).hour if сейчас_час is None else сейчас_час
    return ОКНО_РАБОТЫ[0] <= ч < ОКНО_РАБОТЫ[1]


# ─────────────────────────────── aiogram ───────────────────────────────
async def разослать(текст: str) -> None:
    from aiogram import Bot
    бот = Bot(token=токен())
    for часть in нарезать(текст):
        for чат in (ЧАТ_ВЛАДЕЛЬЦА, ГРУППА):
            try:
                await бот.send_message(чат, часть)
            except Exception as е:
                print(f"send {чат}: {type(е).__name__} {str(е)[:80]}")
    await бот.session.close()


def токен() -> str:
    """Токен бота из .env (INVEST_SIGNALS_BOT_TOKEN), значения не печатаются."""
    for стр in (КОРЕНЬ / ".env").read_text(encoding="utf-8-sig").splitlines():
        if стр.startswith("INVEST_SIGNALS_BOT_TOKEN="):
            return стр.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("INVEST_SIGNALS_BOT_TOKEN не найден в .env")


async def команда_digest(сообщение) -> None:
    # INV-046: сводка — 3–8 с синхронной работы. В event loop блокировала бы весь бот,
    # поэтому уводим в поток: пока считается, бот принимает остальные сообщения.
    текст = await asyncio.to_thread(собрать_отчёт)
    for часть in нарезать(текст):
        await сообщение.answer(text=часть)


async def команда_risk(сообщение) -> None:
    await сообщение.answer(text=(
        "Риск-политика (вшита в код):\n"
        "· 1% риска на сделку (первый реальный период 0.5% по подтверждению);\n"
        "· 3% суммарного риска на портфель;\n"
        "· максимум 3 открытые позиции одновременно;\n"
        "· строго БЕЗ плеча;\n"
        "· LIVE запрещён до Этапа 4: Expectancy_R>0 на 50–100 сделках БУМАГА."))


async def команда_gates(сообщение) -> None:
    строки = ["Гейты треков (live появится только по фактам):"]
    for код, тр in сигналы.gates()["треки"].items():
        строки.append(f"{'🟢' if тр['гейт'] else '🔴'} {код}: "
                      f"{'открыт' if тр['гейт'] else 'закрыт'} — {тр['факт']}")
    await сообщение.answer(text="\n".join(строки))


def _н(зн, знаков: int = 2, после: str = "") -> str:
    """Число для человека: None — честное «н/д», а не нуль."""
    if зн is None:
        return "н/д"
    return f"{зн:.{знаков}f}{после}"


def текст_trust() -> str:
    """Шаг 2.1–2.2: насколько верить анализу — по калибровке, а не по обещанию."""
    try:
        import доверие
    except ImportError:
        return "Модуль доверия не найден — калибровка недоступна."
    в = доверие.вердикт()
    к = в["калибровка"]
    if not к.get("сигналов"):
        return ("<b>Доверие к анализу</b>\n\n"
                "Закрытых сигналов пока нет — сверять прогноз с фактом не на чем.\n"
                "Доверие сейчас считается по индикаторам, но качество не проверено.\n\n"
                "Как только сигналы закроются, здесь появятся прогноз против факта.\n\n"
                "БУМАГА/ИЗУЧИТЬ · без плеча · не сигнал")
    строки = [
        "<b>Доверие к анализу</b>",
        "",
        f"Сигналов сверено: {к['сигналов']}",
        f"Прогнозные R: {_н(к.get('прогнозные_R'))} · фактические R: {_н(к.get('фактические_R'))}",
        f"Расхождение: {_н(к.get('расхождение'), 1, '%')}",
        f"Win rate прогноз: {_н(к.get('win_rate_прогноз'), 1, '%')} · "
        f"факт: {_н(к.get('win_rate_факт'), 1, '%')}",
        "",
    ]
    # 2.2: расхождение больше 20% — прямо говорим, что математика врёт.
    if (к.get("расхождение") or 0) > 20:
        строки.append("Моя математика пока врёт, сигнал не для реальных денег.")
        строки.append("")
    строки.append(f"Версия логики: {в.get('версия_логики') or 'v1.0'}")
    строки.append("БУМАГА/ИЗУЧИТЬ · без плеча · не сигнал")
    return "\n".join(строки)


def текст_audit() -> str:
    """Шаг 3.1–3.2: что показал самоаудит и какие правки предложены."""
    try:
        import доверие
    except ImportError:
        return "Модуль доверия не найден — самоаудит недоступен."
    а = доверие.самоаудит()
    строки = [
        "<b>Самоаудит логики</b>",
        "",
        f"Закрытых сигналов: {а['закрытых_сигналов']} · проверено {а['проверено']}",
    ]
    if not а["закрытых_сигналов"]:
        строки += ["", "Сверять нечего: пока ни один сигнал не закрыт.",
                   "После первых закрытых сигналов здесь появятся корреляции."]
    else:
        # «Мало данных» — не правка логики, а нехватка фактов: отдельной строкой,
        # иначе список «Предлагаю» врёт, будто предлагает что-то осмысленное.
        правки = [п for п in а["предложения"] if п.get("тип") != "недостаточно_данных"]
        мало = [п for п in а["предложения"] if п.get("тип") == "недостаточно_данных"]
        слабые = [ф for ф, з in а["корреляции"].items() if з is not None and abs(з) < 0.1]
        строки += ["", f"Слабое звено: {', '.join(слабые) if слабые else 'не найдено'}"]
        for п in мало:
            строки += ["", f"Данных мало: {п['текст']}."]
        if правки:
            строки += ["", "<b>Предлагаю (не применено, ждёт решения):</b>"]
            for i, п in enumerate(правки, 1):
                строки.append(f"{i}. {п['текст']}")
            строки += ["", "Для применения: /approve [номер]"]
    строки += ["", "БУМАГА/ИЗУЧИТЬ · без плеча · не сигнал"]
    return "\n".join(строки)


async def команда_trust(сообщение) -> None:
    await сообщение.answer(text=текст_trust(), parse_mode="HTML")


async def команда_audit(сообщение) -> None:
    """3.1–3.2 + шаг 4: после /audit шлём сводку владельцу в личку."""
    await сообщение.answer(text=текст_audit(), parse_mode="HTML")
    await уведомить_владельца_об_аудите()


def сводка_аудита_владельцу() -> str:
    """Шаг 4.2: «За 24ч: N сигналов, win rate X%, слабое звено — Y, предлагаю Z»."""
    try:
        import доверие
    except ImportError:
        return ""
    а = доверие.самоаудит()
    к = доверие.пересчитать_калибровку()
    N = а["закрытых_сигналов"]
    if not N:
        # Нечего говорить — не шлём пустое сообщение (шаг 4.1: только по факту).
        return ""
    слабые = [ф for ф, з in а["корреляции"].items() if з is not None and abs(з) < 0.1]
    звено = ", ".join(слабые) if слабые else "не найдено"
    правки = [п for п in а["предложения"] if п.get("тип") != "недостаточно_данных"]
    строки = [
        f"<b>Самоаудит за 24ч</b>",
        f"Сигналов закрыто: {N} · win rate {_н(к.get('win_rate_факт'), 1, '%')}",
        f"Слабое звено: {звено}",
    ]
    if правки:
        строки.append("")
        строки.append("Предлагаю:")
        for i, п in enumerate(правки[:5], 1):
            строки.append(f"{i}. {п['текст']}")
        строки.append("")
        строки.append("Для применения: /approve [номер]")
    строки += ["", "Не применено — ждёт решения.", "БУМАГА/ИЗУЧИТЬ · без плеча"]
    return "\n".join(строки)


async def уведомить_владельца_об_аудите() -> None:
    """Шаг 4.1: сводка в личку владельцу, ≤3500 символов, только если есть факты."""
    текст = сводка_аудита_владельцу()
    if not текст:
        return
    from aiogram import Bot
    бот = Bot(token=токен())
    try:
        for часть in нарезать(текст, 3500):
            await бот.send_message(ЧАТ_ВЛАДЕЛЬЦА, часть, parse_mode="HTML")
    except Exception as е:  # noqa: BLE001 — сбой доставки не должен ломать /audit
        print(f"audit→владелец: {type(е).__name__} {str(е)[:80]}")
    finally:
        await бот.session.close()


async def команда_dashboard(сообщение) -> None:
    await сообщение.answer(text="Дашборд: " + ДАШБОРД)


# ─────────────────────── INV-030/032: карточки, кнопки, trial ───────────────────────
def кнопки_меню_монет(ид: int | str) -> "InlineKeyboardMarkup":
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    доступные = подписчики.доступные_монеты(ид)
    # INV-035-v2 ШАГ 7: 2 ряда по 4, полные тикеры + 📈/📉 по факту 24ч
    подписи = {}
    for м in доступные:
        try:
            изм = биржи.тикер_24ч(ux_мира.СИМВОЛЫ[м])["изменение_%"]
        except Exception:
            изм = None
        подписи[м] = f"{м} {визуал.стрелка_изменения(изм)}"
    ряды = [[InlineKeyboardButton(text=подписи[м], callback_data=f"coin:{м}")
             for м in доступные[i:i + 4]] for i in range(0, len(доступные), 4)]
    ряды.append([
        InlineKeyboardButton(text="📊 Акции", callback_data="stocks_menu"),
        InlineKeyboardButton(text="⚡ Приложение", callback_data="app"),
        InlineKeyboardButton(text="👤 ЛК", callback_data="profile"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=ряды)


def кнопки_сигнала(сценарий: dict, есть_лонг: bool = True,
                   есть_шорт: bool = True) -> "InlineKeyboardMarkup":
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    монета = ux_мира.ОБРАТНО.get(сценарий.get("тикер", ""),
                                 сценарий.get("тикер", "").replace("USDT", ""))
    напр = сценарий.get("направление", "LONG")
    ряд = []
    if есть_шорт:
        ряд.append(InlineKeyboardButton(text=f"↘ Шорт {монета}",
                                        callback_data=f"details:{монета}:SHORT"))
    if есть_лонг:
        ряд.append(InlineKeyboardButton(text=f"↗ Лонг {монета}",
                                        callback_data=f"details:{монета}:LONG"))
    ряд.append(InlineKeyboardButton(text="⚡ Следующий сигнал",
                                    callback_data="next_signal"))
    # INV-035-v2 5.1: таймфреймы; активный 1H
    тф = [InlineKeyboardButton(text=f"·{т}", callback_data=f"tf:{т}:{монета}")
          for т in визуал.ТАЙМФРЕЙМЫ]
    низ = [InlineKeyboardButton(text="⚙️ Сигналы реже, но качественные",
                                callback_data="freq_menu"),
           InlineKeyboardButton(text="🗺 Карта ликвидаций",
                                callback_data=f"liq:{монета}")]
    # INV-038: мини-апп внутри Telegram
    from aiogram.types import WebAppInfo
    низ.append(InlineKeyboardButton(text="⚡ Открыть приложение",
                                    web_app=WebAppInfo(url=АДРЕС_МИНИ_АППА)))
    return InlineKeyboardMarkup(inline_keyboard=[ряд, тф, низ])


async def отправить_карточку(чат: int, сценарий: dict, бот=None,
                             сохранить_историю: int | str | None = None) -> None:
    """PNG + текст + кнопки. Бот передаётся извне (тесты — без сети)."""
    from aiogram import Bot
    from aiogram.types import FSInputFile
    бот = бот or Bot(token=токен())
    # INV-046: отрисовка PNG (PIL, локальный диск) — в потоке, не в event loop
    путь = await asyncio.to_thread(
        карточка_сигнала.нарисовать, сценарий.get("свечи", []), сценарий,
        имя=f"карточка_{чат}_{int(time.time())}.png")
    текст = ux_мира.текст_под_карточкой(сценарий)
    await бот.send_photo(чат, FSInputFile(путь), caption=текст,
                         reply_markup=кнопки_сигнала(сценарий))
    if сохранить_историю is not None:
        подписчики.запомнить_сигнал(сохранить_историю, сценарий)


def клавиатура_главная():
    """INV-038: 4 кнопки вместо нативного меню. INV-041: + список инструментов.
    INV-050: последняя строка — техподдержка.
    """
    from aiogram.types import (KeyboardButton, ReplyKeyboardMarkup,
                               WebAppInfo)
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Рынок"), KeyboardButton(text="⚡ Сигнал")],
            [KeyboardButton(text="👤 ЛК"), KeyboardButton(text="⚙️ Настройки")],
            [KeyboardButton(text="📋 Мой список")],
            [KeyboardButton(text="⚡ Открыть приложение",
                            web_app=WebAppInfo(url=АДРЕС_МИНИ_АППА))],
            [KeyboardButton(text="🆘 Поддержка")],
        ], resize_keyboard=True)


def кнопки_старт():
    """INV-050 ШАГ 1.2: inline-кнопка поддержки в /start."""
    from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup,
                               WebAppInfo)
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⚡ Открыть приложение",
                              web_app=WebAppInfo(url=АДРЕС_МИНИ_АППА))],
        [InlineKeyboardButton(text=ПОДДЕРЖКА_ПОДПИСЬ, url=ССЫЛКА_ПОДДЕРЖКИ)],
    ])


def меню_вебапп():
    """Кнопка «Меню» у поля ввода открывает тот же мини-апп.

    Через сырой REST: aiogram-обёртка set_chat_menu_button подтверждает True,
    но у этой версии сервера кнопка не сохраняется (проверено 08.12.2026).
    """
    import json as _json
    import urllib.request as _ur
    тело = {"menu_button": {"type": "web_app", "text": "Приложение",
                            "web_app": {"url": АДРЕС_МИНИ_АППА}}}
    зап = _ur.Request(
        f"https://api.telegram.org/bot{токен()}/setChatMenuButton",
        data=_json.dumps(тело, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"})
    with _ur.urlopen(зап, timeout=30) as о:
        return _json.loads(о.read().decode("utf-8"))


def сборка_диспетчера():
    from aiogram import Bot, Dispatcher, F
    from aiogram.filters import Command
    from aiogram.types import (CallbackQuery, InlineKeyboardButton,
                               InlineKeyboardMarkup, Message, BotCommand)

    дп = Dispatcher()

    # INV-053: follow_up сигналов — отдельный модуль (команды + callback)
    import signal_bot_cmds
    import asyncio

    async def _отправка(чат: int, текст: str, клавиатура=None) -> None:
        from aiogram import Bot
        бот = Bot(token=токен())
        try:
            await бот.send_message(чат, текст, reply_markup=клавиатура)
        finally:
            await бот.session.close()

    _сигнал_дня = signal_bot_cmds.зарегистрировать(дп, _отправка)

    @дп.message(Command("start"))
    async def start(м: Message):
        подписчики.новый_пользователь(м.from_user.id)
        зап = подписчики.получить(м.from_user.id)
        язык = (зап or {}).get("язык", "ru")
        напоминание = подписчики.напоминание_о_trial(м.from_user.id)
        # INV-035-v2 2.1: персонализация «Привет, <имя>!» из Telegram first_name
        текст = (визуал.текст_start(м.from_user.first_name, язык)
                 + (f"\n\n{напоминание}" if напоминание else ""))
        await м.answer(text=текст,
                       reply_markup=клавиатура_главная())
        # INV-050 ШАГ 1.2: второй строкой — inline-кнопки, включая поддержку.
        # В одном сообщении два разных reply_markup Telegram не принимает.
        await м.answer("Не работает или есть вопрос?",
                       reply_markup=кнопки_старт())

    @дп.message(Command("help"))
    async def help_(м: Message):
        await м.answer(text=ТЕКСТ_HELP)

    @дп.message(F.text == "⚡ Открыть приложение")
    async def открыть_приложение(м: Message):
        from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup,
                                   WebAppInfo)
        await м.answer(
            text="Приложение открывается внутри Telegram — рынок, сигнал, "
                 "аналитика, профиль, настройки.\nБУМАГА/ИЗУЧИТЬ · без плеча.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="⚡ Открыть приложение",
                                     web_app=WebAppInfo(url=АДРЕС_МИНИ_АППА))]]))

    @дп.message(F.text == "🆘 Поддержка")
    async def кнопка_поддержка(м: Message):
        """INV-050 ШАГ 1.2: reply-кнопка «🆘 Поддержка» → чат с @Dexi9221."""
        from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
        await м.answer(
            text="🆘 <b>Техподдержка</b>\n\n"
                 "Не работает сигнал, ошибка «недостаточно данных», "
                 "не добавляется тикер — пиши напрямую: @Dexi9221\n\n"
                 "Опиши, что именно не работает, и приложи скриншот — "
                 "разберёмся быстрее.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text=ПОДДЕРЖКА_ПОДПИСЬ,
                                     url=ССЫЛКА_ПОДДЕРЖКИ)]]))

    @дп.message(F.text == "📊 Рынок")
    async def кнопка_рынок(м: Message):
        await команда_digest(м)

    @дп.message(F.text == "⚡ Сигнал")
    async def кнопка_сигнал(м: Message):
        # INV-053: случайный тикер из топ-10 (ШАГ 5.1). Если по топ-10 пусто —
        # откат на прежний обход монет пользователя.
        if not await _сигнал_дня(м.chat.id):
            await команда_next(м)

    @дп.message(F.text == "👤 ЛК")
    async def кнопка_лк(м: Message):
        await команда_profile(м)

    @дп.message(F.text == "⚙️ Настройки")
    async def кнопка_настройки(м: Message):
        await команда_settings(м)

    @дп.message(F.text == "📋 Мой список")
    async def кнопка_мой_список(м: Message):
        await команда_мой_список(м)

    @дп.message(Command("digest"))
    async def digest(м: Message):
        await команда_digest(м)

    @дп.message(Command("risk"))
    async def risk(м: Message):
        await команда_risk(м)

    @дп.message(Command("gates"))
    async def gates(м: Message):
        await команда_gates(м)

    # ── INV-051 шаги 2.1–2.2, 3.1–3.2: доверие к анализу и самоаудит ──────
    @дп.message(Command("trust"))
    async def trust(м: Message):
        await команда_trust(м)

    @дп.message(Command("audit"))
    async def audit(м: Message):
        await команда_audit(м)

    @дп.message(Command("offer"))
    async def offer(м: Message):
        """INV-043: полный текст оферты файлом — .docx и .md."""
        from aiogram.types import FSInputFile
        корень = Path(__file__).resolve().parent.parent / "оферта"
        отправлено = 0
        for имя, подпись in (("оферта_hermes_invest.docx", "Оферта — документ Word"),
                             ("оферта_hermes_invest.md", "Оферта — текст")):
            файл = корень / имя
            if файл.exists():
                await м.answer_document(FSInputFile(str(файл)), caption=подпись)
                отправлено += 1
        await м.answer(
            "<b>Оферта — публичный документ</b>\n\n"
            "Клиент торгует сам и несёт ответственность сам.\n"
            "Бэктест не гарантия доходности. Проект — не финсовет.\n\n"
            "Рекомендация: 1% на сделку (первый период 0,5%), 3% суммарно, "
            "макс 3 позиции, без плеча.\n"
            "Реальные деньги — только после Этапа 4.\n\n"
            f"<i>Отправлено файлов: {отправлено}</i>")

    @дп.message(Command("dashboard"))
    async def dashboard(м: Message):
        await команда_dashboard(м)

    @дп.message(Command("app"))
    async def app(м: Message):
        await команда_app(м)

    @дп.message(Command("profile"))
    async def profile(м: Message):
        await команда_profile(м)

    @дп.message(Command("settings"))
    async def settings(м: Message):
        await команда_settings(м)

    @дп.message(Command("subscribe"))
    async def subscribe(м: Message):
        await команда_subscribe(м)

    @дп.message(Command("next"))
    async def next_(м: Message):
        await команда_next(м)

    @дп.callback_query(F.data == "profile")
    async def кб_profile(к: CallbackQuery):
        await команда_profile(к.message)
        await к.answer()

    @дп.callback_query(F.data == "settings_menu")
    async def кб_settings(к: CallbackQuery):
        await команда_settings(к.message)
        await к.answer()

    @дп.callback_query(F.data == "stocks_menu")
    async def кб_stocks(к: CallbackQuery):
        # INV-037: живые цены — Т-Инвестиции (read-only), резерв — yfinance
        строки = ["📊 Акции · Т-Инвестиции · только просмотр", ""]
        for т in ux_мира.АКЦИИ:
            try:
                и = тинькофф.котировка(т)
            except Exception:
                и = {"цена": None, "изменение_%": None}
            изм = и["изменение_%"]
            стрелка = "📈" if (изм or 0) >= 0 else "📉"
            строки.append(f"{т} · {визуал.цена_кратко(и['цена'])} · "
                          f"{стрелка}{изм:+.2f}%" if изм is not None
                          else f"{т} · {визуал.цена_кратко(и['цена'])} · н/д")
        строки += ["", "Нажми тикер — анализ. БУМАГА/ИЗУЧИТЬ · без плеча."]
        ряды = [[InlineKeyboardButton(text=f"{т}", callback_data=f"stock:{т}")
                 for т in ux_мира.АКЦИИ[и:и + 4]]
                for и in range(0, len(ux_мира.АКЦИИ), 4)]
        await к.message.answer("\n".join(строки),
                               reply_markup=InlineKeyboardMarkup(
                                   inline_keyboard=ряды))
        await к.answer()

    @дп.callback_query(F.data.startswith("coin:"))
    async def кб_coin(к: CallbackQuery):
        монета = к.data.split(":", 1)[1]
        символ = ux_мира.СИМВОЛЫ.get(монета, монета + "USDT")
        доступные = подписчики.доступные_монеты(к.from_user.id)
        if монета not in доступные:
            await к.message.answer(
                f"${монета} — недоступна на Free-тарифе. Доступны: "
                + ", ".join(f"${м}" for м in доступные)
                + ". Продли подписку через /subscribe.")
            await к.answer()
            return
        await к.answer("⏳ Сигнал готовится…")
        # INV-035-v2 ШАГ 3: видимое loading-состояние, потом карточка
        лоадер = await к.message.answer(визуал.текст_loading(монета))
        сценарий = ux_мира.сценарий_для_монеты(символ)
        if not сценарий:
            try:
                await лоадер.delete()
            except Exception:
                pass
            await к.message.answer(
                f"По ${монета}: {визуал.ТЕКСТ_НЕТ_ТОЧЕК}",
                reply_markup=кнопки_меню_монет(к.from_user.id))
            return
        подписчики.запомнить_сигнал(к.from_user.id, сценарий)
        await отправить_карточку(к.message.chat.id, сценарий, бот=к.bot)
        try:
            await лоадер.delete()
        except Exception:
            pass

    @дп.callback_query(F.data.startswith("details:"))
    async def кб_details(к: CallbackQuery):
        _, монета, напр = к.data.split(":")
        символ = ux_мира.СИМВОЛЫ.get(монета, монета + "USDT")
        await к.answer("Считаю детали…")
        сценарий = ux_мира.сценарий_для_монеты(символ)
        if not сценарий:
            await к.message.answer("Сигнал устарел (уровень неактуален). "
                                   "Запроси новый через /next")
            return
        зап = подписчики.получить(к.from_user.id)
        риск = зап.get("риск_на_сделку", подписчики.РИСК_ПО_УМОЛЧАНИЮ)
        биржа = зап.get("биржа", "bybit")
        текст = ux_мира.детали_сценария(сценарий, риск)
        ссылка = биржи.deeplink(биржа, символ, напр)
        клав = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"🔗 Открыть на бирже ({биржа})",
                                  url=ссылка)],
            [InlineKeyboardButton(text="⚡ Новый сигнал",
                                  callback_data="next_signal")],
            [InlineKeyboardButton(text="⚙️ Хочу сигналы реже, но качественные",
                                  callback_data="freq_menu")],
        ])
        await к.message.answer(текст, reply_markup=клав)

    @дп.callback_query(F.data == "next_signal")
    async def кб_next(к: CallbackQuery):
        await команда_next(к.message)
        await к.answer()

    @дп.callback_query(F.data == "freq_menu")
    async def кб_freq(к: CallbackQuery):
        клав = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔔 Часто (все сигналы)",
                                  callback_data="freq:часто")],
            [InlineKeyboardButton(text="⭐ Реже (только сильные) — по умолчанию",
                                  callback_data="freq:реже")],
            [InlineKeyboardButton(text="🎯 Только по выбранным монетам",
                                  callback_data="freq:монеты")],
        ])
        await к.message.answer("Частота сигналов:", reply_markup=клав)
        await к.answer()

    @дп.callback_query(F.data.startswith("freq:"))
    async def кб_freq_set(к: CallbackQuery):
        частота = к.data.split(":", 1)[1]
        подписчики.настройки(к.from_user.id, частота=частота)
        описание = {"часто": "все сигналы",
                    "реже": "только сильные",
                    "монеты": "только выбранные монеты (выбери через /settings)"}
        await к.message.answer(f"Частота: {описание.get(частота, частота)}")
        await к.answer()

    @дп.callback_query(F.data == "app")
    async def кб_app(к: CallbackQuery):
        # INV-035-v2 4.3/5: мини-апп (локальный файл; в Telegram — WebApp после публикации)
        await к.message.answer(
            "⚡ Мини-приложение: список монет со sparkline, живой график, "
            "карта ликвидаций, тема/язык.\n"
            f"Файл: {(КОРЕНЬ / 'дашборд' / 'мини_апп.html')}\n"
            "Собери свежие данные: python собрать_мини_апп.py")
        await к.answer()

    @дп.callback_query(F.data.startswith("tf:"))
    async def кб_tf(к: CallbackQuery):
        _, тф, монета = к.data.split(":")
        символ = ux_мира.СИМВОЛЫ.get(монета, монета + "USDT")
        сценарий = ux_мира.сценарий_для_монеты(символ)
        if not сценарий:
            await к.answer()
            await к.message.answer(f"По ${монета}: {визуал.ТЕКСТ_НЕТ_ТОЧЕК}")
            return
        await к.answer(f"Таймфрейм {тф}")
        await к.message.answer(
            f"📐 {тф} · {монета}\n"
            f"{визуал.обоснование_по_tf(тф, сценарий)}\n"
            f"Вход {сценарий.get('вход'):,.2f} · SL {сценарий.get('SL'):,.2f} · "
            f"TP {сценарий.get('TP'):,.2f}\n"
            f"{сценарий.get('пометка', 'БУМАГА/ИЗУЧИТЬ')} · без плеча")

    @дп.callback_query(F.data.startswith("liq:"))
    async def кб_liq(к: CallbackQuery):
        монета = к.data.split(":", 1)[1]
        сценарий = ux_мира.сценарий_для_монеты(
            ux_мира.СИМВОЛЫ.get(монета, монета + "USDT"))
        if not сценарий:
            await к.answer()
            await к.message.answer(f"По ${монета}: {визуал.ТЕКСТ_НЕТ_ТОЧЕК}")
            return
        await к.answer()
        await к.message.answer(визуал.карта_ликвидаций(
            сценарий["цена"], сценарий.get("направление", "LONG")))

    @дп.callback_query(F.data.startswith("theme:"))
    async def кб_theme(к: CallbackQuery):
        новая = к.data.split(":", 1)[1]
        подписчики.настройки_вид(к.from_user.id, тема=новая)
        await к.answer(f"Тема: {новая}")

    @дп.callback_query(F.data.startswith("lang:"))
    async def кб_lang(к: CallbackQuery):
        новый = к.data.split(":", 1)[1]
        подписчики.настройки_вид(к.from_user.id, язык=новый)
        await к.answer(f"Язык: {визуал.ЯЗЫКИ.get(новый, новый)}")

    @дп.callback_query(F.data == "alerts_toggle")
    async def кб_alerts(к: CallbackQuery):
        зап = подписчики.получить(к.from_user.id) or {}
        было = зап.get("сигналы_в_чат", True)
        подписчики.настройки_вид(к.from_user.id, сигналы_в_чат=not было)
        await к.answer("Сигналы в чат: " + ("ВЫКЛ" if было else "ВКЛ"))

    @дп.callback_query(F.data.startswith("risk:"))
    async def кб_risk(к: CallbackQuery):
        """INV-042: риск 1-30%. Выше 3% — только через оферту."""
        import риск as модуль_риска
        try:
            проц = float(к.data.split(":", 1)[1])
        except ValueError:
            await к.answer("Не понял значение")
            return
        someone = модуль_риска.зона(проц)
        if проц > модуль_риска.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ:
            зап = подписчики.получить(к.from_user.id) or {}
            if not зап.get("risk_accepted"):
                await к.answer("Сначала примите оферту", show_alert=True)
                await к.message.answer(модуль_риска.текст_оферты(проц),
                                       reply_markup=клав_оферты(проц))
                return
        подписчики.настройки(к.from_user.id, риск=модуль_риска.процент_к_доле(проц))
        м = модуль_риска.математика(проц)
        await к.message.answer(
            f"Риск на сделку: {м['процент']:.0f}% · зона {someone['цвет']}\n"
            f"Депозит {м['депозит']:,.0f} → риск {м['риск_деньги']:,.2f}, "
            f"стоп {м['стоп_деньги']:,.2f}, цель {м['цель_деньги']:,.2f}\n"
            f"Серия из {м['серия']} убытков: −{м['серия_потеря_проц']:.1f}% депозита\n"
            f"{м['предупреждение']}".rstrip("\n"))
        await к.answer()

    @дп.callback_query(F.data.startswith("level:"))
    async def кб_уровень_отчёта(к: CallbackQuery):
        """INV-048 ШАГ 3: переключение «Новичок / Профи» прямо в /settings."""
        import риск as модуль_риска
        уровень = к.data.split(":", 1)[1] if ":" in к.data else ""
        итог = подписчики.уровень_отчёта(к.from_user.id, уровень)
        сост = модуль_риска.состояние(к.from_user.id)
        подпись = ("🔵 Профи — полный отчёт с файлами docx/xlsx"
                   if итог["уровень"] == "профи"
                   else "🟢 Новичок — коротко, 2–3 предложения")
        await к.answer(f"Уровень: {итог['уровень']}", show_alert=False)
        await к.message.edit_reply_markup(
            reply_markup=клав_риска(сост["процент"], сост, итог["уровень"]))
        await к.message.answer(f"Уровень отчёта сохранён: {подпись}")

    @дп.callback_query(F.data.startswith("risk_offer:"))
    async def кб_risk_показать_оферту(к: CallbackQuery):
        """INV-042: «Принять риски и продолжить» → показать оферту."""
        import риск as модуль_риска
        try:
            проц = float(к.data.split(":", 1)[1])
        except ValueError:
            проц = float(модуль_риска.РИСК_МАКС_ПРОЦ)
        await к.message.answer(модуль_риска.текст_оферты(проц),
                               reply_markup=клав_оферты(проц))
        await к.answer()

    @дп.callback_query(F.data == "risk:noop")
    async def кб_risk_пусто(к: CallbackQuery):
        """Кнопка-значение: показывает риск, ничего не меняет."""
        await к.answer("Двигайте кнопками −/+ вокруг этого значения")

    @дп.callback_query(F.data.startswith("risk_accept:"))
    async def кб_risk_принять(к: CallbackQuery):
        """INV-042: «Принимаю» → риск сохранён, согласие записано в subscribers.json."""
        import риск as модуль_риска
        try:
            проц = float(к.data.split(":", 1)[1])
        except ValueError:
            проц = модуль_риска.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ
        зап = модуль_риска.отметить_согласие(к.from_user.id, проц)
        м = модуль_риска.математика(проц)
        await к.message.answer(
            f"Оферта принята {зап['risk_accepted_date'][:10]}.\n"
            f"Риск на сделку: {м['процент']:.0f}% (выше рекомендации "
            f"{модуль_риска.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ}%).\n"
            f"Риск в деньгах: {м['риск_деньги']:,.2f} на депозите {м['депозит']:,.0f}; "
            f"серия из {м['серия']} убытков — −{м['серия_потеря_проц']:.1f}%.\n"
            "Ответственность за решения — на вас. БУМАГА/ИЗУЧИТЬ · без плеча.")
        await к.answer("Принято")

    @дп.callback_query(F.data == "risk_cancel")
    async def кб_risk_отмена(к: CallbackQuery):
        """INV-042: «Отмена» → риск возвращается к 3%."""
        import риск as модуль_риска
        модуль_риска.вернуть_к_рекомендации(к.from_user.id)
        await к.message.answer(
            f"Отмена. Риск возвращён к {модуль_риска.РИСК_РЕКОМЕНДАЦИЯ_ПРОЦ}% "
            "(рекомендация риск-политики).")
        await к.answer("Риск 3%")

    @дп.callback_query(F.data.startswith("ex:"))
    async def кб_ex(к: CallbackQuery):
        биржа = к.data.split(":", 1)[1]
        подписчики.настройки(к.from_user.id, биржа=биржа)
        await к.message.answer(
            f"Биржа для deep-link: {биржа}. Кнопка «Открыть на бирже» "
            f"только открывает страницу пары — сделку жмёшь сам.")
        await к.answer()

    @дп.callback_query(F.data.startswith("stock:"))
    async def кб_stock(к: CallbackQuery):
        тикер = к.data.split(":", 1)[1]
        await к.answer("Считаю акцию…")
        await к.message.answer(ux_мира.анализ_акции(тикер))

    return дп


# ─────────────────────── INV-032: ЛК, настройки, подписка ───────────────────────
async def команда_profile(сообщение) -> None:
    from aiogram.types import InlineKeyboardButton
    ид = сообщение.from_user.id if getattr(сообщение, "from_user", None) \
        else сообщение.chat.id
    имя = ""
    if getattr(сообщение, "from_user", None) and сообщение.from_user.first_name:
        имя = сообщение.from_user.first_name
    зап = подписчики.получить(ид)
    ст = подписчики.статус_подписки(ид)
    тариф = ст["тариф"]
    подписка = (f"trial (осталось {ст['дней_осталось']} дн.)"
                if тариф == "trial" else тариф.capitalize())
    конец = ""
    нач = (зап or {}).get("trial_start")
    if нач and тариф == "trial":
        from datetime import datetime as _дт, timedelta as _тд
        try:
            конец = " · до " + визуал.время_вл(
                (_дт.fromisoformat(нач) + _тд(days=подписчики.TRIAL_ДНЕЙ))
                .isoformat())
        except ValueError:
            конец = ""
    риск = f"{зап.get('риск_на_сделку', 0.01):.0%}" if зап else "1%"
    частота = зап.get("частота", "реже") if зап else "реже"
    биржа = зап.get("биржа", "bybit") if зап else "bybit"
    история = (зап or {}).get("история_сигналов", [])
    строки = [
        f"👤 Личный кабинет · {имя or 'друг'}",
        f"UID: {ид} · Баллы: {(зап or {}).get('баллы', 0)} points",
        f"Часовой пояс: {визуал.подпись_пояса()} · сейчас {визуал.время_вл()}",
        f"Подписка: {подписка}{конец}",
        f"Настройки: риск {риск} на сделку · частота «{частота}» · "
        f"биржа {биржа}",
        "",
        визуал.текст_переключателей(зап or {}),
    ]
    # INV-037: портфель боевого счёта — ТОЛЬКО ПРОСМОТР
    try:
        п = тинькофф.портфель()
        if п["позиции"]:
            строки += ["", f"💼 Портфель · счёт {п['счёт']} · {п['итого']:,.2f} ₽"]
            for поз in п["позиции"][:6]:
                строки.append(f"· {поз['имя']} {поз['количество']:g} шт · "
                              f"{поз['цена']:,.2f} ₽ · PnL {поз['pnl']:+,.2f} ₽")
            строки.append(п["пометка"])
    except Exception:
        pass
    if история:
        строки.append("История сигналов (последние до 10):")
        for с in история[:10]:
            строки.append(
                f"· {визуал.время_вл(с.get('ts'))} {с.get('тикер', '?')} "
                f"{с.get('направление', '?')} вход {с.get('вход')} "
                f"SL {с.get('SL')} TP {с.get('TP')}")
    else:
        строки.append("История сигналов: пусто — закажи первый через /start")
    строки.append("Пригласить друга: реферальная ссылка — заглушка, появится позже")
    from aiogram.types import InlineKeyboardMarkup
    клав = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌙/☀️ Тема", callback_data="theme:светлая"),
         InlineKeyboardButton(text="RU/EN", callback_data="lang:en")],
        [InlineKeyboardButton(text="🔔 Сигналы в чат ВКЛ/ВЫКЛ",
                              callback_data="alerts_toggle"),
         InlineKeyboardButton(text="⚙️ Настройки", callback_data="settings_menu")],
    ])
    await сообщение.answer("\n".join(строки), reply_markup=клав)


def _икб(текст: str, данные: str):
    """Короткая обёртка: кнопка инлайн-клавиатуры."""
    from aiogram.types import InlineKeyboardButton
    return InlineKeyboardButton(text=текст, callback_data=данные)


def _икб_url(текст: str, адрес: str):
    """INV-050: кнопка-ссылка (техподдержка) — открывает чат, не callback."""
    from aiogram.types import InlineKeyboardButton
    return InlineKeyboardButton(text=текст, url=адрес)


def клав_риска(процент: float, сост: dict | None = None, уровень: str = "новичок"):
    """INV-042: ползунок риска 1-30% шагом 1% представлен сеткой кнопок.

    В Telegram нет нативного слайдера — шаг 1% даёт ту же точность:
    ряд «−10 / −5 / −1», крупное значение, ряд «+1 / +5 / +10»,
    затем зона и кнопка оферты, если выбрано выше рекомендации.
    """
    from aiogram.types import InlineKeyboardMarkup
    п = int(round(процент))
    сост = сост or {}
    зона = сост.get("зона") or {}
    метка = {"зелёная": "🟢", "жёлтая": "🟡", "красная": "🔴"}.get(зона.get("цвет"), "⚪")

    строки = [
        [_икб("−10%", f"risk:{max(1, п - 10)}"), _икб("−5%", f"risk:{max(1, п - 5)}"),
         _икб("−1%", f"risk:{max(1, п - 1)}")],
        [_икб(f"{метка} Риск на сделку: {п}%", "risk:noop")],
        [_икб("+1%", f"risk:{min(30, п + 1)}"), _икб("+5%", f"risk:{min(30, п + 5)}"),
         _икб("+10%", f"risk:{min(30, п + 10)}")],
        [_икб("1%", "risk:1"), _икб("3%", "risk:3"), _икб("10%", "risk:10"),
         _икб("30%", "risk:30")],
    ]
    if п > 3:
        строки.append([_икб("Принять риски и продолжить", f"risk_offer:{п}")])
    строки += [
        [_икб("🔔 Часто", "freq:часто"), _икб("⭐ Реже", "freq:реже"),
         _икб("🎯 Свои монеты", "freq:монеты")],
        [_икб("Биржа: Bybit", "ex:bybit"), _икб("BINGX", "ex:bingx"), _икб("OKX", "ex:okx")],
        [_икб("🌙 Тёмная", "theme:тёмная"), _икб("☀️ Светлая", "theme:светлая")],
    ]
    # INV-048 ШАГ 3: глубина отчёта. Активная кнопка помечена галочкой.
    профи = уровень == "профи"
    строки.append([
        _икб(("✅ " if not профи else "") + "🟢 Новичок", "level:новичок"),
        _икб(("✅ " if профи else "") + "🔵 Профи", "level:профи"),
    ])
    # INV-050 ШАГ 1.2: техподдержка прямо в настройках
    строки.append([_икб_url(ПОДДЕРЖКА_ПОДПИСЬ, ССЫЛКА_ПОДДЕРЖКИ)])
    return InlineKeyboardMarkup(inline_keyboard=строки)


def клав_оферты(процент: float):
    """INV-042: «Отмена» (риск → 3%) / «Принимаю» (риск сохранён + согласие)."""
    from aiogram.types import InlineKeyboardMarkup
    п = int(round(процент))
    return InlineKeyboardMarkup(inline_keyboard=[[
        _икб("Отмена", "risk_cancel"),
        _икб(f"Принимаю {п}%", f"risk_accept:{п}"),
    ]])


def текст_настроек(сост: dict) -> str:
    """INV-042: настройки с крупным значением риска и живой математикой."""
    м = сост["математика"]
    з = сост["зона"]
    метка = {"зелёная": "🟢", "жёлтая": "🟡", "красная": "🔴"}.get(з.get("цвет"), "⚪")
    строки = [
        "⚙️ Настройки",
        "",
        f"{метка} Риск на сделку: {м['процент']:.0f}%  ({з.get('цвет', '')} зона)",
    ]
    if сост.get("предупреждение"):
        строки.append(f"{сост['предупреждение']}")
    строки += [
        "",
        "Как меняется математика (депозит 1 000):",
        f"· риск на сделку: {м['риск_деньги']:,.0f}",
        f"· стоп-лосс (R:R 1:2): {м['стоп_деньги']:,.0f} ({м['стоп_проц']:.0f}%)",
        f"· цель (R:R 1:2): +{м['цель_деньги']:,.0f} (+{м['цель_проц']:.0f}%)",
        f"· серия из {м['серия']} убытков: −{м['серия_потеря_проц']:.1f}% депозита",
        "",
        "· без плеча (не меняется, пока гейты закрыты);",
        "· максимум 3 позиции (не меняется);",
        "· биржа для кнопки «Открыть на бирже».",
    ]
    if сост.get("risk_accepted") and сост.get("risk_accepted_date"):
        строки.append(f"· оферта принята: {сост['risk_accepted_date'][:10]}")
    return "\n".join(строки)


async def команда_settings(сообщение) -> None:
    """INV-042: риск 1-30% ползунком с шагом 1% вместо трёх кнопок.
    INV-048: плюс уровень отчёта «Новичок / Профи».
    """
    import риск as модуль_риска
    ид = сообщение.from_user.id if getattr(сообщение, "from_user", None) \
        else сообщение.chat.id
    сост = модуль_риска.состояние(ид)
    проц = сост["процент"]
    уровень = подписчики.уровень_отчёта(ид)["уровень"]
    await сообщение.answer(
        текст_настроек(сост) + "\n\nУровень отчёта: " +
        ("🔵 Профи — полный, с файлами" if уровень == "профи"
         else "🟢 Новичок — коротко"),
        reply_markup=клав_риска(проц, сост, уровень))


async def команда_мой_список(сообщение) -> None:
    """INV-041: список инструментов с анализом рентабельности. Только БУМАГА."""
    import watchlist
    кто = str(сообщение.chat.id)
    тикеры = watchlist.список(кто)
    if not тикеры:
        await сообщение.answer(
            "📋 Мой список пуст.\n\n"
            "Добавь инструменты в мини-аппе — кнопка «⚡ Открыть приложение», "
            "там поле ввода тикера.\n\n"
            "⚠️ БУМАГА/ИЗУЧИТЬ · без плеча · это аналитика, не сигнал")
        return
    данные = watchlist.анализ_списка(кто)
    строки = [f"📋 Мой список · {len(тикеры)} из {watchlist.ЛИМИТ}", ""]
    for к in данные["карточки"]:
        if not к.get("есть"):
            строки.append(f"▫️ {к.get('тикер')} — {к.get('сообщение', 'нет данных')}")
            continue
        e = к.get("expectancy_r")
        w = к.get("winrate_%")
        строки.append(
            f"▫️ {к['тикер']} · {к.get('источник', '')} · {к.get('цена')}\n"
            f"   сделок {к.get('сделок')} · E {e if e is not None else '—'}R · "
            f"Win {w if w is not None else '—'}% → {к.get('вердикт')}")
        if к.get("причина"):
            строки.append(f"   {к['причина']}")
    строки += ["", "⚠️ БУМАГА/ИЗУЧИТЬ · без плеча · это аналитика, не сигнал",
               f"Лимит {watchlist.ЛИМИТ} инструментов. Управление — в мини-аппе."]
    await сообщение.answer("\n".join(строки))


async def команда_subscribe(сообщение) -> None:
    ст = подписчики.статус_подписки(сообщение.chat.id)
    if ст["тариф"] == "trial":
        await сообщение.answer(
            f"У тебя активный trial — осталось {ст['дней_осталось']} дн. "
            f"Подписка Pro: 5000₽/мес. Оплата по QR DEXI — пришлю реквизиты "
            f"по запросу владельцу (@Арт).")
    elif ст["тариф"] == "pro":
        await сообщение.answer("Подписка Pro активна.")
    else:
        await сообщение.answer(
            "Trial закончился. Подписка Pro: 5000₽/мес, оплата по QR DEXI — "
            "напиши владельцу (@Арт) для активации.")


async def команда_next(сообщение) -> None:
    """⚡ Следующий сигнал: первая монета со сценарием из меню пользователя."""
    доступные = подписчики.доступные_монеты(сообщение.chat.id)
    for монета in доступные:
        сценарий = ux_мира.сценарий_для_монеты(ux_мира.СИМВОЛЫ[монета])
        if сценарий:
            подписчики.запомнить_сигнал(сообщение.chat.id, сценарий)
            await отправить_карточку(сообщение.chat.id, сценарий)
            return
    await сообщение.answer(
        "Сейчас нет готовых точек входа ни по одной монете. "
        "Проверь позже через /start или /digest.",
        reply_markup=кнопки_меню_монет(сообщение.chat.id))


async def команда_app(сообщение) -> None:
    """INV-038: настоящее Telegram WebApp (открывается внутри Telegram)."""
    from aiogram.types import (InlineKeyboardButton, InlineKeyboardMarkup,
                               WebAppInfo)
    await сообщение.answer(
        "⚡ Hermes Invest Signals — приложение внутри Telegram:\n"
        "· Рынок: 8 монет + акции, поиск, sparkline, «Перспективные»;\n"
        "· Сигнал: таймфреймы 15m/1h/4h/1D, карточка, SL/TP;\n"
        "· Аналитика: живой график и карта ликвидаций ×20/×50/×100;\n"
        "· Профиль: тема, язык, сигналы в чат;\n"
        "· Настройки: риск до 3%, частота, биржа.\n"
        "БУМАГА/ИЗУЧИТЬ · без плеча · не финсовет",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⚡ Открыть приложение",
                                 web_app=WebAppInfo(url=АДРЕС_МИНИ_АППА))]]))


async def main() -> None:
    from aiogram import Bot
    from aiogram.types import BotCommand
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    бот = Bot(token=токен())
    дп = сборка_диспетчера()
    # INV-038: нативное меню убрано — навигация только через reply-клавиатуру
    # и inline-кнопки мини-аппа. Команд «три линии» нет.
    await бот.set_my_commands([])
    try:
        await asyncio.to_thread(меню_вебапп)
    except Exception as е:  # noqa: BLE001 — не роняем бота из-за кнопки меню
        print(f"меню WebApp не установлено: {type(е).__name__}: {е}"[:160], flush=True)

    планировщик = AsyncIOScheduler(timezone=МСК)

    async def задача_digest():
        текст = await asyncio.to_thread(собрать_отчёт)
        await разослать(текст)

    async def задача_алерты():
        # алерты считаются от волатильности/деривативов — данные акций не нужны
        # INV-046: 8+ с синхронной работы — только в потоке, иначе бот замирает
        с = await asyncio.to_thread(lambda: аналитика.сводка("BTCUSDT", с_акциями=False))
        for а in с["п11_алерты"]:
            if not алерт_отправлять(а):
                continue
            сохранить_алерт(а["тип"], а["текст"])
            await разослать(f"⚠️ Алерт ({а['тип']}): {а['текст']}\n"
                            f"{сигналы.ДИСКЛЕЙМЕР}")

    async def задача_рассылка_карточек():
        """INV-030/032: карточки-сигналы подписчикам с учётом частоты/тарифа.

        Для каждого подписчика — первая монета со сценарием, прошедшим фильтр
        частоты. Trial-напоминание за 2 дня — здесь же.
        """
        for зап in подписчики.все_активные():
            ид = зап.get("telegram_id")
            try:
                ид_число = int(ид)
            except (TypeError, ValueError):
                continue
            напоминание = подписчики.напоминание_о_trial(ид)
            if напоминание:
                try:
                    await бот.send_message(ид_число, напоминание)
                except Exception as е:
                    print(f"напоминание {ид}: {type(е).__name__} {str(е)[:60]}")
            доступные = подписчики.доступные_монеты(ид)
            for монета in доступные:
                сценарий = ux_мира.сценарий_для_монеты(ux_мира.СИМВОЛЫ[монета])
                if not сценарий:
                    continue
                if not ux_мира.фильтр_частоты(сценарий, зап, доступные):
                    continue
                try:
                    await отправить_карточку(ид_число, сценарий, бот=бот,
                                             сохранить_историю=ид)
                    break
                except Exception as е:
                    print(f"карточка {ид}: {type(е).__name__} {str(е)[:60]}")

    for ч, м in РАСПИСАНИЕ:
        планировщик.add_job(задача_digest, "cron", hour=ч, minute=м,
                            id=f"digest_{ч:02d}{м:02d}")
    планировщик.add_job(задача_алерты, "interval", minutes=15, id="алерты")
    планировщик.add_job(задача_рассылка_карточек, "cron", hour=10, minute=0,
                        id="карточки_10")
    планировщик.add_job(задача_рассылка_карточек, "cron", hour=16, minute=0,
                        id="карточки_16")
    планировщик.start()

    print(f"бот запущен: {datetime.now(МСК).isoformat(timespec='seconds')} МСК")
    print("расписание:", РАСПИСАНИЕ,
          "| алерты: каждые 15 мин (критические всегда, остальные 10–21 МСК)",
          "| карточки подписчикам: 10:00, 16:00 МСК")
    # INV-046: drop_pending_updates=False — не терять накопленное; polling_timeout=10 —
    # короткий long-poll, чтобы новые сообщения брались без задержки при занятом воркере.
    await дп.start_polling(бот, polling_timeout=10, handle_signals=True)


if __name__ == "__main__":
    asyncio.run(main())
