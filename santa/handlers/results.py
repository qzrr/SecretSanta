from aiogram import Bot

from santa.games import Result
from santa.keyboards import action_keyboard


async def send_result(bot: Bot, result: Result) -> None:
    recipient = result.recipient_name
    if result.recipient_username:
        recipient += f" (@{result.recipient_username})"
    await bot.send_message(
        result.giver_tg_id,
        f"🎁 {result.title} · {result.code}\n\n"
        f"Вы дарите подарок: {recipient}\n\n"
        f"Пожелания: {result.wishlist or 'не указаны'}",
        protect_content=True,
        reply_markup=action_keyboard("Показать ещё раз", "result", result.game_id),
    )
