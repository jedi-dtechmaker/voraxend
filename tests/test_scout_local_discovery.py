"""Local discovery collects reviewable businesses without prospecting old leads."""

from types import SimpleNamespace

import pytest

from sellbird.agents.scout import (
    LOCAL_DISCOVERY_FAILURE_INTERVAL, LOCAL_DISCOVERY_NEXT_KEY,
    LOCAL_DISCOVERY_ROTATION_INTERVAL, LOCAL_DISCOVERY_SUCCESS_INTERVAL, Scout,
)
from sellbird.collectors import discover


class Settings:
    def __init__(self):
        self.values = {}

    async def get_setting(self, key):
        return self.values.get(key, "")

    async def set_setting(self, key, value):
        self.values[key] = value


def scout_for(state, geography=None):
    icp = SimpleNamespace(local_business_discovery=True,
                          industries=["schools", "restaurants"],
                          geography=geography or ["Lagos, Nigeria"],
                          keyword_variants={}, geo_coordinates={})
    return Scout(brain=None, state=state, config=SimpleNamespace(icp=icp), env=None)


async def located(state, queries):
    for query in queries:
        query.coordinate = "6.5244,3.3792,40"
    return queries


@pytest.mark.asyncio
async def test_local_mode_runs_filtered_discovery_and_waits_a_day(monkeypatch):
    state = Settings()
    scout = scout_for(state)
    calls = []

    async def discover_local(state_arg, config, provider, queries, **kwargs):
        calls.append((provider, queries, kwargs))
        return SimpleNamespace(errors=[], stopped="", queries_succeeded=2,
                               new_companies=2, known_companies=0)

    monkeypatch.setattr(discover, "run_discovery", discover_local)
    monkeypatch.setattr(discover, "resolve_coordinates", located)
    await scout.run()  # brain=None: old strategies cannot run in this mode
    await scout.run()

    assert len(calls) == 1
    assert calls[0][0] == "osm"
    assert calls[0][2]["no_website_listed"] is True
    assert all(q.location == "Lagos, Nigeria" and q.limit == 30 for q in calls[0][1])
    from time import time
    assert 0 < float(state.values[LOCAL_DISCOVERY_NEXT_KEY]) - time() <= LOCAL_DISCOVERY_SUCCESS_INTERVAL


@pytest.mark.asyncio
async def test_failed_discovery_retries_sooner_and_rejects_vague_location(monkeypatch):
    state = Settings()
    calls = []

    async def fail(*args, **kwargs):
        calls.append(True)
        return SimpleNamespace(errors=["Overpass unavailable"], stopped="",
                               queries_succeeded=0)

    monkeypatch.setattr(discover, "run_discovery", fail)
    monkeypatch.setattr(discover, "resolve_coordinates", located)
    await scout_for(state, ["Africa"]).run()
    assert not calls and not state.values
    await scout_for(state).run()
    await scout_for(state).run()
    assert len(calls) == 1
    from time import time
    assert 0 < float(state.values[LOCAL_DISCOVERY_NEXT_KEY]) - time() <= LOCAL_DISCOVERY_FAILURE_INTERVAL


@pytest.mark.asyncio
async def test_multiple_cities_rotate_across_restarts_and_configuration_changes(monkeypatch):
    from time import time

    state = Settings()
    cities = ["Lagos, Nigeria", "Accra, Ghana", "Nairobi, Kenya"]
    calls = []

    async def discover_local(state_arg, config, provider, queries, **kwargs):
        calls.append(([q.location for q in queries], kwargs))
        return SimpleNamespace(errors=[], stopped="", queries_succeeded=len(queries),
                               new_companies=0, known_companies=0)

    monkeypatch.setattr(discover, "run_discovery", discover_local)
    monkeypatch.setattr(discover, "resolve_coordinates", located)
    await scout_for(state, cities).run()
    assert calls[0][0] == [cities[0], cities[0]]
    assert calls[0][1]["no_website_listed"] is True
    assert 0 < float(state.values[LOCAL_DISCOVERY_NEXT_KEY]) - time() <= LOCAL_DISCOVERY_ROTATION_INTERVAL

    # A newly constructed Scout shares the persistent state and respects the
    # schedule; once it expires the next city runs, not the first one again.
    await scout_for(state, cities).run()
    assert len(calls) == 1
    state.values[LOCAL_DISCOVERY_NEXT_KEY] = "0"
    await scout_for(state, cities).run()
    assert calls[-1][0] == [cities[1], cities[1]]

    # A location change takes effect immediately. The last location still in
    # the list anchors the cursor, rather than a now-invalid numeric index.
    updated = ["Kumasi, Ghana", cities[1], cities[2]]
    await scout_for(state, updated).run()
    assert calls[-1][0] == [cities[2], cities[2]]
    assert len(calls) == 3

    # If the previously searched location was removed, start at the first
    # remaining location instead of crashing or getting stuck.
    await scout_for(state, updated[:2]).run()
    assert calls[-1][0] == [updated[0], updated[0]]
    assert len(calls) == 4


