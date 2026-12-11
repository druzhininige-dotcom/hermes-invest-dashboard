"""Точная эмуляция обработки /stats: вызываем НАСТОЯЩИЙ обработчик из бота.

Почему журнал молчит: бот не логирует обычные сообщения, только systemd пишет
старт/стоп. Поэтому «нет в журнале» ≠ «не вызывалось». Проверяем вызовом.

Что делает:
  1. читает настоящий bot_signals.py и вытаскивает диспетчер (по глобальному имени);
  2. находит обработчики команд /stats /history /risk_test /audit ТЕМ ЖЕ способом,
     что aiogram (фильтры в FilterObject.callback);
  3. вызывает каждый обработчик с поддельными message/chat — так же, как aiogram;
  4. печатает: сработал / упал с traceback / не нашёлся.

Ничего не отправляет в Telegram: message поддельный, методы send_* подменены.
Живой бот не тревожится — getUpdates не используется.

Запуск:
  curl -s https://druzhininige-dotcom.github.io/hermes-invest-dashboard/check_handlers.py -o /tmp/ch.py && cd /opt/hermes/app && PYTHONPATH=/opt/hermes/app /opt/hermes/venv/bin/python -X utf8 /tmp/ch.py
"""
import asyncio
import importlib
import io
import os
import sys
import traceback

sys.path.insert(0, "/opt/hermes/app")
ЦЕЛИ = ("stats", "history", "risk_test", "audit")


class ПоддельныйЧат:
    id = 522298953
    type = "private"

    async def send_message(self, *а, **к):
        print("    [в чат]:", str(к.get("text") or (а[0] if а else ""))[:120].replace("\n", " | "))
        return True


class ПоддельныйБот:
    async def send_message(self, *а, **к):
        return await ПоддельныйЧат().send_message(*а, **к)

    async def __getattr__(self, имя):
        async def пусто(*а, **к):
            return True
        return пусто


class ПоддельноеСообщение:
    def __init__(self, текст: str):
        self.text = текст
        self.chat = ПоддельныйЧат()
        self.bot = ПоддельныйБот()
        self.from_user = type("U", (), {"id": 522298953, "username": "owner", "first_name": "Арт"})()
        self.message_id = 1
        self.date = None

    async def answer(self, текст, **к):
        return await self.chat.send_message(text=текст)

    async def reply(self, текст, **к):
        return await self.chat.send_message(text=текст)

    async def edit_text(self, текст, **к):
        return await self.chat.send_message(text=текст)


def команды_обработчика(обр) -> list[str]:
    """Имена команд из фильтров обработчика.

    aiogram 3.31: .filters = [FilterObject(callback=Command(...)), ...] — список,
    а имена лежат в элементе.callback.commands. Более старые сборки отдают
    FilterObject напрямую со своим .callback. Разбираем обе формы.
    """
    фильтр = getattr(обр, "filters", None)
    if фильтр is None:
        return []
    элементы = list(фильтр) if isinstance(фильтр, (list, tuple)) else [фильтр]
    имена = []
    for э in элементы:
        имена.extend(getattr(э, "commands", None) or [])
        for ветка in ("callback", "call"):
            вызов = getattr(э, ветка, None)
            if вызов is not None:
                имена.extend(getattr(вызов, "commands", None) or [])
    return имена


async def main() -> int:
    проблем = 0
    print("=== 1. загрузка настоящего bot_signals ===")
    try:
        м = importlib.import_module("bot_signals")
    except Exception:
        print("ИМПОРТ УПАЛ:")
        traceback.print_exc(file=sys.stdout)
        return 1
    # диспетчер живёт ЛОКАЛЬНО в сборка_диспетчера(), в модуле его нет —
    # собираем так же, как это делает main() бота
    try:
        дп = м.сборка_диспетчера()
    except Exception:
        print("СБОРКА ДИСПЕТЧЕРА УПАЛА:")
        traceback.print_exc(file=sys.stdout)
        return 1
    if дп is None:
        print("сборка_диспетчера вернула пусто")
        return 1
    print(f"диспетчер найден, обработчиков: {len(дп.message.handlers)}")

    print("\n=== 2. вызов настоящих обработчиков ===")
    найдено = {}
    for обр in дп.message.handlers:
        for к in команды_обработчика(обр):
            if к in ЦЕЛИ:
                найдено[к] = обр
    print("найдены команды:", sorted(найдено) or "ни одной")

    for к in ЦЕЛИ:
        print(f"\n--- /{к} ---")
        обр = найдено.get(к)
        if обр is None:
            print("  НЕ НАЙДЕН")
            проблем += 1
            continue
        try:
            р = обр.callback(ПоддельноеСообщение(f"/{к}"))
            if asyncio.iscoroutine(р):
                await р
            print("  вызван без ошибок")
        except Exception:
            print("  УПАЛ:")
            traceback.print_exc(file=sys.stdout)
            проблем += 1

    print(f"\nИТОГ: проблем: {проблем}")
    return 0 if проблем == 0 else 1


if __name__ == "__main__":
    asyncio.run(main())
