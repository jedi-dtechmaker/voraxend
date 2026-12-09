"""OpenRouter usage limits remain independent and survive a database upgrade."""

import asyncio
import sqlite3

import pytest

from sellbird.state import StateManager


@pytest.mark.asyncio
async def test_openrouter_reservations_are_atomic_and_independent(tmp_path):
    state = StateManager(str(tmp_path / "state.db"))
    await state.init_db()
    await state.increment_usage("groq")
    reservations = await asyncio.gather(*(state.reserve_openrouter_call(3) for _ in range(8)))
    assert sum(reservations) == 3
    assert await state.get_usage_today("openrouter") == 3
    assert await state.get_usage_today("groq") == 1
    assert not await state.reserve_openrouter_call(3)


@pytest.mark.asyncio
async def test_existing_database_is_upgraded_without_losing_usage(tmp_path):
    path = tmp_path / "state.db"
    state = StateManager(str(path))
    await state.init_db()
    await state.increment_usage("groq")
    with sqlite3.connect(path) as db:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        db.execute("ALTER TABLE usage_log DROP COLUMN openrouter_calls")
        db.execute(f"PRAGMA user_version = {version - 1}")
    await state.init_db()
    assert await state.get_usage_today("groq") == 1
    assert await state.reserve_openrouter_call(1)
    assert await state.get_usage_today("openrouter") == 1
