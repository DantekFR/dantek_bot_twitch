import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Config:
    twitch_client_id: str
    twitch_client_secret: str
    bot_id: str
    owner_id: str
    ollama_url: str
    ollama_model: str
    data_dir: Path


def load_config() -> Config:
    load_dotenv()

    required = ["TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "BOT_ID", "OWNER_ID"]
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise SystemExit(f".env incomplet : {', '.join(missing)}")

    return Config(
        twitch_client_id=os.environ["TWITCH_CLIENT_ID"],
        twitch_client_secret=os.environ["TWITCH_CLIENT_SECRET"],
        bot_id=os.environ["BOT_ID"],
        owner_id=os.environ["OWNER_ID"],
        ollama_url=os.getenv("OLLAMA_URL", "http://localhost:11434"),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen3.5:9b"),
        data_dir=Path(os.getenv("DATA_DIR", ROOT / "data")),
    )
