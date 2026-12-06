import asyncio
import logging

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from santa.games import MIN_DRAW_PARTICIPANTS, GameError, Games, draw_requirement
from santa.handlers.cards import edit_card, participant_name, post_game_card, refresh_owner_card
from santa.handlers.results import send_result
from santa.keyboards import GameAction, MenuAction, RosterPage, action_button, action_keyboard, main_menu
from santa.models import GameStatus


router = Router(name="manage")
router.message.filter(F.chat.type == ChatType.PRIVATE, F.from_user)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)
logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 80
ROSTER_PAGE_SIZE = 10
WISHLIST_LABEL = {
    "pending": "ещё не ответил(а)",
    "skipped": "без пожеланий",
    "submitted": "пожелания заполнены",
}


class NewGame(StatesGroup):
    title = State()


async def create_game(message: Message, title: str, bot: Bot, games: Games, state: FSMContext) -> None:
    title = title.strip()
    if not title or len(title) > MAX_TITLE_LENGTH:
        await message.answer(f"Введите название игры длиной от 1 до {MAX_TITLE_LENGTH} символов.")
        return
    try:
        game = await games.create(title, message.from_user)
    except GameError as error:
        await message.answer(str(error))
        return
    await state.clear()
    await message.answer("Игра создана.", reply_markup=await main_menu(games, message.from_user.id))
    await post_game_card(bot, message.from_user.id, game.id, games)


@router.message(F.text == MenuAction.NEW_GAME)
@router.message(Command("newgame"))
async def new_game(
    message: Message, bot: Bot, games: Games, state: FSMContext, command: CommandObject | None = None
) -> None:
    await state.clear()
    await state.set_state(NewGame.title)
    if command and command.args:
        await create_game(message, command.args, bot, games, state)
        return
    await message.answer(
        "Как назовём игру? Отправьте название одним сообщением. /cancel — отменить.",
        reply_markup=await main_menu(games, message.from_user.id),
    )


@router.message(NewGame.title, F.text, ~F.text.startswith("/"), ~F.text.in_(MenuAction))
async def save_game_title(message: Message, bot: Bot, games: Games, state: FSMContext) -> None:
    await create_game(message, message.text, bot, games, state)


@router.message(NewGame.title, ~F.text)
async def game_title_requires_text(message: Message) -> None:
    await message.answer("Отправьте название игры текстом или нажмите /cancel.")


@router.callback_query(GameAction.filter(F.action == "refresh"))
async def refresh(query: CallbackQuery, callback_data: GameAction, bot: Bot, games: Games) -> None:
    try:
        await post_game_card(bot, query.from_user.id, callback_data.game_id, games,
                             edit_message_id=query.message.message_id)
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return
    await query.answer("Обновлено")


async def show_roster(
    query: CallbackQuery, bot: Bot, games: Games, game_id: int, page: int, *, edit: bool = False
) -> None:
    tg_id = query.from_user.id
    try:
        view = await games.view(game_id, tg_id)
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return

    last_page = max(0, (view.participant_count - 1) // ROSTER_PAGE_SIZE)
    page = max(0, min(page, last_page))
    entries = await games.roster(game_id, tg_id, page * ROSTER_PAGE_SIZE, ROSTER_PAGE_SIZE)
    lines = [
        f"Участники игры «{view.game.title}»",
        f"Всего: {view.participant_count}",
    ]
    if view.is_owner:
        lines.append(f"Ответили на вопрос о пожеланиях: {view.answered_count} из {view.participant_count}")
    lines.append("")
    if entries:
        if last_page:
            lines.append(f"Страница {page + 1} из {last_page + 1}")
        if view.is_owner:
            lines.extend(
                f"• {participant_name(entry.name, entry.username)} — {WISHLIST_LABEL[entry.wishlist_status]}"
                for entry in entries
            )
        else:
            lines.extend(f"• {participant_name(entry.name, None)}" for entry in entries)
    else:
        lines.append("Пока никто не вступил.")

    navigation = []
    if page > 0:
        navigation.append(InlineKeyboardButton(text="Назад", callback_data=RosterPage(game_id=game_id, page=page - 1).pack()))
    navigation.append(InlineKeyboardButton(text="Обновить", callback_data=RosterPage(game_id=game_id, page=page).pack()))
    if page < last_page:
        navigation.append(InlineKeyboardButton(text="Дальше", callback_data=RosterPage(game_id=game_id, page=page + 1).pack()))
    buttons = [navigation]
    if view.is_owner and view.game.status == GameStatus.REGISTRATION:
        if view.participant_count < MIN_DRAW_PARTICIPANTS:
            lines.extend(["", draw_requirement(view.participant_count)])
        buttons.append([action_button("Провести жеребьёвку", "draw", game_id)])
    markup = InlineKeyboardMarkup(inline_keyboard=buttons)
    text = "\n".join(lines)
    await query.answer()
    if edit:
        await edit_card(bot, tg_id, query.message.message_id, text, markup)
    else:
        await bot.send_message(tg_id, text, reply_markup=markup)


@router.callback_query(GameAction.filter(F.action == "roster"))
async def roster(query: CallbackQuery, callback_data: GameAction, bot: Bot, games: Games) -> None:
    await show_roster(query, bot, games, callback_data.game_id, 0)


@router.callback_query(RosterPage.filter())
async def roster_page(query: CallbackQuery, callback_data: RosterPage, bot: Bot, games: Games) -> None:
    await show_roster(query, bot, games, callback_data.game_id, callback_data.page, edit=True)


@router.callback_query(GameAction.filter(F.action == "draw"))
async def draw(query: CallbackQuery, callback_data: GameAction, bot: Bot, games: Games) -> None:
    game_id = callback_data.game_id
    tg_id = query.from_user.id
    try:
        first_draw = await games.draw(game_id, tg_id)
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return

    await query.answer()
    if first_draw:
        await refresh_owner_card(bot, games, game_id)
        await bot.send_message(
            tg_id, "Жеребьёвка прошла. Отправляю результаты участникам в личку.",
            reply_markup=await main_menu(games, tg_id),
        )

    pending = await games.pending_results(game_id)
    failed = 0
    for result in pending:
        try:
            try:
                await send_result(bot, result)
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
                await send_result(bot, result)
        except TelegramAPIError as error:
            failed += 1
            logger.warning("Не доставлен результат игры %s (%s)", game_id, type(error).__name__)
        else:
            await games.mark_notified(result.participant_id)

    if failed:
        await bot.send_message(
            tg_id,
            f"Не удалось доставить сообщений: {failed}. Участники могут открыть результаты через /games.",
            reply_markup=action_keyboard("Повторить отправку", "draw", game_id),
        )
    elif pending:
        await bot.send_message(tg_id, "Все результаты отправлены в личные сообщения.")
    else:
        await bot.send_message(tg_id, "Все результаты этой игры уже отправлены.")


@router.callback_query(GameAction.filter(F.action == "finish"))
async def finish(query: CallbackQuery, callback_data: GameAction, bot: Bot, games: Games) -> None:
    tg_id = query.from_user.id
    try:
        await games.finish(callback_data.game_id, tg_id)
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return
    await query.answer()
    await refresh_owner_card(bot, games, callback_data.game_id)
    await bot.send_message(
        tg_id, "Игра завершена. Все готовые результаты доступны через /games.",
        reply_markup=await main_menu(games, tg_id),
    )
