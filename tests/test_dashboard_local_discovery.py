"""The hosted dashboard follows the same local-business rules as Scout."""

from types import SimpleNamespace

import pytest

from sellbird import dashboard
from sellbird.collectors.discover import PROVIDERS
from sellbird.state import StateManager


def test_local_mode_requires_a_listing_provider():
    config = SimpleNamespace(icp=SimpleNamespace(local_business_discovery=True))
    assert dashboard._local_discovery_filter(config, PROVIDERS['osm']) is True
    with pytest.raises(ValueError, match='listings source'):
        dashboard._local_discovery_filter(config, PROVIDERS['tinyfish'])
    config.icp.local_business_discovery = False
    assert dashboard._local_discovery_filter(config, PROVIDERS['tinyfish']) is False


@pytest.mark.asyncio
async def test_manual_discovery_passes_local_filter_to_pipeline(monkeypatch, tmp_path):
    from sellbird import config as config_module, pipeline

    config = SimpleNamespace(icp=SimpleNamespace(local_business_discovery=True))
    state = StateManager(str(tmp_path / 'db.sqlite'))
    seen = {}

    async def fake_run(*args, **kwargs):
        seen.update(kwargs)
        return SimpleNamespace(discover={}, profiled_companies=0,
                               profile_observations=0, errors=[])

    class Request:
        async def json(self):
            return {'provider': 'osm'}

    monkeypatch.setattr(dashboard, '_state', lambda: state)
    monkeypatch.setattr(dashboard, '_discovery_task', None)
    monkeypatch.setattr(dashboard, '_discovery_report', None)
    monkeypatch.setattr(dashboard, '_discovery_queries', lambda body, cfg: [object()])
    monkeypatch.setattr(config_module, 'load_config', lambda: config)
    monkeypatch.setattr(pipeline, 'run_prospecting', fake_run)
    response = await dashboard.start_discovery(Request())
    assert response['success']
    await dashboard._discovery_task
    assert seen['no_website_listed'] is True


@pytest.mark.asyncio
async def test_container_dependencies_complete_install_check_without_dotvenv(monkeypatch, tmp_path):
    state = StateManager(str(tmp_path / 'db.sqlite'))
    monkeypatch.setattr(dashboard, 'PACKAGE_ROOT', tmp_path)
    monkeypatch.setattr(dashboard, 'PROJECT_ROOT', tmp_path)
    monkeypatch.setattr(dashboard, 'is_checkout', lambda path: True)
    monkeypatch.setattr(dashboard, '_state', lambda: state)
    monkeypatch.setattr(dashboard, '_read_env_file', lambda: {})
    monkeypatch.setattr(dashboard, '_current_provider', lambda: 'smtp')
    monkeypatch.setattr(dashboard, '_resolve_config_file', lambda: tmp_path / 'absent.yaml')

    async def no_rows(*args, **kwargs):
        return []

    monkeypatch.setattr(dashboard, 'query_db', no_rows)
    result = await dashboard.get_setup_status()
    assert next(check for check in result['checks'] if check['id'] == 'venv')['done'] is True
