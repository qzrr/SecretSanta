from enum import StrEnum

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from santa.games import Games


class MenuAction(StrEnum):
    GAMES = "Мои игры"
    DRAW = "Жеребьёвка"
    JOIN = "Вступить"
    NEW_GAME = "Создать игру"
    HELP = "Помощь"


async def main_menu(games: Games, tg_id: int) -> ReplyKeyboardMarkup:
    games_row = [KeyboardButton(text=MenuAction.GAMES)]
    if await games.has_open_owned_games(tg_id):
        games_row.append(KeyboardButton(text=MenuAction.DRAW))
    return ReplyKeyboardMarkup(
        keyboard=[
            games_row,
            [KeyboardButton(text=MenuAction.JOIN), KeyboardButton(text=MenuAction.NEW_GAME),
             KeyboardButton(text=MenuAction.HELP)],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )


class GameAction(CallbackData, prefix="game"):
    action: str
    game_id: int


class RosterPage(CallbackData, prefix="roster"):
    game_id: int
    page: int


def action_button(text: str, action: str, game_id: int) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=GameAction(action=action, game_id=game_id).pack())


def action_keyboard(text: str, action: str, game_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[action_button(text, action, game_id)]])
