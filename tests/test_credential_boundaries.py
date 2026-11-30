"""Credential API boundaries run in an isolated user root with synthetic secrets."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def isolated_env(tmp):
    sensitive = ('KEY', 'TOKEN', 'SECRET', 'PASSWORD', 'CREDENTIAL', 'AUTH', '_AK', '_SK')
    env = {key: value for key, value in os.environ.items()
           if not any(marker in key.upper() for marker in sensitive)}
    env.update(ART_CANVAS_HOME=tmp, ISLECHAIN_HOME=tmp)
    return env


SCRIPT = r'''
import asyncio
import contextlib
import importlib
import io
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

repo_root = Path.cwd().resolve()
blocked_files = {'api.env', 'api_providers.json', 'users.json', 'global_config.json',
                 'translate-config.json', 'smart-prompt-config.json'}
blocked_dirs = ('logs', 'data', 'output')
def audit(event, args):
    if event in {'open', 'os.scandir', 'os.listdir'} and args and isinstance(args[0], (str, bytes, os.PathLike)):
        try:
            path = Path(os.fsdecode(args[0])).resolve()
        except (OSError, ValueError):
            return
        if path.parent == repo_root and path.name in blocked_files:
            raise OSError('isolated credential test blocked repository runtime data')
        if path.is_relative_to(repo_root):
            relative = path.relative_to(repo_root)
            if (relative.parts and relative.parts[0] in blocked_dirs
                    or path.is_relative_to(repo_root / 'ability-library' / 'credentials')
                    or path.is_relative_to(repo_root / 'assets' / 'library')
                    or path.is_relative_to(repo_root / 'assets' / 'uploads')):
                raise OSError('isolated credential test blocked repository runtime data')
    if event == 'socket.connect':
        address = args[1] if len(args) > 1 else None
        if isinstance(address, tuple) and address and address[0] not in {'127.0.0.1', '::1', 'localhost'}:
            raise OSError('isolated credential test blocked non-loopback network')
sys.addaudithook(audit)

import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
core.user_paths.migrate_legacy_paths = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}
import providers.config
providers.config.ProviderStore.migrate = lambda self: None

import main
from fastapi import HTTPException
from fastapi.testclient import TestClient

root = Path(os.environ['ART_CANVAS_HOME'])
main.USERS_FILE = str(root / 'users.json')
main.save_users({'tester': {'token': 'synthetic-login-token'}})
client = TestClient(main.app)
headers = {'Authorization': 'Bearer synthetic-login-token', 'Origin': 'http://testserver'}
secrets = [
    'synthetic-custom-key', 'synthetic-rh-free', 'synthetic-rh-wallet',
    'synthetic-volc-ak', 'synthetic-volc-sk', 'synthetic-translate-secret',
    'synthetic-modelscope-token', 'synthetic-angle-key', 'synthetic-upstream-body',
    'synthetic-rh-env-shadow',
]

def assert_public(value):
    text = value if isinstance(value, str) else repr(value)
    assert all(secret not in text for secret in secrets), text
    assert 'key_preview' not in text, text

main.MODELSCOPE_API_KEY = 'synthetic-modelscope-token'
res = client.get('/api/config/token', headers=headers)
assert res.status_code == 200 and res.json() == {'configured': True}, res.text
assert_public(res.text)

payload = [
    {'id': 'custom', 'name': 'Custom', 'base_url': 'https://example.invalid/v1',
     'api_key': 'synthetic-custom-key'},
    {'id': 'runninghub', 'name': 'RunningHub', 'rh_free_key': 'synthetic-rh-free',
     'rh_wallet_key': 'synthetic-rh-wallet'},
    {'id': 'volcengine', 'name': 'Volcengine', 'volc_ak': 'synthetic-volc-ak',
     'volc_sk': 'synthetic-volc-sk', 'volc_project_name': 'synthetic-project',
     'volc_region': 'synthetic-region'},
]
res = client.put('/api/providers', json=payload, headers=headers)
assert res.status_code == 200, res.text
assert_public(res.text)
providers = {item['id']: item for item in res.json()['providers']}
assert providers['custom']['has_key'] is True
assert providers['runninghub']['has_rh_free_key'] is True
assert providers['runninghub']['has_rh_wallet_key'] is True
assert providers['volcengine']['has_volc_ak'] is True
assert providers['volcengine']['has_volc_sk'] is True
assert providers['volcengine']['volc_project_name'] == 'synthetic-project'
assert providers['volcengine']['volc_region'] == 'synthetic-region'
provider_path = root / 'api_providers.json'
vault_path = root / 'ability-library' / 'credentials' / 'api-provider-keys.json'
assert_public(provider_path.read_text(encoding='utf-8'))
assert_public(vault_path.read_text(encoding='utf-8'))
assert json.loads(provider_path.read_text(encoding='utf-8'))['version'] == 1

preserved = [
    {'id': 'custom', 'name': 'Custom', 'base_url': 'https://example.invalid/v1'},
    {'id': 'runninghub', 'name': 'RunningHub'},
    {'id': 'volcengine', 'name': 'Volcengine', 'volc_project_name': 'synthetic-project',
     'volc_region': 'synthetic-region'},
]
res = client.put('/api/providers', json=preserved, headers=headers)
assert res.status_code == 200, res.text
providers = {item['id']: item for item in res.json()['providers']}
assert providers['custom']['has_key'] is True
assert providers['runninghub']['has_rh_free_key'] is True
assert providers['runninghub']['has_rh_wallet_key'] is True
assert providers['volcengine']['has_volc_ak'] is True
assert providers['volcengine']['has_volc_sk'] is True

canvas_tasks = importlib.import_module('routers.canvas_tasks')
os.environ['RUNNINGHUB_API_KEY'] = 'synthetic-rh-env-shadow'
class OutputsClient:
    requests = []
    failure = False
    def __init__(self, *args, **kwargs):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        return False
    async def post(self, url, **kwargs):
        self.requests.append((url, kwargs))
        body = ({'code': 500, 'data': {}, 'error': 'synthetic-upstream-body'}
                if self.failure else {'code': 0, 'data': {'outputs': [{'url': '/output/synthetic.png'}]}})
        return SimpleNamespace(status_code=200, raise_for_status=lambda: None, json=lambda: body)

with patch.object(canvas_tasks.httpx, 'AsyncClient', OutputsClient):
    result = asyncio.run(canvas_tasks.query_image_task(
        SimpleNamespace(provider_id='runninghub', task_id='synthetic-task')))
assert result == {'status': 'succeeded', 'images': ['/output/synthetic.png'], 'task_id': 'synthetic-task'}
assert OutputsClient.requests[0][1]['json'] == {
    'apiKey': 'synthetic-rh-free', 'taskId': 'synthetic-task'}
OutputsClient.failure = True
with patch.object(canvas_tasks.httpx, 'AsyncClient', OutputsClient):
    try:
        asyncio.run(canvas_tasks.query_image_task(
            SimpleNamespace(provider_id='runninghub', task_id='synthetic-task')))
    except HTTPException as exc:
        assert exc.status_code == 502
        assert_public(exc.detail)
    else:
        raise AssertionError('RunningHub 失败响应没有显式报错')

cleared = [
    {'id': 'custom', 'name': 'Custom', 'base_url': 'https://example.invalid/v1', 'api_key': ''},
    {'id': 'runninghub', 'name': 'RunningHub', 'rh_free_key': ''},
    {'id': 'volcengine', 'name': 'Volcengine', 'volc_ak': '',
     'volc_project_name': 'synthetic-project', 'volc_region': 'synthetic-region'},
]
res = client.put('/api/providers', json=cleared, headers=headers)
assert res.status_code == 200, res.text
providers = {item['id']: item for item in res.json()['providers']}
assert providers['custom']['has_key'] is False
assert providers['runninghub']['has_rh_free_key'] is False
assert providers['runninghub']['has_rh_wallet_key'] is True
assert providers['volcengine']['has_volc_ak'] is False
assert providers['volcengine']['has_volc_sk'] is True

main.save_api_credentials({'RUNNINGHUB_API_KEY': 'synthetic-rh-free'})
os.environ['RUNNINGHUB_API_KEY'] = 'synthetic-rh-env-shadow'
vault_before = vault_path.read_bytes()
vault = json.loads(vault_before)
vault['credentials']['RUNNINGHUB_API_KEY']['ciphertext'] = 'not-base64'
vault_path.write_text(json.dumps(vault), encoding='utf-8')
for endpoint in ('/api/providers', '/api/config'):
    res = client.get(endpoint, headers=headers)
    assert res.status_code == 503, (endpoint, res.status_code, res.text)
    assert_public(res.text)
res = client.post('/api/image-task-query', headers=headers,
                  json={'provider_id': 'runninghub', 'task_id': 'synthetic-task'})
assert res.status_code == 503, res.text
assert_public(res.text)
vault_path.write_bytes(vault_before)

provider_before = provider_path.read_bytes()
provider_path.write_text('{broken', encoding='utf-8')
for endpoint in ('/api/providers', '/api/config'):
    res = client.get(endpoint, headers=headers)
    assert res.status_code == 503, (endpoint, res.status_code, res.text)
    assert_public(res.text)
assert provider_path.read_text(encoding='utf-8') == '{broken'
provider_path.write_bytes(provider_before)

translate_path = root / 'translate-config.json'
translate_path.write_text(json.dumps({
    'provider_type': 'baidu', 'baidu_app_id': 'legacy-app',
    'baidu_secret_key': 'synthetic-translate-secret',
    'future_token': 'synthetic-upstream-body',
}), encoding='utf-8')
res = client.get('/api/translate/config', headers=headers)
assert res.status_code == 200, res.text
assert res.json()['baidu_secret_key_configured'] is True
assert 'baidu_secret_key' not in res.json()
assert 'future_token' not in res.json()
assert_public(res.text)
res = client.post('/api/translate/config', json={'baidu_app_id': 'updated-app'}, headers=headers)
assert res.status_code == 200, res.text
stored_translate = translate_path.read_text(encoding='utf-8')
assert 'baidu_secret_key' not in json.loads(stored_translate)
assert 'future_token' not in json.loads(stored_translate)
assert_public(stored_translate)
assert_public(vault_path.read_text(encoding='utf-8'))
res = client.get('/api/translate/config', headers=headers)
assert res.status_code == 200 and res.json()['baidu_secret_key_configured'] is True, res.text
res = client.post('/api/translate/config', json={'baidu_secret_key': ''}, headers=headers)
assert res.status_code == 200, res.text
res = client.get('/api/translate/config', headers=headers)
assert res.status_code == 200 and res.json()['baidu_secret_key_configured'] is False, res.text

translate_before = translate_path.read_bytes()
translate_path.write_text('{broken', encoding='utf-8')
for method in ('get', 'post'):
    res = getattr(client, method)('/api/translate/config', headers=headers, **({'json': {}} if method == 'post' else {}))
    assert res.status_code == 503, (method, res.status_code, res.text)
    assert_public(res.text)
assert translate_path.read_text(encoding='utf-8') == '{broken'
translate_path.write_bytes(translate_before)

api_env = root / 'api.env'
api_env.write_text('NONSECRET=value\n', encoding='utf-8')
before = api_env.read_bytes()
for secret_key in ('PROBE_API_KEY', 'PROBE_TOKEN', 'PROBE_SECRET', 'PROBE_PASSWORD',
                   'PROBE_CREDENTIAL', 'PROBE_AK', 'PROBE_SK'):
    try:
        main.update_env_values({secret_key: 'synthetic-upstream-body'})
    except ValueError:
        pass
    else:
        raise AssertionError('非凭据环境更新接口接受了 ' + secret_key)
assert api_env.read_bytes() == before

angle = importlib.import_module('routers.angle')
class FakeResponse:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self.body = body
        self.text = json.dumps(body)
    def json(self):
        return self.body

class SubmitFailureClient:
    def __init__(self, *args, **kwargs):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *args):
        return False
    async def post(self, *args, **kwargs):
        return FakeResponse(403, {'error': 'synthetic-upstream-body'})

class TaskFailureClient(SubmitFailureClient):
    async def get(self, *args, **kwargs):
        return FakeResponse(200, {'task_status': 'FAILED', 'error': 'synthetic-upstream-body'})

request = SimpleNamespace(api_key='synthetic-angle-key', prompt='synthetic prompt',
                          image_urls=['data:image/png;base64,AA=='], client_id=None,
                          task_id='synthetic-task')
output = io.StringIO()
with patch.object(angle.httpx, 'AsyncClient', SubmitFailureClient), contextlib.redirect_stdout(output):
    try:
        asyncio.run(angle.generate_angle_cloud(request))
    except HTTPException as exc:
        assert exc.status_code == 403
        assert_public(exc.detail)
    else:
        raise AssertionError('Angle 提交失败没有显式报错')
assert_public(output.getvalue())

async def no_sleep(_):
    pass

output = io.StringIO()
with patch.object(angle.httpx, 'AsyncClient', TaskFailureClient), \
     patch.object(angle.asyncio, 'sleep', no_sleep), contextlib.redirect_stdout(output):
    try:
        asyncio.run(angle.poll_angle_cloud(request))
    except HTTPException as exc:
        assert exc.status_code == 502
        assert_public(exc.detail)
    else:
        raise AssertionError('Angle 失败任务没有立即结束')
assert_public(output.getvalue())

api_settings = Path('static/setting/api-settings.html').read_text(encoding='utf-8')
assert 'key_preview' not in api_settings
for field in ('rh_free_key:item._clearRhFreeKey', 'rh_wallet_key:item._clearRhWalletKey',
              'volc_ak:item._clearVolcAk', 'volc_sk:item._clearVolcSk',
              'baidu_secret_key_configured', 'clearCredentialInputs()'):
    assert field in api_settings, field
angle_settings = Path('static/app/angle.html').read_text(encoding='utf-8')
assert 'modelscope_api_token' not in angle_settings
assert '/api/config/token' not in angle_settings
assert 'api_key' not in angle_settings

print('CREDENTIAL_BOUNDARIES_OK')
'''


class CredentialBoundariesTest(unittest.TestCase):
    def test_isolated_credential_and_config_boundaries(self):
        with tempfile.TemporaryDirectory(prefix='credential-boundaries-test-') as tmp:
            result = subprocess.run(
                [sys.executable, '-c', SCRIPT], cwd=str(ROOT), env=isolated_env(tmp),
                capture_output=True, text=True, timeout=180,
            )
            self.assertEqual(result.returncode, 0,
                             f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}')
            self.assertIn('CREDENTIAL_BOUNDARIES_OK', result.stdout)


if __name__ == '__main__':
    unittest.main()
