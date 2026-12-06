"""Конвейер обработки сообщения о деньгах (SPEC 8.3, 7.6, 7.7).

Общий для хендлеров (новое и отредактированное сообщение, reply на карточку) и задачи llm_retry:
- parse — разбор через LLM и цепочка переспросов;
- deliver — сохранение записи или добавки, ответ, переспрос;
- entry — точки входа, которые вызывают хендлеры и планировщик.
Карточки — bot/cards.py, алерты — bot/alerts.py, тексты /budget и ответов — bot/replies.py.
"""

from catcash.bot.pipeline.deps import Deps
from catcash.bot.pipeline.entry import (
    handle_correction,
    handle_edited,
    handle_message,
    handle_voice,
    retry_inbound,
)

__all__ = [
    "Deps",
    "handle_correction",
    "handle_edited",
    "handle_message",
    "handle_voice",
    "retry_inbound",
]
