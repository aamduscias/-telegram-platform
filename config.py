import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Config:
    bot_token: str
    database_url: str
    owner_ids: set[int]


def load_config() -> Config:
    token = os.getenv("BOT_TOKEN", "").strip()
    database_url = os.getenv("DATABASE_URL", "").strip()
    if not token:
        raise RuntimeError("Не задана переменная окружения BOT_TOKEN.")
    if not database_url:
        raise RuntimeError("Не задана переменная окружения DATABASE_URL.")

    owner_ids: set[int] = set()
    raw_ids = os.getenv("OWNER_IDS", "")
    for value in raw_ids.split(","):
        value = value.strip()
        if not value:
            continue
        try:
            owner_ids.add(int(value))
        except ValueError as exc:
            raise RuntimeError("OWNER_IDS должен содержать Telegram ID через запятую.") from exc

    return Config(token, database_url, owner_ids)
