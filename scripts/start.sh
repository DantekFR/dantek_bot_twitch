#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

OLLAMA_BIN="${OLLAMA_BIN:-$HOME/.local/bin/ollama}"
OLLAMA_URL="${OLLAMA_URL:-http://localhost:11434}"
OLLAMA_LOG="${OLLAMA_LOG:-$HOME/ollama.log}"
OLLAMA_TIMEOUT="${OLLAMA_TIMEOUT:-30}"
OLLAMA_PID=""

ollama_ready() {
    curl -sf "$OLLAMA_URL/api/version" > /dev/null
}

stop_ollama() {
    if [[ -n "$OLLAMA_PID" ]] && kill -0 "$OLLAMA_PID" 2> /dev/null; then
        echo "[start] Arrêt d'Ollama (pid $OLLAMA_PID)."
        kill "$OLLAMA_PID"
        wait "$OLLAMA_PID" 2> /dev/null || true
    fi
}

start_ollama() {
    if [[ ! -x "$OLLAMA_BIN" ]]; then
        echo "[start] Ollama introuvable : $OLLAMA_BIN" >&2
        exit 1
    fi

    echo "[start] Démarrage d'Ollama (logs : $OLLAMA_LOG)."
    OLLAMA_IGPU_ENABLE=1 "$OLLAMA_BIN" serve > "$OLLAMA_LOG" 2>&1 &
    OLLAMA_PID=$!
    trap stop_ollama EXIT

    for _ in $(seq "$OLLAMA_TIMEOUT"); do
        if ollama_ready; then
            break
        fi
        if ! kill -0 "$OLLAMA_PID" 2> /dev/null; then
            echo "[start] Ollama s'est arrêté au démarrage, voir $OLLAMA_LOG" >&2
            exit 1
        fi
        sleep 1
    done

    if ! ollama_ready; then
        echo "[start] Ollama ne répond pas après ${OLLAMA_TIMEOUT}s, voir $OLLAMA_LOG" >&2
        exit 1
    fi

    if grep -q "dropping integrated GPU" "$OLLAMA_LOG"; then
        echo "[start] ATTENTION : Ollama tourne en CPU, les réponses seront lentes." >&2
    fi
    echo "[start] Ollama prêt."
}

if ollama_ready; then
    echo "[start] Ollama tourne déjà sur $OLLAMA_URL, on le réutilise."
else
    start_ollama
fi

uv run dantek-bot-twitch
