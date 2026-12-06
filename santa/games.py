from dataclasses import dataclass
from random import SystemRandom
from secrets import choice

from aiogram.types import User as TelegramUser
from sqlalchemy import case, func, or_, select, update
from sqlalchemy.dialects.mysql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from santa.models import Game, GameStatus, Participant, User


CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 10
MAX_WISHLIST_LENGTH = 1500
MIN_DRAW_PARTICIPANTS = 3


class GameError(Exception):
    pass


def draw_requirement(participant_count: int) -> str:
    missing = MIN_DRAW_PARTICIPANTS - participant_count
    return f"Для жеребьёвки нужно минимум {MIN_DRAW_PARTICIPANTS} участника. Добавьте ещё: {missing}."


@dataclass(frozen=True)
class GameView:
    game: Game
    is_owner: bool
    participant: Participant | None
    participant_count: int
    answered_count: int


@dataclass(frozen=True)
class RosterEntry:
    name: str
    username: str | None
    wishlist_status: str


@dataclass(frozen=True)
class Result:
    participant_id: int
    giver_tg_id: int
    game_id: int
    title: str
    code: str
    recipient_name: str
    recipient_username: str | None
    wishlist: str | None
    notified: bool


async def save_user(session: AsyncSession, user: TelegramUser) -> int:
    stmt = insert(User).values(tg_id=user.id, first_name=user.first_name, username=user.username)
    await session.execute(stmt.on_duplicate_key_update(
        first_name=stmt.inserted.first_name, username=stmt.inserted.username
    ))
    return (await session.execute(select(User.id).where(User.tg_id == user.id))).scalar_one()


def memberships(tg_id: int):
    return (
        select(Game, Participant)
        .join(Participant, Participant.game_id == Game.id)
        .join(User, User.id == Participant.user_id)
        .where(User.tg_id == tg_id)
    )


def visible_games(tg_id: int):
    user_id = select(User.id).where(User.tg_id == tg_id).scalar_subquery()
    is_owner = Game.owner_id == user_id
    count = (
        select(func.count(Participant.id))
        .where(Participant.game_id == Game.id)
        .correlate(Game)
        .scalar_subquery()
    )
    answered_count = (
        select(func.count(Participant.wishlist))
        .where(Participant.game_id == Game.id)
        .correlate(Game)
        .scalar_subquery()
    )
    return (
        select(Game, is_owner, Participant, count, answered_count)
        .outerjoin(Participant, (Participant.game_id == Game.id) & (Participant.user_id == user_id))
        .where(or_(is_owner, Participant.id.is_not(None)))
    )


def results():
    giver = aliased(User)
    recipient = aliased(Participant)
    return (
        select(
            Participant.id, giver.tg_id, Game.id, Game.title, Game.invite_code,
            User.first_name, User.username, recipient.wishlist, Participant.notified,
        )
        .select_from(Participant)
        .join(Game, Game.id == Participant.game_id)
        .join(giver, giver.id == Participant.user_id)
        .join(recipient, (recipient.id == Participant.recipient_id) & (recipient.game_id == Game.id))
        .join(User, User.id == recipient.user_id)
        .where(Game.status.in_((GameStatus.DRAWN, GameStatus.FINISHED)))
    ), giver


