from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Computed,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    false,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class GameStatus(StrEnum):
    REGISTRATION = "registration"
    DRAWN = "drawn"
    FINISHED = "finished"


class Base(DeclarativeBase):
    pass


MYSQL_OPTIONS = {"mysql_engine": "InnoDB", "mysql_charset": "utf8mb4"}


class User(Base):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("tg_id", name="uq_users_tg_id"), MYSQL_OPTIONS)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger)
    first_name: Mapped[str] = mapped_column(String(255))
    username: Mapped[str | None] = mapped_column(String(64))


class Game(Base):
    __tablename__ = "games"
    __table_args__ = (
        UniqueConstraint("invite_code", name="uq_games_invite_code"),
        UniqueConstraint("active_chat_id", name="uq_games_active_chat_id"),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # Games from the first revision retain their original group ID.
    chat_id: Mapped[int | None] = mapped_column(BigInteger, index=True)
    title: Mapped[str] = mapped_column(String(255))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[GameStatus] = mapped_column(
        Enum(GameStatus, values_callable=lambda statuses: [status.value for status in statuses]),
        server_default=GameStatus.REGISTRATION.value,
    )
    invite_code: Mapped[str] = mapped_column(String(10))
    owner_card_message_id: Mapped[int | None] = mapped_column(BigInteger)
    active_chat_id: Mapped[int | None] = mapped_column(
        BigInteger, Computed("CASE WHEN status = 'finished' THEN NULL ELSE chat_id END", persisted=True)
    )


class Participant(Base):
    __tablename__ = "participants"
    __table_args__ = (
        UniqueConstraint("game_id", "user_id", name="uq_participants_game_user"),
        UniqueConstraint("game_id", "id", name="uq_participants_game_id"),
        UniqueConstraint("game_id", "recipient_id", name="uq_participants_game_recipient"),
        ForeignKeyConstraint(
            ["game_id", "recipient_id"],
            ["participants.game_id", "participants.id"],
            name="fk_participants_recipient_in_game",
        ),
        MYSQL_OPTIONS,
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    game_id: Mapped[int] = mapped_column(ForeignKey("games.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    wishlist: Mapped[str | None] = mapped_column(Text)
    recipient_id: Mapped[int | None] = mapped_column(BigInteger)
    notified: Mapped[bool] = mapped_column(server_default=false())
