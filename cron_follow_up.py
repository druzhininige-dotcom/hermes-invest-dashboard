#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""cron_follow_up.py — INV-053 ШАГ 2: проверка активных сигналов TP/SL/24ч.

Запуск по расписанию каждые 15 минут (systemd timer `hermes-signals-track`):
    python -X utf8 cron_follow_up.py

Что делает:
1. берёт цены по тикерам из active_signals.json (крипта — биржи, акции — Т-Инвестиции);
2. закрывает дошедшие до TP/SL и истёкшие по 24 часам;
3. пишет уведомление человеку, который взял сигнал;
4. по lost/expired собирает разбор ошибки (ШАГ 4).

Без активных сигналов выходит сразу — cron не должен тратить сеть зря.
Ничего не печатает с секретами: только тикеры, статусы и счётчики.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

КОРЕНЬ = Path(__file__).resolve().parent
sys.path.insert(0, str(КОРЕНЬ))

import follow_up as С  # noqa: E402

ЖУРНАЛ = КОРЕНЬ / "журнал"
ЛОГ = ЖУРНАЛ / "cron_follow_up.log"

# Группа «Крипта ИИ»: туда идут ТОЛЬКО положительные (won) сработавшие сигналы.
# Решение владельца 18.12.2026: «1 только won».
# Бот @hermes_invest_vl_bot в группу НЕ добавлен (Telegram: chat not found) —
# шлём токеном бота-участника группы (KRIPTA_BOT_TOKEN / LIDAI_BOT_TOKEN).
ГРУППА = -5503668698
ТОКЕН_ГРУППЫ_ENV = ("KRIPTA_BOT_TOKEN", "LIDAI_BOT_TOKEN")


def цена_тикера(тикер: str) -> float | None:
    """Цена по тикеру: крипта — через биржи, акции — через Т-Инвестиции."""
    если_крипта = f"{тикер}USDT"
    try:
        import биржи
        т = биржи.тикер_24ч(если_крипта)
        цена = (т or {}).get("цена") or (т or {}).get("last")
        if цена:
            return float(цена)
    except Exception as е:  # noqa: BLE001 — биржа недоступна, пробуем акции
        отметить_лог(f"биржа {тикер}: {type(е).__name__}")
    try:
        import тинькофф
        к = тинькофф.котировка(тикер)
        if (к or {}).get("цена"):
            return float(к["цена"])
    except Exception as е:  # noqa: BLE001
        отметить_лог(f"тикер {тикер}: {type(е).__name__}")
    return None


def отметить_лог(строка: str) -> None:
    from datetime import datetime, timezone
    ЖУРНАЛ.mkdir(parents=True, exist_ok=True)
    отметка = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with ЛОГ.open("a", encoding="utf-8") as ф:
        ф.write(f"{отметка} {строка}\n")


def контекст_сигнала(тикер: str) -> dict:
    """Индикаторы для разбора ошибки: RSI сейчас и тренд (ШАГ 4.1).

    Сеть может не ответить — тогда пустой словарь, и разбор честно скажет
    «данных нет», а не выдумает причину.
    """
    try:
        import аналитика
        символ = f"{тикер}USDT" if not тикер.isalpha() or тикер.isupper() else тикер
        с = аналитика.сводка(символ=символ, с_акциями=False)
        та = с.get("п2_ta") or {}
        вола = с.get("п6_волатильность") or {}
        return {
            "rsi_после": та.get("rsi14"),
            "объём_к_медиане": вола.get("объём_последний_к_медиане"),
            "тренд": (с.get("п4_multitf") or {}).get("вывод"),
        }
    except Exception:  # noqa: BLE001
        return {}


def отправить(кому: int | str, текст: str, ответ_на: int | None = None) -> None:
    """Отправить сообщение владельцу сигнала через того же бота.

    ответ_на — id сообщения с сигналом: тогда результат приходит ОТВЕТОМ
    на тот самый сигнал (INV-054), и человек видит связку в одном месте.
    """
    try:
        from aiogram import Bot
        # Имя модуля меняли с «бот_сигналов.py» на «bot_signals.py» — импорт
        # остался кириллическим и падал молча (33 закрытых сигнала без
        # уведомлений). Пробуем оба имени, чтобы переименование не ломало.
        try:
            from bot_signals import токен
        except ImportError:
            from бот_сигналов import токен
    except Exception as е:  # noqa: BLE001
        отметить_лог(f"бот недоступен: {type(е).__name__}")
        return

    async def _шлём() -> None:
        бот = Bot(token=токен())
        try:
            # reply_parameters — современный aiogram 3; если сообщение
            # удалено, падает — тогда шлём без ответа, не теряя уведомление.
            if ответ_на:
                try:
                    from aiogram.types import ReplyParameters
                    await бот.send_message(int(кому), текст,
                                           reply_parameters=ReplyParameters(
                                               message_id=int(ответ_на)))
                    return
                except Exception as е:  # noqa: BLE001
                    отметить_лог(f"reply {ответ_на} не вышел: {type(е).__name__}")
            await бот.send_message(int(кому), текст)
        except Exception as е:  # noqa: BLE001
            отметить_лог(f"send {кому}: {type(е).__name__} {str(е)[:80]}")
        finally:
            await бот.session.close()

    asyncio.run(_шлём())


