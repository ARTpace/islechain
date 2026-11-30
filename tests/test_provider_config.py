"""Provider storage compatibility, recommendations and public credential projection."""
import json
from pathlib import Path
from unittest.mock import patch

import pytest

from core.provider_credentials import CredentialStoreError
from providers.catalog import builtin_default_models
from providers.config import ProviderConfigError, ProviderStore, normalize_provider, public_provider, validate_provider_ids


def test_empty_store_does_not_install_recommendations(tmp_path):
    store = ProviderStore(tmp_path / 'user' / 'providers.json', tmp_path / 'app')
    assert store.load() == []
    store.save([])
    stored = json.loads(Path(store.path).read_text(encoding='utf-8'))
    assert stored == {'version': 1, 'providers': []}


def test_legacy_migration_preserves_user_changes_and_strips_secrets(tmp_path):
    app = tmp_path / 'app'
    app.mkdir()
    legacy = [{
        'id': 'legacy',
        'api_key': 'synthetic-legacy-secret',
        'rh_workflows': [{'id': 'kept'}],
        'image_generation_endpoint': '/images',
    }]
    (app / 'api_providers.json').write_text(json.dumps(legacy), encoding='utf-8')
    store = ProviderStore(tmp_path / 'user' / 'providers.json', app)
    loaded = store.load()
    assert loaded[0]['id'] == 'legacy'
    assert loaded[0]['rh_workflows'] == [{'id': 'kept'}]
    assert loaded[0]['image_generation_endpoint'] == '/images'
    persisted = Path(store.path).read_text(encoding='utf-8')
    assert 'synthetic-legacy-secret' not in persisted
    assert 'api_key' not in persisted
    store.save([{'id': 'custom', 'api_key': 'synthetic-new-secret', 'custom_field': 'discarded'}])
    assert store.load()[0]['id'] == 'custom'
    persisted = Path(store.path).read_text(encoding='utf-8')
    assert 'synthetic-new-secret' not in persisted
    assert 'custom_field' not in persisted
    assert 'synthetic-legacy-secret' in (app / 'api_providers.json').read_text(encoding='utf-8')


def test_existing_modelscope_defaults_are_persisted(tmp_path):
    store = ProviderStore(tmp_path / 'providers.json', tmp_path / 'app')
    store.save([{'id': 'modelscope'}])
    providers = store.load()
    assert providers[0]['ms_loras']
    assert json.loads(Path(store.path).read_text(encoding='utf-8')) == {'version': 1, 'providers': providers}
    providers[0]['ms_loras'][0]['name'] = 'changed locally'
    assert store.load()[0]['ms_loras'][0]['name'] != 'changed locally'


def test_normalization_and_visitor_key_masking(monkeypatch):
    monkeypatch.delenv('CUSTOM_API_KEY', raising=False)
    provider = normalize_provider({'id': ' custom ', 'name': ' Custom ', 'protocol': 'codex',
                                   'image_request_mode': 'invalid', 'chat_models': ['chat'],
                                   'model_labels': {'chat': ' Name ', 'not-selected': 'Hidden'}})
    assert provider['model_labels'] == {'chat': 'Name'}
    assert provider['image_request_mode'] == 'openai'
    result = public_provider(provider, read_key=lambda _: '123456789secret', visitor=True)
    assert result['has_key'] is True
    assert 'key_preview' not in result
    assert result['image_models'] == ['gpt-image-2']
    assert '123456789secret' not in repr(result)
    assert 'key_preview' not in public_provider(provider, read_key=lambda _: '123456789secret')
    assert '123456789secret' not in repr(public_provider(provider, read_key=lambda _: '123456789secret'))


def test_rh_and_volcengine_public_projection_only_exposes_presence():
    keys = {
        'RUNNINGHUB_API_KEY': 'synthetic-rh-free',
        'RUNNINGHUB_WALLET_API_KEY': 'synthetic-rh-wallet',
        'VOLCENGINE_AK': 'synthetic-volc-ak',
        'VOLCENGINE_SK': 'synthetic-volc-sk',
    }
    def read_key(key):
        return keys.get(key, '')

    rh = public_provider(normalize_provider({'id': 'runninghub'}), read_key=read_key)
    assert rh['has_rh_free_key'] is True and rh['has_rh_wallet_key'] is True
    assert rh['has_volc_ak'] is False and rh['has_volc_sk'] is False
    volc = public_provider(normalize_provider({'id': 'volcengine'}), read_key=read_key)
    assert volc['has_volc_ak'] is True and volc['has_volc_sk'] is True
    assert volc['has_rh_free_key'] is False and volc['has_rh_wallet_key'] is False
    assert all(secret not in repr(rh) and secret not in repr(volc) for secret in keys.values())


