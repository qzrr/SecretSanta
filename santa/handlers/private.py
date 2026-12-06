import re

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from santa.games import CODE_LENGTH, MAX_WISHLIST_LENGTH, GameError, GameView, Games
from santa.handlers.cards import post_game_card, refresh_owner_card
from santa.handlers.results import send_result
from santa.keyboards import GameAction, MenuAction, action_button, action_keyboard, main_menu
from santa.models import Game, GameStatus


router = Router(name="private")
router.message.filter(F.chat.type == ChatType.PRIVATE, F.from_user)
router.callback_query.filter(F.message.chat.type == ChatType.PRIVATE)


class Wishlist(StatesGroup):
    text = State()


class JoinGame(StatesGroup):
    code = State()


async def prompt_for_wishlist(message: Message, game: Game, state: FSMContext, games: Games) -> None:
    await state.set_data({"game_id": game.id})
    await state.set_state(Wishlist.text)
    await message.answer(f"Игра «{game.title}» · {game.invite_code}\n\n"
                         f"Что вы хотели бы получить? Отправьте текст до {MAX_WISHLIST_LENGTH} символов.\n"
                         "/skip — играть без пожеланий, /cancel — выйти из редактирования.",
                         reply_markup=await main_menu(games, message.chat.id))


async def join_game(message: Message, code: str, bot: Bot, games: Games, state: FSMContext) -> None:
    code = code.strip().upper()
    if not re.fullmatch(rf"[A-Z0-9]{{{CODE_LENGTH}}}", code):
        await message.answer(f"Введите код из {CODE_LENGTH} символов или откройте ссылку от организатора.")
        return
    try:
        game, participant, is_new = await games.join(code, message.from_user)
    except GameError as error:
        await message.answer(str(error))
        return

    await state.clear()
    if participant.recipient_id is not None:
        await message.answer("Ваш результат уже готов.",
                             reply_markup=action_keyboard("Показать результат", "result", game.id))
    elif game.status == GameStatus.FINISHED:
        await message.answer("Эта игра завершена.")
    elif participant.wishlist is not None:
        status = "Ваши пожелания сохранены." if participant.wishlist else "Вы выбрали участие без пожеланий."
        await message.answer(f"Вы уже участвуете. {status}",
                             reply_markup=action_keyboard("Изменить пожелания", "wish", game.id))
    else:
        try:
            await message.answer(
                "Вы участвуете в игре!",
                reply_markup=action_keyboard("Добавить пожелания", "wish", game.id),
            )
            await prompt_for_wishlist(message, game, state, games)
        finally:
            if is_new:
                await refresh_owner_card(bot, games, game.id, joined=message.from_user)


@router.message(CommandStart(
    deep_link=True, magic=F.args.startswith("join_") | F.args.regexp(rf"[A-Za-z0-9]{{{CODE_LENGTH}}}\Z")
))
@router.message(F.text == MenuAction.JOIN)
@router.message(Command("join"))
async def join(
    message: Message, bot: Bot, games: Games, state: FSMContext, command: CommandObject | None = None
) -> None:
    if not command or not command.args:
        await state.clear()
        await state.set_state(JoinGame.code)
        await message.answer("Отправьте код из приглашения. /cancel — отменить.",
                             reply_markup=await main_menu(games, message.from_user.id))
        return
    code = command.args.removeprefix("join_") if command.command.lower() == "start" else command.args
    await join_game(message, code, bot, games, state)


@router.message(JoinGame.code, F.text, ~F.text.startswith("/"), ~F.text.in_(MenuAction))
async def join_by_code(message: Message, bot: Bot, games: Games, state: FSMContext) -> None:
    await join_game(message, message.text, bot, games, state)


@router.message(CommandStart())
@router.message(Command("help"))
@router.message(F.text == MenuAction.HELP)
async def help_message(message: Message, games: Games) -> None:
    await message.answer(
        "🎅 Тайный Санта\n\n"
        "«Создать игру» — получить приглашение для участников\n"
        "«Вступить» — присоединиться по коду из приглашения\n"
        "«Мои игры» — участники, пожелания и результаты",
        reply_markup=await main_menu(games, message.from_user.id),
    )


@router.message(Command("games"))
@router.message(F.text == MenuAction.GAMES)
async def my_games(message: Message, games: Games) -> None:
    views = await games.for_user(message.from_user.id)
    if not views:
        await message.answer("У вас пока нет игр. Создайте игру или вступите по коду.",
                             reply_markup=await main_menu(games, message.from_user.id))
        return
    await send_game_list(message, views, "Ваши игры")


