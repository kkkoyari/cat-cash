"""Рабочий топик группы с топиками (SPEC 14.2). Без aiogram."""

import re
from dataclasses import dataclass

# General — главный топик форума: у его сообщений нет message_thread_id, в ссылках он — 1.
GENERAL_TOPIC_ID = 1

# t.me/c/<id>/<топик>, t.me/c/<id>/<топик>/<сообщение>, t.me/<username>/<топик>[/<сообщение>];
# у ссылки на сообщение старого вида топик — в параметре ?thread=<топик>.
LINK_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t|telegram)\.me/"
    r"(?:c/(?P<internal>\d+)|(?P<username>[A-Za-z][A-Za-z0-9_]{3,}))"
    r"/(?P<topic>\d+)(?:/\d+)?/?(?:\?(?P<query>\S*))?",
    re.IGNORECASE,
)
THREAD_PARAM_RE = re.compile(r"(?:^|&)thread=(\d+)(?:&|$)")


@dataclass(frozen=True)
class TopicLink:
    topic_id: int
    chat_id: int | None = None  # из ссылки t.me/c/<id>/… — приватная группа
    username: str | None = None  # из ссылки t.me/<username>/… — публичная группа


def parse_link(text: str) -> TopicLink | None:
    """Сообщение целиком — ссылка на топик; иначе None."""
    match = LINK_RE.fullmatch(text.strip())
    if match is None:
        return None
    topic = int(match["topic"])
    if match["query"] and (thread := THREAD_PARAM_RE.search(match["query"])):
        topic = int(thread.group(1))
    if topic < 1:
        return None
    if match["internal"]:
        return TopicLink(topic, chat_id=int(f"-100{match['internal']}"))
    return TopicLink(topic, username=match["username"])


def link_matches_chat(link: TopicLink, chat_id: int, username: str | None) -> bool:
    if link.chat_id is not None:
        return link.chat_id == chat_id
    if username is None or link.username is None:
        return False
    return link.username.lower() == username.lower()


def thread_of_message(is_topic_message: bool | None, message_thread_id: int | None) -> int:
    """Топик входящего сообщения форума. Решает is_topic_message, а не message_thread_id:
    у ответа на сообщение в General message_thread_id бывает заполнен.
    """
    if is_topic_message and message_thread_id:
        return message_thread_id
    return GENERAL_TOPIC_ID


def send_thread(topic_id: int | None) -> int | None:
    """message_thread_id для отправки: в General и в группу без топика — без него
    (Telegram не принимает message_thread_id = 1).
    """
    return None if topic_id in (None, GENERAL_TOPIC_ID) else topic_id