@pytest.mark.parametrize('stored', [
    '{broken',
    '{"version": null, "providers": []}',
    '{"version": true, "providers": []}',
    '{"version": 2, "providers": []}',
    '{"version": 1, "providers": {}}',
    '{"version": 1, "providers": ["invalid"]}',
])
def test_corrupt_or_unsupported_provider_config_fails_closed(tmp_path, stored):
    path = tmp_path / 'providers.json'
    path.write_text(stored, encoding='utf-8')
    before = path.read_bytes()
    with pytest.raises(ProviderConfigError):
        ProviderStore(path, tmp_path / 'app').load()
    assert path.read_bytes() == before


def test_provider_atomic_write_failure_preserves_previous_envelope(tmp_path):
    path = tmp_path / 'providers.json'
    store = ProviderStore(path, tmp_path / 'app')
    store.save([{'id': 'before'}])
    before = path.read_bytes()
    with patch('core.json_store.os.replace', side_effect=PermissionError('locked')), pytest.raises(OSError):
        store.save([{'id': 'after'}])
    assert path.read_bytes() == before
    assert list(tmp_path.glob('.tmp_*')) == []


def test_provider_ids_cannot_share_a_credential_name(tmp_path):
    path = tmp_path / 'providers.json'
    store = ProviderStore(path, tmp_path / 'app')
    with pytest.raises(ProviderConfigError):
        store.save([{'id': 'custom'}, {'id': 'CUSTOM'}])
    assert not path.exists()


def test_legacy_migration_write_failure_leaves_no_plaintext_target(tmp_path):
    app = tmp_path / 'app'
    app.mkdir()
    legacy = app / 'api_providers.json'
    legacy.write_text(json.dumps([{'id': 'legacy', 'api_key': 'synthetic-legacy-secret'}]), encoding='utf-8')
    target = tmp_path / 'user' / 'providers.json'
    with patch('providers.config.atomic_write_json', side_effect=OSError('locked')):
        with pytest.raises(ProviderConfigError):
            ProviderStore(target, app).load()
    assert not target.exists()
    assert 'synthetic-legacy-secret' in legacy.read_text(encoding='utf-8')


def test_model_catalog_returns_independent_lists():
    first = builtin_default_models('codex')
    first[0].clear()
    assert builtin_default_models('codex')[0] == ['gpt-image-2']


def test_provider_route_preserves_extensions_and_primary_selection(monkeypatch):
    import ast
    import asyncio
    from types import SimpleNamespace

    from fastapi import HTTPException

    import core.model_availability as availability
    from providers.config import provider_key_env

    monkeypatch.setattr(availability, 'invalidate', lambda: None)
    source = ast.parse(Path('routers/config.py').read_text(encoding='utf-8'))
    node = next(item for item in source.body if isinstance(item, ast.AsyncFunctionDef) and item.name == 'save_providers')
    node.decorator_list = []
    node.args.args[0].annotation = None
    saved, env = [], []
    old = [{'id': 'custom', 'rh_workflows': [{'id': 'kept'}], 'model_capabilities': {'image': {'type': 'image'}}}]
    context = {
        'provider_store': lambda: SimpleNamespace(load=lambda: old, save=lambda items: saved.append(items)),
        'normalize_provider': normalize_provider, 'provider_key_env': provider_key_env,
        'validate_provider_ids': validate_provider_ids,
        'visible_provider': lambda provider: public_provider(provider, read_key=lambda _: ''),
        'HTTPException': HTTPException,
        '_main': SimpleNamespace(update_env_values=lambda values: env.append(values), reload_env_globals=lambda: None)
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), '<provider-route>', 'exec'), context)
    def payload(data):
        return SimpleNamespace(primary=data.get('primary', False), api_key=None,
                               dict=lambda **kwargs: dict(data))
    result = asyncio.run(context['save_providers']([payload({'id': 'custom', 'primary': True}),
                                                   payload({'id': 'other', 'primary': True})]))
    assert [provider['primary'] for provider in result['providers']] == [False, True]
    assert saved[0][0]['rh_workflows'] == old[0]['rh_workflows']
    assert saved[0][0]['model_capabilities'] == old[0]['model_capabilities']
    assert env == [], 'omitted keys must not overwrite saved credentials'
    result = asyncio.run(context['save_providers']([]))
    assert result == {'providers': []}
    assert saved[-1] == []


