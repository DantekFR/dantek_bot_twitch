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
    # IA_PROMPT=v1 : prompt du modèle entraîné (entrainement_llm_twitch, prompt v1) ; legacy : ancien prompt du bot
    ia_prompt: str = "legacy"
    ia_temperature: float = 0.0
    chaine_path: Path = ROOT / "config" / "chaine.toml"


def load_config() -> Config:
    load_dotenv()

    required = ["TWITCH_CLIENT_ID", "TWITCH_CLIENT_SECRET", "BOT_ID", "OWNER_ID"]
    missing = [key for key in required if not os.getenv(key)]
    if missing:
        raise SystemExit(f".env incomplet : {', '.join(missing)}")

    ia_prompt = os.getenv("IA_PROMPT", "legacy").strip().lower()
    if ia_prompt not in ("v1", "v2", "legacy"):
        raise SystemExit(f"IA_PROMPT inconnu : {ia_prompt} (v2, v1 ou legacy)")

    return Config(
        twitch_client_id=os.environ["TWITCH_CLIENT_ID"],
        twitch_client_secret=os.environ["TWITCH_CLIENT_SECRET"],
        bot_id=os.environ["BOT_ID"],
        owner_id=os.environ["OWNER_ID"],
        ollama_url=os.getenv("OLLAMA_URL", "http://localhost:11434"),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen3.5:9b"),
        data_dir=Path(os.getenv("DATA_DIR", ROOT / "data")),
        ia_prompt=ia_prompt,
        ia_temperature=float(os.getenv("IA_TEMPERATURE", "0")),
        chaine_path=Path(os.getenv("CHAINE_CONFIG", ROOT / "config" / "chaine.toml")),
    )
