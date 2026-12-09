"""Listings without a recorded website are candidates for manual review."""

from types import SimpleNamespace

import pytest

from sellbird.collectors import discover
from sellbird.config import load_config
from sellbird.models import Company
from sellbird.pipeline import run_prospecting


@pytest.mark.asyncio
async def test_filter_keeps_only_explicitly_missing_website_listings(monkeypatch):
    class State:
        def __init__(self):
            self.companies = {
                "osm:node/4": Company(id="existing", name="Known site", domain="known.example",
                                      website="https://known.example", external_id="osm:node/4")
            }

        async def confirmed_signal_codes(self): return {"NO_WEBSITE"}
        async def start_run(self, *args, **kwargs): return "run"
        async def finish_run(self, *args, **kwargs): pass
        async def get_setting(self, *args): return None
        async def get_company_by_external_id(self, external): return self.companies.get(external)
        async def get_company_by_domain(self, domain): return None
        async def add_company(self, company):
            self.companies[company.external_id] = company
            return "new"
        async def add_observations(self, rows, **kwargs): return len(rows)

    class Listings(discover.DiscoveryProvider):
        key = "listings_test"

        async def fetch(self, client, env, query):
            return [
                discover.Business(name="No site listed", external_id="osm:node/1", has_website=False),
                discover.Business(name="Unknown", external_id="osm:node/2", has_website=None),
                discover.Business(name="Site listed", external_id="osm:node/3",
                                  domain="listed.example", has_website=True),
                discover.Business(name="Known site", external_id="osm:node/4", has_website=False),
            ]

    async def no_seed(state): pass
    async def should_not_profile(*args, **kwargs):
        raise AssertionError("unrelated existing companies must not be profiled")

    state = State()
    monkeypatch.setattr("sellbird.signals.seed_signal_catalog", no_seed)
    monkeypatch.setattr("sellbird.config.load_env", lambda: SimpleNamespace(model_dump=lambda: {}))
    monkeypatch.setattr("sellbird.pipeline.run_profile_stage", should_not_profile)
    monkeypatch.setitem(discover.PROVIDERS, "listings_test", Listings())
    result = await run_prospecting(
        state, load_config(), "listings_test", [discover.DiscoveryQuery(term="salon")],
        no_website_listed=True,
    )
    assert result.discover["new_companies"] == 1
    assert result.discover["website_filter_skipped"] == 3
    assert set(state.companies) == {"osm:node/1", "osm:node/4"}
    assert state.companies["osm:node/4"].domain == "known.example"
    assert not result.errors


@pytest.mark.asyncio
async def test_filter_rejects_search_provider_before_any_requests():
    with pytest.raises(ValueError, match="requires a listings provider"):
        await discover.run_discovery(None, load_config(), "tinyfish",
                                     [discover.DiscoveryQuery(term="salon")],
                                     no_website_listed=True)