def test_provider_route_maps_rh_and_volcengine_credentials_without_persisting_them(monkeypatch):
    import ast
    import asyncio
    from types import SimpleNamespace

    from fastapi import HTTPException

    import core.model_availability as availability
    from core.provider_credentials import CredentialStoreError
    from providers.config import provider_key_env

    monkeypatch.setattr(availability, 'invalidate', lambda: None)
    source = ast.parse(Path('routers/config.py').read_text(encoding='utf-8'))
    node = next(item for item in source.body if isinstance(item, ast.AsyncFunctionDef) and item.name == 'save_providers')
    node.decorator_list = []
    node.args.args[0].annotation = None
    saved, credentials, env = [], [], []
    context = {
        'provider_store': lambda: SimpleNamespace(load=lambda: [], save=lambda items: saved.append(items)),
        'normalize_provider': normalize_provider,
        'provider_key_env': provider_key_env,
        'validate_provider_ids': validate_provider_ids,
        'visible_provider': lambda provider: public_provider(provider, read_key=lambda _: ''),
        'CredentialStoreError': CredentialStoreError,
        'HTTPException': HTTPException,
        '_main': SimpleNamespace(
            save_api_credentials=lambda values: credentials.append(values),
            update_env_values=lambda values: env.append(values),
            reload_env_globals=lambda: None,
        ),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), '<provider-route>', 'exec'), context)

    def payload(data):
        values = {
            'primary': False, 'api_key': None, 'rh_free_key': None,
            'rh_wallet_key': None, 'volc_ak': None, 'volc_sk': None,
            **data,
        }
        return SimpleNamespace(
            primary=values['primary'],
            api_key=values['api_key'],
            rh_free_key=values['rh_free_key'],
            rh_wallet_key=values['rh_wallet_key'],
            volc_ak=values['volc_ak'],
            volc_sk=values['volc_sk'],
            dict=lambda **kwargs: {key: value for key, value in values.items()
                                   if key not in kwargs.get('exclude', set())},
        )

    result = asyncio.run(context['save_providers']([
        payload({'id': 'custom'}),
        payload({'id': 'runninghub', 'rh_free_key': '', 'rh_wallet_key': 'synthetic-wallet'}),
        payload({'id': 'volcengine', 'volc_ak': 'synthetic-ak', 'volc_sk': '',
                 'volc_project_name': 'synthetic-project', 'volc_region': 'synthetic-region'}),
    ]))
    assert credentials == [{
        'RUNNINGHUB_API_KEY': '',
        'RUNNINGHUB_WALLET_API_KEY': 'synthetic-wallet',
        'VOLCENGINE_AK': 'synthetic-ak',
        'VOLCENGINE_SK': '',
    }]
    assert env == []
    serialized = repr(saved)
    assert all(secret not in serialized for secret in ('synthetic-wallet', 'synthetic-ak'))
    assert saved[0][2]['volc_project_name'] == 'synthetic-project'
    assert saved[0][2]['volc_region'] == 'synthetic-region'
    assert result['providers'][1]['has_rh_free_key'] is False


def test_payload_key_reuse_requires_the_saved_request_address():
    import ast
    from types import SimpleNamespace

    from fastapi import HTTPException
    from tools.api_compat import api_root

    source = ast.parse(Path('routers/config.py').read_text(encoding='utf-8'))
    node = next(item for item in source.body if isinstance(item, ast.FunctionDef) and item.name == 'payload_api_key')
    reads = []

    def exact(provider_id):
        if provider_id == 'missing':
            raise HTTPException(status_code=404, detail='missing')
        return {'id': provider_id, 'base_url': 'https://example.invalid/v1'}

    context = {
        'api_root': api_root, 'HTTPException': HTTPException,
        'ProviderConfigError': ProviderConfigError,
        'CredentialStoreError': CredentialStoreError,
        '_main': SimpleNamespace(get_api_provider_exact=exact,
                                 get_provider_api_key=lambda provider_id: reads.append(provider_id) or 'synthetic-saved-key'),
    }
    exec(compile(ast.Module(body=[node], type_ignores=[]), '<provider-key-reuse>', 'exec'), context)
    resolve_key = context['payload_api_key']
    same = SimpleNamespace(api_key='', provider_id='custom', base_url='https://example.invalid/v1/')
    changed = SimpleNamespace(api_key='', provider_id='custom', base_url='https://other.invalid/v1')
    assert resolve_key(same) == 'synthetic-saved-key'
    with pytest.raises(HTTPException) as exc:
        resolve_key(changed)
    assert exc.value.status_code == 400
    assert reads == ['custom']
    explicit = SimpleNamespace(api_key='synthetic-explicit-key', provider_id='custom', base_url=changed.base_url)
    assert resolve_key(explicit) == 'synthetic-explicit-key'
