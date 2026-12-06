"""Каталог категорий (specs/v2.md В9): скрытые категории и предложение их включить."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from catcash.bot.callback_data import SettingsCb, TxCb
from catcash.db.models import Category, Space
from catcash.i18n import ru as texts
from tests.integration.test_handlers_records import HUMAN, Env

PETS = "🐾 Питомцы"


@pytest.fixture
async def env(sessionmaker, session):
    return Env(sessionmaker, session)


async def category(env: Env, name: str) -> Category:
    return await env.session.scalar(
        select(Category).where(Category.name == name).execution_options(populate_existing=True)
    )


async def say_pets(env: Env, text: str = "корм 900"):
    env.llm.answer(text, intent="expense", amount=900, category="Питомцы", note="корм",
                   category_candidates=["Продукты"])  # fmt: skip
    await env.feed(env.upd.message(HUMAN, text))
    return (await env.txs())[-1]


async def press(env: Env, tx, action: str, category_id: int) -> None:
    data = TxCb(action=action, id=tx.id, category_id=category_id).pack()
    await env.feed(env.upd.callback(HUMAN, data, message_id=tx.bot_message_id))


async def test_catalog_is_hidden_but_offered_to_model(env):
    await env.onboard(HUMAN)
    pets = await category(env, "Питомцы")
    assert (pets.is_archived, pets.default_key, pets.kind) == (True, "pets", "expense")
    await say_pets(env)
    call = env.llm.calls[-1]
    assert "Скрытые категории расходов: Питомцы, Дети" in call["system"]
    assert "Питомцы" in call["schema"]["properties"]["category"]["anyOf"][0]["enum"]


async def test_suggestion_enable_moves_record(env):
    await env.onboard(HUMAN)
    tx = await say_pets(env)
    groceries = await category(env, "Продукты")
    assert tx.category_id == groceries.id
    card = env.bot.session.visible()[-1]
    assert card.text.endswith(texts.suggest_category(PETS))
    buttons = [b.text for row in card.reply_markup.inline_keyboard for b in row]
    assert buttons[-2:] == [texts.BTN_ENABLE_CATEGORY, texts.BTN_NO_THANKS]

    pets = await category(env, "Питомцы")
    await press(env, tx, "enable", pets.id)
    [tx] = await env.txs()
    pets = await category(env, "Питомцы")
    assert (pets.is_archived, tx.category_id) == (False, pets.id)
    assert texts.suggest_category(PETS) not in env.sent[-1]


async def test_decline_and_daily_limit(env):
    space = await env.onboard(HUMAN)
    tx = await say_pets(env)
    pets = await category(env, "Питомцы")
    await press(env, tx, "nosuggest", pets.id)
    pets = await category(env, "Питомцы")
    assert pets.is_archived and pets.suggest_declined_at is not None
    assert texts.suggest_category(PETS) not in env.sent[-1]
    # отклонённая категория больше не уходит в промпт
    await say_pets(env, "корм 500")
    assert "Питомцы" not in env.llm.calls[-1]["system"]

    # другая скрытая: предложение было меньше суток назад — молчим; через сутки — предлагаем
    env.llm.answer("пелёнки 700", intent="expense", amount=700, category="Дети", note="пелёнки")
    await env.feed(env.upd.message(HUMAN, "пелёнки 700"))
    assert texts.suggest_category("👶 Дети") not in env.sent[-1]
    await env.session.execute(
        update(Space)
        .where(Space.id == space.id)
        .values(category_suggested_at=datetime.now(UTC) - timedelta(days=2))
    )
    await env.session.commit()
    env.llm.answer("пелёнки 800", intent="expense", amount=800, category="Дети", note="пелёнки")
    await env.feed(env.upd.message(HUMAN, "пелёнки 800"))
    assert env.sent[-1].endswith(texts.suggest_category("👶 Дети"))


async def test_settings_enable_from_catalog(env):
    await env.onboard(HUMAN)
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="cats").pack()))
    assert "В архиве" not in env.sent[-1]  # каталог — не архив пользователя
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="cat_catalog").pack()))
    assert env.sent[-1] == texts.CHOOSE_FROM_CATALOG
    kids = await category(env, "Дети")
    pick = SettingsCb(action="cat_catalog_pick", value=str(kids.id)).pack()
    await env.feed(env.upd.callback(HUMAN, pick))
    assert env.sent[-1].startswith(texts.category_enabled("👶 Дети"))
    assert not (await category(env, "Дети")).is_archived


async def test_new_category_with_catalog_name_enables_it(env):
    await env.onboard(HUMAN)
    await env.feed(env.upd.callback(HUMAN, SettingsCb(action="cat_add").pack()))
    await env.feed(env.upd.message(HUMAN, "спорт", reply_to_bot=env.bot.session.last_message_id))
    sport = await category(env, "Спорт")
    assert (sport.is_archived, sport.emoji) == (False, "🏋")
    count = await env.session.scalar(
        select(func.count()).select_from(Category).where(Category.name.ilike("спорт"))
    )
    assert count == 1  # включилась категория каталога, не дубль
