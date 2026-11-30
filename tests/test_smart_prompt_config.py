"""智能提示词配置接口与设置页静态资源的回归测试。

背景：routers/smart_prompt.py 从 main.py 拆出时漏掉了 _config_file()，
导致 GET/POST /api/smart-prompt/config 抛 NameError → 500；
两个设置页把 tailwindcss-cdn.js 的路径少写了一层 js/ → 404；
本地 vendor 化的 Play CDN 需静默官方「请勿用于生产」警告，且两页缓存版本一致。

子进程隔离：所有写入落在临时 ART_CANVAS_HOME，绝不碰真实用户数据。
"""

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
import json
import os
from pathlib import Path

import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}

import main
from fastapi.testclient import TestClient
# routers 包是惰性导出（PEP 562），from routers import smart_prompt 会拿到 router 对象
import importlib
smart_prompt = importlib.import_module('routers.smart_prompt')

tmp = os.environ['ART_CANVAS_HOME']
main.USERS_FILE = os.path.join(tmp, 'users.json')
main.save_users({'tester': {'token': 'test-token'}})
client = TestClient(main.app)
headers = {'Authorization': 'Bearer test-token', 'Origin': 'http://testserver'}

# _config_file 必须与 core/smart_prompt.py 的读写位置一致，避免存两份配置
import inspect
assert 'smart_prompt_config_path' in inspect.getsource(smart_prompt._config_file), \
    '配置路径没有走 main 的账号目录'

res = client.get('/api/smart-prompt/config', headers=headers)
assert res.status_code == 200, (res.status_code, res.text)
assert res.json()['channel'] == 'api', res.text

saved = client.post('/api/smart-prompt/config',
                    json={'channel': 'api', 'provider_id': 'probe'}, headers=headers)
assert saved.status_code == 200, (saved.status_code, saved.text)
assert saved.json()['provider_id'] == 'probe', saved.text

again = client.get('/api/smart-prompt/config', headers=headers)
assert again.status_code == 200 and again.json()['provider_id'] == 'probe', again.text

# 写入必须落在隔离目录的统一布局里，绝不碰真实用户数据
from core import user_paths
written = Path(user_paths.ability_path(tmp, 'smart_prompt_config'))
assert written.is_file(), '配置没有落盘到 ability-library/smart-prompt/config.json'
assert json.loads(written.read_text(encoding='utf-8'))['provider_id'] == 'probe', '落盘内容不对'
assert json.loads(written.read_text(encoding='utf-8'))['version'] == 1, '新配置必须带版本号'

# 旧的无版本字典仍可读；更新时保留未知扩展并升级为 v1
legacy = json.loads(written.read_text(encoding='utf-8'))
legacy.pop('version')
legacy['provider_id'] = 'legacy-provider'
legacy['future_extension'] = {'keep': True}
written.write_text(json.dumps(legacy), encoding='utf-8')
res = client.get('/api/smart-prompt/config', headers=headers)
assert res.status_code == 200 and res.json()['provider_id'] == 'legacy-provider', res.text
saved = client.post('/api/smart-prompt/config', json={'channel': 'api', 'provider_id': 'probe'}, headers=headers)
assert saved.status_code == 200, saved.text
upgraded = json.loads(written.read_text(encoding='utf-8'))
assert upgraded['version'] == 1 and upgraded['future_extension'] == {'keep': True}, upgraded

# 损坏/未来版本必须显式失败且保留原文件
valid = written.read_bytes()
for bad in ('{broken', '{"version": null}', '{"version": true}', '{"version": 2}', '[]'):
    written.write_text(bad, encoding='utf-8')
    res = client.get('/api/smart-prompt/config', headers=headers)
    assert res.status_code == 503, (bad, res.status_code, res.text)
    assert written.read_text(encoding='utf-8') == bad, '读取失败不能覆盖原文件'
written.write_bytes(valid)

# 原子替换失败必须返回 503，旧配置保持完整
from unittest.mock import patch
with patch('prompt.config.atomic_write_json', side_effect=OSError('locked')):
    res = client.post('/api/smart-prompt/config', json={'channel': 'api', 'provider_id': 'should-not-save'}, headers=headers)
assert res.status_code == 503, res.text
assert written.read_bytes() == valid, '保存失败不能破坏旧配置'

# 设置页引用的 vendor 脚本必须真实存在，且本地化版本不再输出 CDN 生产警告
import re
vendor = Path('static/vendor/js/tailwindcss-cdn.js').read_text(encoding='utf-8')
assert 'console.warn("cdn.tailwindcss.com should not be used in production' not in vendor, \
    'vendor 脚本又带回了官方 CDN 生产警告'
versions = set()
for page in ('static/setting/api-settings.html', 'static/setting/comfyui-settings.html'):
    text = Path(page).read_text(encoding='utf-8')
    assert '/static/vendor/js/tailwindcss-cdn.js' in text, page + ' 引用路径不对'
    versions.update(re.findall(r'tailwindcss-cdn\.js\?v=([^"&]+)', text))
assert len(versions) == 1, '两个设置页的 vendor 缓存版本不一致: ' + str(versions)

print('SMART_PROMPT_CONFIG_OK')
'''


class SmartPromptConfigTest(unittest.TestCase):
    def test_config_roundtrip_and_vendor_paths(self):
        with tempfile.TemporaryDirectory(prefix='smart-prompt-config-test-') as tmp:
            env = isolated_env(tmp)
            result = subprocess.run(
                [sys.executable, '-c', SCRIPT], cwd=str(ROOT), env=env,
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0,
                             f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}')
            self.assertIn('SMART_PROMPT_CONFIG_OK', result.stdout)


if __name__ == '__main__':
    unittest.main()
