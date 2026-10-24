"""Рабочий топик группы с топиками: ссылки, General, топик для отправки (SPEC 14.2)."""

import pytest

from catcash.services import topics
from catcash.services.topics import GENERAL_TOPIC_ID, TopicLink


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("https://t.me/c/1234567890/7", TopicLink(7, chat_id=-1001234567890)),
        ("t.me/c/1234567890/7", TopicLink(7, chat_id=-1001234567890)),
        ("https://t.me/c/1234567890/7/150", TopicLink(7, chat_id=-1001234567890)),  # сообщение
        ("https://t.me/c/1234567890/150?thread=7", TopicLink(7, chat_id=-1001234567890)),
        ("  https://t.me/c/1234567890/1  ", TopicLink(GENERAL_TOPIC_ID, chat_id=-1001234567890)),
        ("https://t.me/family_budget/12", TopicLink(12, username="family_budget")),
        ("https://telegram.me/family_budget/12/40", TopicLink(12, username="family_budget")),
    ],
)
def test_parse_link(text, expected):
    assert topics.parse_link(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "такси 1200",
        "https://t.me/family_budget",  # чат, а не топик
        "смотри https://t.me/c/1234567890/7",  # ссылка внутри текста — это не выбор топика
        "https://example.com/c/1234567890/7",
        "https://t.me/c/1234567890/0",
    ],
)
def test_not_a_topic_link(text):
    assert topics.parse_link(text) is None


def test_link_matches_chat():
    private = TopicLink(7, chat_id=-1001234567890)
    assert topics.link_matches_chat(private, -1001234567890, None)
    assert not topics.link_matches_chat(private, -1009999999999, None)
    public = TopicLink(7, username="Family_Budget")
    assert topics.link_matches_chat(public, -1001234567890, "family_budget")
    assert not topics.link_matches_chat(public, -1001234567890, "other")
    assert not topics.link_matches_chat(public, -1001234567890, None)


def test_thread_of_message_general():
    assert topics.thread_of_message(True, 7) == 7
    assert topics.thread_of_message(None, None) == GENERAL_TOPIC_ID
    # ответ на сообщение в General: message_thread_id заполнен, но это не топик
    assert topics.thread_of_message(None, 150) == GENERAL_TOPIC_ID


def test_send_thread():
    assert topics.send_thread(7) == 7
    assert topics.send_thread(GENERAL_TOPIC_ID) is None  # Telegram не принимает 1
    assert topics.send_thread(None) is None