@pytest.mark.asyncio
async def test_failed_city_does_not_block_other_cities(monkeypatch):
    from time import time

    state = Settings()
    cities = ["Lagos, Nigeria", "Accra, Ghana"]
    calls = []

    async def discover_local(state_arg, config, provider, queries, **kwargs):
        calls.append(queries[0].location)
        if len(calls) == 1:
            return SimpleNamespace(errors=["Overpass unavailable"], stopped="", queries_succeeded=0)
        return SimpleNamespace(errors=[], stopped="", queries_succeeded=2,
                               new_companies=0, known_companies=0)

    monkeypatch.setattr(discover, "run_discovery", discover_local)
    monkeypatch.setattr(discover, "resolve_coordinates", located)
    await scout_for(state, cities).run()
    assert 0 < float(state.values[LOCAL_DISCOVERY_NEXT_KEY]) - time() <= LOCAL_DISCOVERY_FAILURE_INTERVAL
    await scout_for(state, cities).run()
    assert calls == [cities[0]]
    state.values[LOCAL_DISCOVERY_NEXT_KEY] = "0"
    await scout_for(state, cities).run()
    assert calls == cities


@pytest.mark.asyncio
async def test_unlocated_city_does_not_block_next_city(monkeypatch):
    state = Settings()
    cities = ["Unknown, Nigeria", "Accra, Ghana"]
    calls = []

    async def locate(state_arg, queries):
        if queries[0].location != cities[0]:
            await located(state_arg, queries)
        return queries

    async def discover_local(state_arg, config, provider, queries, **kwargs):
        calls.append(queries[0].location)
        return SimpleNamespace(errors=[], stopped="", queries_succeeded=2,
                               new_companies=0, known_companies=0)

    monkeypatch.setattr(discover, "run_discovery", discover_local)
    monkeypatch.setattr(discover, "resolve_coordinates", locate)
    await scout_for(state, cities).run()
    assert not calls
    state.values[LOCAL_DISCOVERY_NEXT_KEY] = "0"
    await scout_for(state, cities).run()
    assert calls == [cities[1]]


@pytest.mark.asyncio
@pytest.mark.parametrize("problem,within_budget", [("model unavailable", True), (None, False)])
@pytest.mark.parametrize("local_mode", [True, False])
async def test_heartbeat_keeps_model_free_discovery_separate_from_sending(
    monkeypatch, problem, within_budget, local_mode,
):
    import asyncio
    from sellbird.config import SellbirdConfig
    from tests.test_send_window import BASE, _Brain, _patch_heartbeat

    icp = {**BASE["icp"], "local_business_discovery": local_mode}
    cfg = SellbirdConfig(**{**BASE, "icp": icp},
                         channels={"email": {"provider": "gmail"}})
    class State:
        async def init_db(self):
            pass

    state = State()
    calls, stop = [], asyncio.Event()
    main_mod = _patch_heartbeat(monkeypatch, cfg, state, calls, stop)
    monkeypatch.setattr(main_mod, "in_quiet_hours", lambda c: False)

    async def sync(*args):
        pass

    monkeypatch.setattr(main_mod, "sync_sending_mode", sync)

    async def preflight(self):
        return problem

    async def budget(self, *args, **kwargs):
        return within_budget

    monkeypatch.setattr(_Brain, "preflight", preflight)
    monkeypatch.setattr(_Brain, "is_within_budget", budget)
    await asyncio.wait_for(main_mod.heartbeat(stop), timeout=30)

    assert calls == (["prospect"] if local_mode else [])
