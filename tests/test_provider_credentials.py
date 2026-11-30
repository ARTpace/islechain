"""Provider credential vault compatibility and failure isolation."""
import base64
import json
import os
from unittest.mock import patch

import pytest

from core import provider_credentials as credentials
from core.node_credentials import unprotect


@pytest.fixture
def synthetic_crypto(monkeypatch):
    if os.name != 'nt':
        monkeypatch.setattr(credentials, 'protect', lambda value, context: {
            'storage': 'windows-dpapi-v1',
            'ciphertext': base64.b64encode(value.encode('utf-8')).decode('ascii'),
        })
        monkeypatch.setattr(credentials, 'unprotect', lambda record, context:
                            base64.b64decode(record['ciphertext']).decode('utf-8'))


@pytest.mark.skipif(os.name != 'nt', reason='Windows DPAPI requires Windows')
def test_real_dpapi_vault_roundtrip_context_and_tamper(tmp_path):
    vault = tmp_path / 'credentials' / 'keys.json'
    env_file = tmp_path / 'api.env'
    secret = 'synthetic-provider-secret-12345'
    credentials.save('PROBE_API_KEY', secret, vault_path=vault, env_file=env_file)
    raw = vault.read_text(encoding='utf-8')
    assert secret not in raw
    assert json.loads(raw)['version'] == 1
    record = json.loads(raw)['credentials']['PROBE_API_KEY']
    assert unprotect(record, credentials._CONTEXT_PREFIX + 'PROBE_API_KEY') == secret
    with pytest.raises(ValueError):
        unprotect(record, credentials._CONTEXT_PREFIX + 'OTHER_API_KEY')
    record['ciphertext'] = 'not-base64'
    vault.write_text(json.dumps({'version': 1, 'credentials': {'PROBE_API_KEY': record}}), encoding='utf-8')
    with pytest.raises(credentials.CredentialStoreError) as exc:
        credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file, environment={})
    assert secret not in str(exc.value)


def test_resolution_precedence_and_explicit_legacy_migration(tmp_path, synthetic_crypto):
    vault = tmp_path / 'credentials' / 'keys.json'
    env_file = tmp_path / 'api.env'
    env_file.write_text('# keep\nPROBE_API_KEY=legacy-synthetic\nOTHER=value\n', encoding='utf-8')
    assert credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file,
                               environment={'PROBE_API_KEY': 'environment-synthetic'}) == 'environment-synthetic'
    assert credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file,
                               environment={}) == 'legacy-synthetic'
    credentials.save('PROBE_API_KEY', 'vault-synthetic', vault_path=vault, env_file=env_file)
    assert credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file,
                               environment={'PROBE_API_KEY': 'stale-environment'}) == 'vault-synthetic'
    assert 'PROBE_API_KEY=' not in env_file.read_text(encoding='utf-8')
    assert 'OTHER=value' in env_file.read_text(encoding='utf-8')


def test_batch_encryption_failure_preserves_vault_and_legacy(tmp_path, synthetic_crypto):
    vault = tmp_path / 'keys.json'
    env_file = tmp_path / 'api.env'
    credentials.save('EXISTING_API_KEY', 'existing-synthetic', vault_path=vault, env_file=env_file)
    env_file.write_text('EXISTING_API_KEY=old-existing\nNEW_API_KEY=old-new\n', encoding='utf-8')
    vault_before = vault.read_bytes()
    env_before = env_file.read_bytes()
    with patch('core.provider_credentials.protect', side_effect=ValueError('unavailable')):
        with pytest.raises(ValueError):
            credentials.save_many({'EXISTING_API_KEY': 'new-existing', 'NEW_API_KEY': 'new-secret'},
                                  vault_path=vault, env_file=env_file)
    assert vault.read_bytes() == vault_before
    assert env_file.read_bytes() == env_before


