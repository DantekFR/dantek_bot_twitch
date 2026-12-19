"""Parité du prompt v2 avec le dépôt d'entraînement.

tests/fixtures/prompt_v2_cases.json est généré côté entraînement (entrées brutes + messages rendus avec
apply_limits et le tokenizer de l'entraînement). Le bot doit produire exactement les mêmes messages :
même texte, mêmes plafonds en tokens. Si ce test casse, le modèle entraîné ne reçoit plus le format qu'il connaît.
"""

import json
from datetime import date, datetime
from pathlib import Path

import pytest

from dantek_bot_twitch.ia.prompt_v2 import (
    PROMPT_FORMAT_VERSION, ChatMessage, PromptInputs, ViewerProfile, apply_limits, build_messages,
)
from dantek_bot_twitch.ia.tokens import load_counter

FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "prompt_v2_cases.json").read_text(encoding="utf-8"))
DATA = Path(__file__).parent.parent / "data"


def to_inputs(raw: dict) -> PromptInputs:
    raw = dict(raw)
    raw["now"] = datetime.fromisoformat(raw["now"])
    if raw.get("stream_start"):
        raw["stream_start"] = datetime.fromisoformat(raw["stream_start"])
    raw["profiles"] = [
        ViewerProfile(name=p["name"], status=p["status"], followed_at=date.fromisoformat(p["followed_at"]),
                      last_seen=date.fromisoformat(p["last_seen"]) if p.get("last_seen") else None,
                      summary=p.get("summary", ""))
        for p in raw["profiles"]
    ]
    for k in ("history", "replies"):
        raw[k] = [ChatMessage(author=m["author"], status=m["status"], text=m["text"],
                              sent_at=datetime.fromisoformat(m["sent_at"])) for m in raw.get(k, [])]
    return PromptInputs(**raw)


@pytest.fixture(scope="module")
def counter():
    count, exact = load_counter(DATA)
    if not exact:
        pytest.skip("tokenizer de Ministral 3 absent (data/tokenizer_ministral3.json) et non téléchargeable")
    return count


def test_meme_version():
    assert FIXTURES["prompt_format"] == PROMPT_FORMAT_VERSION == "v2"


@pytest.mark.parametrize("case", FIXTURES["cases"], ids=[c["id"] for c in FIXTURES["cases"]])
def test_parite(case, counter):
    assert build_messages(apply_limits(to_inputs(case["inputs"]), counter)) == case["messages"]
