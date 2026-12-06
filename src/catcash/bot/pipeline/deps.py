"""Зависимости конвейера и защита от спама до вызова LLM."""

import logging
from dataclasses import dataclass, field

from aiogram import Bot

from catcash.bot import sending
from catcash.bot.ratelimit import RateLimiter, Verdict
from catcash.config import Settings
from catcash.db.models import Space, User
from catcash.llm.client import LLMClient

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Deps:
    llm: LLMClient
    settings: Settings
    limiter: RateLimiter = field(default_factory=lambda: RateLimiter(0, 0))

    @classmethod
    def create(cls, llm: LLMClient, settings: Settings) -> "Deps":
        limiter = RateLimiter(settings.rate_limit_messages, settings.rate_limit_window_seconds)
        return cls(llm, settings, limiter)


async def allowed(
    bot: Bot, deps: Deps, space: Space, author: User, chat_id: int, message_id: int
) -> bool:
    """Защита от спама до вызова LLM: лишнее сообщение не разбирается и не записывается."""
    verdict = deps.limiter.check(author.id)
    if verdict is Verdict.ALLOW:
        return True
    log.warning("rate limited", extra={"user_id": author.id, "verdict": verdict.value})
    if verdict is Verdict.WARN:
        await sending.send(
            bot,
            space,
            chat_id,
            sending.texts(space).RATE_LIMITED,
            reply_parameters=sending.reply_to(message_id),
        )
    return False