class Games:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]):
        self.sessions = sessions

    async def create(self, title: str, owner: TelegramUser) -> Game:
        async with self.sessions.begin() as session:
            owner_id = await save_user(session, owner)
            for _ in range(5):
                code = "".join(choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
                try:
                    async with session.begin_nested():
                        game = Game(title=title, owner_id=owner_id, invite_code=code, status=GameStatus.REGISTRATION)
                        session.add(game)
                        await session.flush()
                    return game
                except IntegrityError as error:
                    if error.orig.args[0] != 1062:
                        raise
            raise GameError("Не удалось создать код игры. Попробуйте ещё раз.")

    async def join(self, code: str, user: TelegramUser) -> tuple[Game, Participant, bool]:
        async with self.sessions.begin() as session:
            user_id = await save_user(session, user)
            game = await session.scalar(select(Game).where(Game.invite_code == code).with_for_update())
            if game is None:
                raise GameError("Игра с таким кодом не найдена. Проверьте приглашение.")
            participant = await session.scalar(select(Participant).where(
                Participant.game_id == game.id, Participant.user_id == user_id
            ))
            is_new = participant is None
            if participant is None:
                if game.status != GameStatus.REGISTRATION:
                    raise GameError("Регистрация в этой игре закрыта.")
                participant = Participant(game_id=game.id, user_id=user_id)
                session.add(participant)
            return game, participant, is_new

    async def for_user(self, tg_id: int) -> list[GameView]:
        async with self.sessions() as session:
            rows = await session.execute(visible_games(tg_id).order_by(Game.id.desc()))
            return [GameView(*row) for row in rows]

    async def has_open_owned_games(self, tg_id: int) -> bool:
        owned_games = (
            select(Game.id)
            .join(User, User.id == Game.owner_id)
            .where(User.tg_id == tg_id, Game.status == GameStatus.REGISTRATION)
            .exists()
        )
        async with self.sessions() as session:
            return bool(await session.scalar(select(owned_games)))

    async def view(self, game_id: int, tg_id: int) -> GameView:
        async with self.sessions() as session:
            row = (await session.execute(visible_games(tg_id).where(Game.id == game_id))).one_or_none()
            if row is None:
                raise GameError("Игра недоступна.")
            return GameView(*row)

    async def owner_tg_id(self, game_id: int) -> int | None:
        stmt = select(User.tg_id).join(Game, Game.owner_id == User.id).where(Game.id == game_id)
        async with self.sessions() as session:
            return await session.scalar(stmt)

    async def remember_owner_card(self, game_id: int, message_id: int) -> None:
        async with self.sessions.begin() as session:
            await session.execute(update(Game).where(
                Game.id == game_id,
                or_(Game.owner_card_message_id.is_(None), Game.owner_card_message_id < message_id),
            ).values(owner_card_message_id=message_id))

    async def roster(self, game_id: int, tg_id: int, offset: int, limit: int) -> list[RosterEntry]:
        user_id = select(User.id).where(User.tg_id == tg_id).scalar_subquery()
        is_member = (
            select(Participant.id)
            .where(Participant.game_id == Game.id, Participant.user_id == user_id)
            .correlate(Game)
            .exists()
        )
        wishlist_status = case(
            (Participant.wishlist.is_(None), "pending"),
            (Participant.wishlist == "", "skipped"),
            else_="submitted",
        )
        stmt = (
            select(User.first_name, User.username, wishlist_status)
            .select_from(Participant)
            .join(User, User.id == Participant.user_id)
            .join(Game, Game.id == Participant.game_id)
            .where(Game.id == game_id, or_(Game.owner_id == user_id, is_member))
            .order_by(Participant.id)
            .offset(offset)
            .limit(limit)
        )
        async with self.sessions() as session:
            rows = await session.execute(stmt)
            return [RosterEntry(*row) for row in rows]

    async def membership(self, game_id: int, tg_id: int) -> tuple[Game, Participant]:
        async with self.sessions() as session:
            row = (await session.execute(memberships(tg_id).where(Game.id == game_id))).one_or_none()
            if row is None:
                raise GameError("Вы не участвуете в этой игре.")
            return row.Game, row.Participant

    async def save_wishlist(self, game_id: int, tg_id: int, wishlist: str) -> None:
        async with self.sessions.begin() as session:
            game = await session.get(Game, game_id, with_for_update=True)
            if game is None or game.status != GameStatus.REGISTRATION:
                raise GameError("Регистрация закрыта. Пожелания уже нельзя изменить.")
            row = (await session.execute(memberships(tg_id).where(Game.id == game_id))).one_or_none()
            if row is None:
                raise GameError("Вы не участвуете в этой игре.")
            # NULL means the participant has yet to answer, an empty string means /skip.
            row.Participant.wishlist = wishlist

    async def _owned_game(self, session: AsyncSession, game_id: int, tg_id: int) -> Game:
        owner_id = select(User.id).where(User.tg_id == tg_id).scalar_subquery()
        game = await session.scalar(select(Game).where(Game.id == game_id, Game.owner_id == owner_id).with_for_update())
        if game is None:
            raise GameError("Эта команда доступна организатору игры.")
        return game

    async def draw(self, game_id: int, tg_id: int) -> bool:
        async with self.sessions.begin() as session:
            game = await self._owned_game(session, game_id, tg_id)
            if game.status == GameStatus.DRAWN:
                return False
            if game.status == GameStatus.FINISHED:
                raise GameError("Эта игра завершена.")
            participants = list(await session.scalars(select(Participant).where(Participant.game_id == game.id)))
            if len(participants) < MIN_DRAW_PARTICIPANTS:
                raise GameError(draw_requirement(len(participants)))

            SystemRandom().shuffle(participants)
            recipients = participants[1:] + participants[:1]
            for giver, recipient in zip(participants, recipients, strict=True):
                giver.recipient_id = recipient.id
            game.status = GameStatus.DRAWN
            return True

    async def finish(self, game_id: int, tg_id: int) -> None:
        async with self.sessions.begin() as session:
            game = await self._owned_game(session, game_id, tg_id)
            game.status = GameStatus.FINISHED

    async def result(self, game_id: int, tg_id: int) -> Result:
        stmt, giver = results()
        async with self.sessions() as session:
            row = (await session.execute(stmt.where(Game.id == game_id, giver.tg_id == tg_id))).one_or_none()
            if row is None:
                raise GameError("Для вас пока нет результата в этой игре.")
            return Result(*row)

    async def pending_results(self, game_id: int) -> list[Result]:
        stmt, _ = results()
        async with self.sessions() as session:
            rows = await session.execute(stmt.where(Game.id == game_id, Participant.notified.is_(False)))
            return [Result(*row) for row in rows]

    async def mark_notified(self, participant_id: int) -> None:
        async with self.sessions.begin() as session:
            await session.execute(update(Participant).where(Participant.id == participant_id).values(notified=True))
