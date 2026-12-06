import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.fsm.storage.memory import SimpleEventIsolation
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, BotCommandScopeAllPrivateChats
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from santa.config import bot_token, database_url
from santa.games import Games
from santa.handlers import manage, private


async def configure_commands(bot: Bot) -> None:
    await bot.set_my_commands(
        [BotCommand(command=command, description=description) for command, description in (
            ("games", "Мои игры"),
            ("join", "Вступить по коду"),
            ("newgame", "Создать игру"),
            ("help", "Как играть"),
        )],
        scope=BotCommandScopeAllPrivateChats(),
    )
    await bot.delete_my_commands(scope=BotCommandScopeAllGroupChats())


async def main() -> None:
    token = bot_token()
    engine = create_async_engine(database_url(), pool_pre_ping=True, pool_recycle=1800,
                                 isolation_level="READ COMMITTED")
    dispatcher = Dispatcher(events_isolation=SimpleEventIsolation())
    dispatcher.include_routers(manage.router, private.router)
    games = Games(async_sessionmaker(engine, expire_on_commit=False))

    try:
        async with Bot(token, default=DefaultBotProperties(link_preview_is_disabled=True)) as bot:
            await bot.delete_webhook(drop_pending_updates=False)
            await configure_commands(bot)
            await dispatcher.start_polling(bot, games=games, close_bot_session=False, tasks_concurrency_limit=50)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    asyncio.run(main())
