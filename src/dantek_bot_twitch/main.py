import asyncio
import logging

import twitchio

from dantek_bot_twitch.bot import Bot
from dantek_bot_twitch.config import load_config

LOGGER = logging.getLogger("Bot")

def main() -> None:
    twitchio.utils.setup_logging(level=logging.INFO)
    config = load_config()

    async def runner() -> None:
        async with Bot(config) as bot:
            await bot.start(load_tokens=False, save_tokens=False)

    try:
        asyncio.run(runner())
    except KeyboardInterrupt:
        LOGGER.warning("Arrêt.")

if __name__ == "__main__":
    main()
