import asyncio
import logging
from urllib.parse import urlencode
from weakref import WeakValueDictionary

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup, User
from aiogram.utils.deep_linking import create_start_link
from aiogram.utils.formatting import Text, TextLink, as_list

from santa.games import MIN_DRAW_PARTICIPANTS, GameError, GameView, Games, draw_requirement
from santa.keyboards import action_button, action_keyboard
from santa.models import GameStatus


STATUS_TEXT = {
    GameStatus.REGISTRATION: "Идёт регистрация",
    GameStatus.DRAWN: "Жеребьёвка прошла",
    GameStatus.FINISHED: "Игра завершена",
}
logger = logging.getLogger(__name__)
card_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


def participant_name(name: str, username: str | None) -> str:
    name = " ".join(name.split())[:100]
    return f"{name} (@{username})" if username else name


async def game_card_content(bot: Bot, view: GameView) -> tuple[Text, InlineKeyboardMarkup]:
    game = view.game
    lines: list[str | Text] = [f"🎁 {game.title}", STATUS_TEXT[game.status], f"Участников: {view.participant_count}"]
    navigation = [action_button("Участники", "roster", game.id)]
    buttons = [navigation]

    if view.is_owner:
        lines.extend([
            "",
            "Меню организатора",
            f"Ответили на вопрос о пожеланиях: {view.answered_count} из {view.participant_count}",
        ])
        navigation.append(action_button("Обновить", "refresh", game.id))
        if game.status == GameStatus.REGISTRATION:
            if view.participant_count < MIN_DRAW_PARTICIPANTS:
                lines.append(draw_requirement(view.participant_count))
            invite = await create_start_link(bot, game.invite_code)
            share = urlencode({"url": invite, "text": f"Тайный Санта · {game.title}"})
            lines.extend(["", TextLink(invite, url=invite), f"Код для /join: {game.invite_code}"])
            buttons.append([
                InlineKeyboardButton(text="Скопировать ссылку", copy_text=CopyTextButton(text=invite)),
                InlineKeyboardButton(text="Поделиться", url=f"https://t.me/share/url?{share}"),
            ])
            if view.participant is None:
                buttons.append([InlineKeyboardButton(text="Вступить самому", url=invite)])
            buttons.append([action_button("Провести жеребьёвку", "draw", game.id)])
        elif game.status == GameStatus.DRAWN:
            buttons.append([action_button("Повторить недоставленные сообщения", "draw", game.id)])
        if game.status != GameStatus.FINISHED:
            buttons.append([action_button("Завершить игру", "finish", game.id)])

    if view.participant is not None:
        if game.status == GameStatus.REGISTRATION:
            label = "Добавить пожелания" if view.participant.wishlist is None else "Изменить пожелания"
            buttons.append([action_button(label, "wish", game.id)])
        elif view.participant.recipient_id is not None:
            buttons.append([action_button("Показать результат", "result", game.id)])

    return as_list(*lines), InlineKeyboardMarkup(inline_keyboard=buttons)


async def edit_card(
    bot: Bot, tg_id: int, message_id: int, text: str | Text, markup: InlineKeyboardMarkup | None
) -> None:
    content = text if isinstance(text, Text) else Text(text)
    try:
        await bot.edit_message_text(chat_id=tg_id, message_id=message_id, reply_markup=markup, **content.as_kwargs())
    except TelegramBadRequest as error:
        if "message is not modified" not in error.message.lower():
            raise


async def post_game_card(
    bot: Bot, tg_id: int, game_id: int, games: Games, *, edit_message_id: int | None = None
) -> None:
    async with card_locks.setdefault(game_id, asyncio.Lock()):
        view = await games.view(game_id, tg_id)
        if edit_message_id is not None and not view.is_owner:
            raise GameError("Меню доступно организатору игры.")
        text, markup = await game_card_content(bot, view)
        if edit_message_id is not None:
            try:
                await edit_card(bot, tg_id, edit_message_id, text, markup)
            except TelegramBadRequest:
                pass  # The original message might have become unavailable.
            else:
                await games.remember_owner_card(game_id, edit_message_id)
                return
        message = await bot.send_message(chat_id=tg_id, reply_markup=markup, **text.as_kwargs())
        if view.is_owner:
            await games.remember_owner_card(game_id, message.message_id)


async def refresh_owner_card(bot: Bot, games: Games, game_id: int, joined: User | None = None) -> None:
    async with card_locks.setdefault(game_id, asyncio.Lock()):
        owner_tg_id = await games.owner_tg_id(game_id)
        if owner_tg_id is None:
            return
        view = await games.view(game_id, owner_tg_id)
        message_id = view.game.owner_card_message_id
        if message_id is not None:
            try:
                text, markup = await game_card_content(bot, view)
                await edit_card(bot, owner_tg_id, message_id, text, markup)
            except TelegramAPIError as error:
                logger.warning("Не обновлена карточка игры %s (%s)", game_id, type(error).__name__)

        if joined is not None and joined.id != owner_tg_id:
            try:
                name = participant_name(joined.first_name, joined.username)
                await bot.send_message(
                    owner_tg_id,
                    f"Новый участник игры «{view.game.title}»: {name}\nУчастников: {view.participant_count}",
                    reply_markup=action_keyboard("Посмотреть участников", "roster", game_id),
                )
            except TelegramAPIError as error:
                logger.warning("Не отправлено уведомление о вступлении в игру %s (%s)", game_id, type(error).__name__)
