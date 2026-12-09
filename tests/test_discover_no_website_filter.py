"""Listings without a recorded website are candidates for manual review."""

from types import SimpleNamespace

import httpx
import pytest

from sellbird.collectors import discover
from sellbird.config import load_config
from sellbird.models import Company
from sellbird.pipeline import run_prospecting
from sellbird.state import StateManager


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


@pytest.mark.asyncio
async def test_osm_filters_named_siteless_listings_before_result_limit():
    seen = {}

    def response(request):
        seen['query'] = request.content.decode()
        return httpx.Response(200, json={'elements': [
            {'type': 'node', 'id': 42,
             'tags': {'name': 'Example shop', 'contact:email': 'contact@example.test'}}
        ]})

    query = discover.DiscoveryQuery(term='shops', coordinate='6.5,3.4,40',
                                    limit=30, no_website_listed=True)
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        businesses = await discover.OpenStreetMap().fetch(client, {}, query)
    assert '["name"][!"website"][!"contact:website"]' in seen['query']
    assert 'out center 30' in seen['query']
    assert businesses[0].email == 'contact@example.test'
    assert businesses[0].has_website is False


@pytest.mark.asyncio
async def test_listed_email_is_unverified_deduplicated_and_respects_suppression(tmp_path):
    state = StateManager(str(tmp_path / 'db.sqlite'))
    await state.init_db()
    business = discover.Business(name='Example shop', email='contact@example.test',
                                 provider='osm', source_url='https://www.openstreetmap.org/node/42')
    company_id = await state.add_company(Company(name=business.name, external_id='osm:node/42'))

    assert await discover._record_listing_contact(state, business, company_id, [])
    prospect = await state.get_prospect_by_email('contact@example.test')
    assert prospect.company_id == company_id
    assert prospect.email_status == 'guess' and not prospect.email_verified
    assert prospect.source == 'company_inbox' and not prospect.first_name
    assert prospect.source_url == business.source_url
    assert not await discover._record_listing_contact(state, business, company_id, [])

    blocked = discover.Business(name='Blocked', email='blocked@example.test', provider='osm')
    assert not await discover._record_listing_contact(state, blocked, company_id,
                                                       ['blocked@example.test'])
    assert await state.get_prospect_by_email('blocked@example.test') is None


@pytest.mark.asyncio
async def test_local_search_saves_listed_emails_without_marking_them_verified(monkeypatch, tmp_path):
    from sellbird.signals import seed_signal_catalog

    state = StateManager(str(tmp_path / 'db.sqlite'))
    await state.init_db()
    await seed_signal_catalog(state)
    await state.set_signal_status('NO_WEBSITE', 'confirmed')
    seen = []

    class FakeOSM(discover.DiscoveryProvider):
        key = 'osm'

        async def fetch(self, client, env, query):
            seen.append(query.no_website_listed)
            return [discover.Business(name='Example shop', provider='osm',
                                      external_id='osm:node/42', has_website=False,
                                      email='contact@example.test',
                                      source_url='https://www.openstreetmap.org/node/42')]

    monkeypatch.setitem(discover.PROVIDERS, 'osm', FakeOSM())
    monkeypatch.setattr('sellbird.config.load_env', lambda: SimpleNamespace(model_dump=lambda: {}))
    monkeypatch.setattr('sellbird.config.live_do_not_contact', lambda cfg: [])
    report = await discover.run_discovery(state, SimpleNamespace(), 'osm',
                                           [discover.DiscoveryQuery(term='shop')],
                                           no_website_listed=True)
    contact = await state.get_prospect_by_email('contact@example.test')
    assert seen == [True]
    assert report.new_companies == 1 and report.listed_contacts == 1
    assert contact.email_status == 'guess' and not contact.email_verified