@router.message(F.text == MenuAction.DRAW)
async def draw_menu(message: Message, bot: Bot, games: Games) -> None:
    tg_id = message.from_user.id
    views = [view for view in await games.for_user(tg_id)
             if view.is_owner and view.game.status == GameStatus.REGISTRATION]
    if not views:
        await message.answer("У вас нет игр с открытой регистрацией. Результаты доступны в «Моих играх».",
                             reply_markup=await main_menu(games, tg_id))
    elif len(views) == 1:
        await post_game_card(bot, tg_id, views[0].game.id, games)
    else:
        await send_game_list(message, views, "Выберите игру для жеребьёвки")


async def send_game_list(message: Message, views: list[GameView], heading: str) -> None:
    for offset in range(0, len(views), 10):
        rows = []
        for view in views[offset:offset + 10]:
            role = "Организатор" if view.is_owner else "Участник"
            game = view.game
            label = f"{game.title[:24]} · {game.invite_code} · {role}"
            rows.append([action_button(label, "open", game.id)])
        await message.answer(heading, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(GameAction.filter(F.action == "open"))
async def open_game(query: CallbackQuery, callback_data: GameAction, bot: Bot, games: Games) -> None:
    try:
        await post_game_card(bot, query.from_user.id, callback_data.game_id, games)
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return

    await query.answer()


@router.callback_query(GameAction.filter(F.action == "wish"))
async def edit_wishlist(query: CallbackQuery, callback_data: GameAction, games: Games, state: FSMContext) -> None:
    try:
        game, _ = await games.membership(callback_data.game_id, query.from_user.id)
        if game.status != GameStatus.REGISTRATION:
            raise GameError("Регистрация закрыта. Пожелания уже нельзя изменить.")
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return
    await query.answer()
    await prompt_for_wishlist(query.message, game, state, games)


@router.callback_query(GameAction.filter(F.action == "result"))
async def show_result(query: CallbackQuery, callback_data: GameAction, bot: Bot, games: Games) -> None:
    try:
        result = await games.result(callback_data.game_id, query.from_user.id)
    except GameError as error:
        await query.answer(str(error), show_alert=True)
        return
    await query.answer()
    await send_result(bot, result)
    if not result.notified:
        await games.mark_notified(result.participant_id)


@router.message(Command("cancel"))
async def cancel(message: Message, state: FSMContext) -> None:
    if await state.get_state() is None:
        await message.answer("Сейчас нет начатого действия. Ваши игры доступны через /games.")
        return
    await state.clear()
    await message.answer("Действие отменено. Ваши игры доступны через /games.")


async def update_wishlist(message: Message, bot: Bot, state: FSMContext, games: Games, wishlist: str) -> None:
    data = await state.get_data()
    try:
        await games.save_wishlist(data["game_id"], message.from_user.id, wishlist)
    except GameError as error:
        feedback = str(error)
    else:
        feedback = ("Пожелания сохранены. До жеребьёвки их можно изменить через /games."
                    if wishlist else "Вы участвуете без пожеланий. Добавить их можно через /games.")
        await refresh_owner_card(bot, games, data["game_id"])
    await state.clear()
    await message.answer(feedback, reply_markup=await main_menu(games, message.from_user.id))


@router.message(Wishlist.text, Command("skip"))
async def skip_wishlist(message: Message, bot: Bot, state: FSMContext, games: Games) -> None:
    await update_wishlist(message, bot, state, games, "")


@router.message(Wishlist.text, F.text, ~F.text.startswith("/"))
async def save_wishlist(message: Message, bot: Bot, state: FSMContext, games: Games) -> None:
    wishlist = message.text.strip()
    if not wishlist or len(wishlist) > MAX_WISHLIST_LENGTH:
        await message.answer(f"Отправьте непустой текст до {MAX_WISHLIST_LENGTH} символов или /skip.")
        return
    await update_wishlist(message, bot, state, games, wishlist)


@router.message(Wishlist.text)
async def wishlist_requires_text(message: Message) -> None:
    await message.answer("Отправьте пожелания текстом, /skip или /cancel.")


@router.message()
async def private_fallback(message: Message, games: Games) -> None:
    await message.answer("Выберите действие в меню внизу.", reply_markup=await main_menu(games, message.from_user.id))