def _токен_группы() -> str | None:
    """Токен бота, который реально сидит в группе «Крипта ИИ».

    @hermes_invest_vl_bot в группу не добавлен (chat not found), там
    @lidai_igaming_bot / @lidai_leads1_bot. Значения не печатаются.
    """
    try:
        стр = (КОРЕНЬ / ".env").read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return None
    for имя in ТОКЕН_ГРУППЫ_ENV:
        for с in стр:
            if с.startswith(имя + "="):
                з = с.split("=", 1)[1].strip().strip('"').strip("'")
                if з:
                    return з
    return None


def отправить_в_группу(текст: str) -> None:
    """Положительный (won) сигнал — в группу «Крипта ИИ».

    Решение владельца 18.12.2026: туда идут ТОЛЬКО won, остальные статусы
    (lost/expired) — по-прежнему только автору сигнала.
    Если отправка упала (бота нет в группе, сеть) — пишем в лог и не роняем
    прогон: уведомление автору уже ушло.
    """
    ток = _токен_группы()
    if not ток:
        отметить_лог("группа: нет токена (KRIPTA_BOT_TOKEN/LIDAI_BOT_TOKEN)")
        return
    try:
        from aiogram import Bot
    except Exception as е:  # noqa: BLE001
        отметить_лог(f"группа: бот недоступен {type(е).__name__}")
        return

    async def _шлём() -> None:
        бот = Bot(token=ток)
        try:
            await бот.send_message(ГРУППА, текст)
        except Exception as е:  # noqa: BLE001
            отметить_лог(f"группа {ГРУППА}: {type(е).__name__} {str(е)[:80]}")
        finally:
            await бот.session.close()

    asyncio.run(_шлём())


def прогон() -> dict:
    актив = С.активные()
    if not актив:
        отметить_лог("нет активных сигналов — выход")
        return {"проверено": 0, "закрыто": 0, "события": []}

    тикеры = sorted({с["ticker"] for с in актив})
    цены = {т: цена_тикера(т) for т in тикеры}
    нет_цены = [т for т, ц in цены.items() if ц is None]
    if нет_цены:
        отметить_лог(f"нет цены: {', '.join(нет_цены)}")

    события = С.проверить({т: ц for т, ц in цены.items() if ц is not None})
    закрытые = []

    for соб in события:
        if соб["статус"] == "active" or not соб["текст"]:
            continue
        сигнал = соб["сигнал"]
        текст = соб["текст"]
        # ШАГ 4: разбор для lost/expired — сразу в том же проходе
        if соб["статус"] in ("lost", "expired"):
            # контекст момента сигнала уже сохранён — доливаем только «что стало»
            контекст = dict(сигнал.get("контекст") or {})
            for ключ, знач in контекст_сигнала(сигнал["ticker"]).items():
                if знач is not None:
                    контекст.setdefault(ключ, знач)
            р = С.разбор_ошибки(сигнал, контекст)
            сигнал["разбор"] = р
            текст = f"{текст}\n\n{С.текст_разбора(р)}"
        # Бумага: результат в деньгах «если бы купили на $1 000» (шаг 3.1–3.3).
        # Боевой сигнал идёт прежним текстом — его формулировку не трогаем.
        if сигнал.get("paper"):
            текст = С.текст_результата(сигнал)
            if соб["статус"] in ("lost", "expired") and сигнал.get("разбор"):
                текст = f"{текст}\n\n{С.текст_разбора(сигнал['разбор'])}"
        отправить(сигнал["telegram_id"], текст, сигнал.get("message_id"))
        # Решение владельца 18.12.2026: в группу «Крипта ИИ» — ТОЛЬКО won.
        if соб["статус"] == "won":
            отправить_в_группу(текст)
        закрытые.append({"signal_id": сигнал["signal_id"], "status": соб["статус"],
                         "result_R": сигнал["result_R"]})
        отметить_лог(f"{сигнал['ticker']} {соб['статус']} {сигнал['result_R']:+}R")

    итог = {"проверено": len(события), "закрыто": len(закрытые), "события": закрытые}
    отметить_лог(f"итог: проверено {итог['проверено']}, закрыто {итог['закрыто']}")
    return итог


def main() -> int:
    итог = прогон()
    print(json.dumps(итог, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
