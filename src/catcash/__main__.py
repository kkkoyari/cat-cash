import asyncio

from catcash.bot.app import run
from catcash.config import get_settings
from catcash.logging import setup_logging


def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