def test_vault_write_failure_does_not_remove_legacy(tmp_path):
    vault = tmp_path / 'keys.json'
    env_file = tmp_path / 'api.env'
    env_file.write_text('PROBE_API_KEY=legacy-synthetic\n', encoding='utf-8')
    before = env_file.read_bytes()
    with patch('core.provider_credentials.protect', return_value={
        'storage': 'windows-dpapi-v1', 'ciphertext': 'synthetic-ciphertext',
    }), patch('core.provider_credentials.atomic_write_json', side_effect=OSError('locked')):
        with pytest.raises(OSError):
            credentials.save('PROBE_API_KEY', 'new-synthetic', vault_path=vault, env_file=env_file)
    assert not vault.exists()
    assert env_file.read_bytes() == before


def test_blank_deletes_and_omitted_key_preserves(tmp_path, synthetic_crypto):
    vault = tmp_path / 'keys.json'
    env_file = tmp_path / 'api.env'
    env_file.write_text('FIRST_API_KEY=legacy-first\nSECOND_API_KEY=legacy-second\n', encoding='utf-8')
    credentials.save_many({'FIRST_API_KEY': 'first-synthetic', 'SECOND_API_KEY': 'second-synthetic'},
                          vault_path=vault, env_file=env_file)
    credentials.save_many({'SECOND_API_KEY': 'updated-second'}, vault_path=vault, env_file=env_file)
    assert credentials.resolve('FIRST_API_KEY', vault_path=vault, env_file=env_file,
                               environment={}) == 'first-synthetic'
    credentials.save('FIRST_API_KEY', '', vault_path=vault, env_file=env_file)
    assert credentials.resolve('FIRST_API_KEY', vault_path=vault, env_file=env_file,
                               environment={}) == ''
    assert credentials.resolve('SECOND_API_KEY', vault_path=vault, env_file=env_file,
                               environment={}) == 'updated-second'
    stored = json.loads(vault.read_text(encoding='utf-8'))['credentials']
    assert 'FIRST_API_KEY' not in stored and 'SECOND_API_KEY' in stored


def test_revocation_survives_legacy_cleanup_failure(tmp_path, synthetic_crypto):
    vault = tmp_path / 'keys.json'
    env_file = tmp_path / 'api.env'
    env_file.write_text('PROBE_API_KEY=legacy-synthetic\nOTHER=value\n', encoding='utf-8')
    before = env_file.read_bytes()
    with patch('core.provider_credentials.atomic_write_text', side_effect=OSError('locked')):
        with pytest.raises(OSError):
            credentials.save('PROBE_API_KEY', '', vault_path=vault, env_file=env_file)
    assert env_file.read_bytes() == before
    assert json.loads(vault.read_text(encoding='utf-8'))['revoked'] == ['PROBE_API_KEY']
    assert credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file,
                               environment={'PROBE_API_KEY': 'stale-environment'}) == ''
    credentials.save('PROBE_API_KEY', 'reactivated-synthetic', vault_path=vault, env_file=env_file)
    assert credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file,
                               environment={}) == 'reactivated-synthetic'
    assert json.loads(vault.read_text(encoding='utf-8'))['revoked'] == []


@pytest.mark.parametrize('stored', [
    '{broken',
    '[]',
    '{"version": null, "credentials": {}}',
    '{"version": true, "credentials": {}}',
    '{"version": 2, "credentials": {}}',
    '{"version": 1, "credentials": []}',
    '{"version": 1, "credentials": {}, "revoked": {}}',
    '{"version": 1, "credentials": {}, "revoked": ["BAD=KEY"]}',
    '{"version": 1, "credentials": {"BAD=KEY": {"storage": "windows-dpapi-v1"}}}',
    '{"version": 1, "credentials": {"PROBE_API_KEY": {"storage": "plaintext"}}}',
])
def test_corrupt_or_unsupported_vault_fails_closed(tmp_path, stored):
    vault = tmp_path / 'keys.json'
    env_file = tmp_path / 'api.env'
    vault.write_text(stored, encoding='utf-8')
    before = vault.read_bytes()
    with pytest.raises(credentials.CredentialStoreError):
        credentials.resolve('PROBE_API_KEY', vault_path=vault, env_file=env_file,
                            environment={'PROBE_API_KEY': 'fallback-must-not-be-used'})
    assert vault.read_bytes() == before
