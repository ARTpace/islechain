"""拖拽安装技能的端到端接口测试。

覆盖三种拖入形态：文件夹、ZIP、裸 SKILL.md，以及失败路径。
写入限定在临时账号目录，不碰真实用户数据。
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPT = r'''
import io
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}

import main
from fastapi.testclient import TestClient

# 把技能目录指向临时目录，测试绝不写进真实用户数据
tmp_root = Path(tempfile.mkdtemp(prefix='skill-drop-test-'))
main.USER_DATA_DIR = str(tmp_root)
main.USERS_FILE = str(tmp_root / 'users.json')   # 用户表必须显式指到临时目录，否则会覆盖真实账号
import routers.ability_packs as ability_packs
ability_packs._library_dir = lambda: tmp_root / 'ability-library'

main.save_users({'tester': {'token': 'test-token'}})
client = TestClient(main.app)
# 技能接口做同源校验，真实浏览器请求会自带 origin；这里补上等价的头
headers = {'Authorization': 'Bearer test-token', 'Origin': 'http://testserver'}

from routers.ability_packs import _library_dir
root = Path(_library_dir()) / 'skills'
root.mkdir(parents=True, exist_ok=True)

def cleanup():
    for name in ('e2e-skill', 'e2e-folder', 'e2e-zip', 'e2e-bare', 'e2e-conflict',
                 'e2e-evil', 'e2e-nested'):
        folder = root / name
        if folder.is_dir():
            shutil.rmtree(folder, ignore_errors=True)

cleanup()

def skill_md(name):
    return ('---\nname: %s\ndescription: "端到端测试技能"\nmode: auto\n---\n\n# 规则\n\n正文\n' % name).encode('utf-8')

def post(name, paths, files):
    data = {'name': name, 'paths': json.dumps(paths)}
    payload = [('files', (item[0], item[1])) for item in files]
    return client.post('/api/packs/skills/drop', data=data, files=payload, headers=headers)

# 文件夹
res = post('e2e-folder', ['SKILL.md', 'references/extra.md'],
           [('SKILL.md', skill_md('e2e-folder')), ('references/extra.md', b'# extra')])
assert res.status_code == 201, (res.status_code, res.text)
assert res.json()['name'] == 'e2e-folder', res.text
assert (root / 'e2e-folder' / 'SKILL.md').is_file()
assert (root / 'e2e-folder' / 'references' / 'extra.md').is_file()

# ZIP
buffer = io.BytesIO()
with zipfile.ZipFile(buffer, 'w') as bundle:
    bundle.writestr('SKILL.md', skill_md('e2e-zip'))
    bundle.writestr('notes.md', 'note')
res = post('e2e-zip', [], [('bundle.zip', buffer.getvalue())])
assert res.status_code == 201, (res.status_code, res.text)
assert res.json()['name'] == 'e2e-zip', res.text
assert (root / 'e2e-zip' / 'SKILL.md').is_file()

# ZIP 里多包一层目录
buffer = io.BytesIO()
with zipfile.ZipFile(buffer, 'w') as bundle:
    bundle.writestr('wrapper/SKILL.md', skill_md('e2e-nested'))
res = post('e2e-nested', [], [('bundle.zip', buffer.getvalue())])
assert res.status_code == 201, (res.status_code, res.text)
assert res.json()['name'] == 'e2e-nested', res.text
cleanup()

# 裸 SKILL.md
res = post('e2e-bare', ['SKILL.md'], [('SKILL.md', skill_md('e2e-bare'))])
assert res.status_code == 201, (res.status_code, res.text)
assert res.json()['name'] == 'e2e-bare', res.text

# 同名冲突
first = post('e2e-conflict', ['SKILL.md'], [('SKILL.md', skill_md('e2e-conflict'))])
assert first.status_code == 201, (first.status_code, first.text)
second = post('e2e-conflict', ['SKILL.md'], [('SKILL.md', skill_md('e2e-conflict'))])
assert second.status_code == 409, (second.status_code, second.text)

# 缺 SKILL.md
res = post('e2e-none', ['readme.md'], [('readme.md', b'# only readme')])
assert res.status_code == 400, (res.status_code, res.text)

# 路径穿越
res = post('e2e-evil', ['../evil.md', 'SKILL.md'],
           [('../evil.md', b'x'), ('SKILL.md', skill_md('e2e-evil'))])
assert res.status_code == 400, (res.status_code, res.text)
assert not (root / 'e2e-evil').exists()

# paths 与 files 数量对不上
res = post('e2e-bad', ['SKILL.md', 'other.md'], [('SKILL.md', skill_md('e2e-bad'))])
assert res.status_code == 400, (res.status_code, res.text)

# 装完后能出现在技能列表里
res = client.get('/api/packs/skills', headers=headers)
assert res.status_code == 200, res.text
names = [item['name'] for item in res.json()['items']]
assert 'e2e-bare' in names, names

cleanup()
print('OK')
'''


class SkillDropEndpointTests(unittest.TestCase):
    def test_drop_skill_endpoint(self):
        """子进程里跑，避免污染真实账号目录与模块级状态。"""
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'run_drop.py'
            script.write_text(SCRIPT, encoding='utf-8')
            env = dict(os.environ)
            env['ART_CANVAS_TEST_USER'] = 'tester'
            env['PYTHONPATH'] = str(root) + os.pathsep + env.get('PYTHONPATH', '')
            result = subprocess.run(
                [sys.executable, str(script)], cwd=str(root), env=env,
                capture_output=True, text=True, timeout=180,
            )
            self.assertIn('OK', result.stdout, (result.stdout[-3000:], result.stderr[-3000:]))


if __name__ == '__main__':
    unittest.main()
