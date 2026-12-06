import os

from dotenv import load_dotenv
from sqlalchemy import URL


def required_env(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Задайте {name} в окружении или в файле .env")
    return value


def database_url() -> URL:
    load_dotenv()
    return URL.create(
        "mysql+aiomysql",
        username=os.getenv("MYSQL_USER", "santa"),
        password=required_env("MYSQL_PASSWORD"),
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        port=int(os.getenv("MYSQL_PORT", "3306")),
        database=os.getenv("MYSQL_DATABASE", "secretsanta"),
        query={"charset": "utf8mb4"},
    )


def bot_token() -> str:
    load_dotenv()
    return required_env("BOT_TOKEN")
