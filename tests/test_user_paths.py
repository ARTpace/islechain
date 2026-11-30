"""角色域统一布局与旧数据迁移的回归测试。

背景：2026-11-29 之前记忆 / 便笺 / 定时任务按 accounts/<user>/ 隔离，
与全局共用的角色本体分裂；现统一收进 <数据根>/ability-library/。

子进程隔离：ART_CANVAS_HOME 指向临时目录，绝不碰真实用户数据与工程目录。
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = r'''
import importlib
import json
import os
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from core import user_paths

root = Path(os.environ['ART_CANVAS_HOME'])
lib = root / 'ability-library'

# 1. 所有角色域键都收敛到 ability-library 下
for key in ('personas', 'schedules', 'party_runs', 'template_packs',
            'smart_prompt_config', 'smart_prompt_presets', 'auto_memory',
            'knowledge', 'prompt_templates', 'provider_credentials'):
    assert user_paths.ability_path(root, key).startswith(str(lib)), key
assert user_paths.ability_subpath(lib, 'schedules') == str(lib / 'schedules')
from core.provider_credentials import provider_credentials_path
assert provider_credentials_path(root) == lib / 'credentials' / 'api-provider-keys.json'

# 2. 构造旧 accounts 数据
admin = root / 'accounts' / 'admin'
mem = admin / 'persona-memories'
mem.mkdir(parents=True)
h = 'a' * 64
(mem / (h + '.json')).write_text(json.dumps({'m1': {'text': '记住结论'}}), encoding='utf-8')
(mem / (h + '.desk')).write_text(json.dumps({'text': '便笺'}), encoding='utf-8')
files = mem / (h + '.files')
files.mkdir()
(files / 'brief.md').write_text('交付截图', encoding='utf-8')
schedules = admin / 'agent-schedules'
schedules.mkdir()
(schedules / 'job.json').write_text(json.dumps({'persona_id': 'custom:x'}), encoding='utf-8')
runs = admin / 'party-runs'
runs.mkdir()
(runs / 'run.json').write_text(json.dumps({'id': 'run'}), encoding='utf-8')
(admin / 'smart-prompt-config.json').write_text(json.dumps({'provider_id': 'probe'}), encoding='utf-8')
presets = admin / 'smart-prompt-presets'
presets.mkdir()
(presets / 'one.json').write_text('{}', encoding='utf-8')

# 3. 一次性迁移：只复制、不删旧、不覆盖已有、不重复执行
moved = user_paths.migrate_legacy_persona_data(root)
assert moved, '没有迁移任何文件'
assert json.loads((lib / 'personas' / h / 'memory.json').read_text(encoding='utf-8'))['m1']['text'] == '记住结论'
assert json.loads((lib / 'personas' / h / 'desk.json').read_text(encoding='utf-8'))['text'] == '便笺'
assert (lib / 'personas' / h / 'files' / 'brief.md').read_text(encoding='utf-8') == '交付截图'
assert (lib / 'schedules' / 'job.json').is_file()
assert (lib / 'party-runs' / 'run.json').is_file()
assert json.loads((lib / 'smart-prompt' / 'config.json').read_text(encoding='utf-8'))['provider_id'] == 'probe'
assert (lib / 'smart-prompt' / 'presets' / 'one.json').is_file()
assert (lib / '.persona-layout-migrated').is_file()
assert (mem / (h + '.json')).is_file(), '旧目录必须原样保留'
assert user_paths.migrate_legacy_persona_data(root) == [], '重复启动不应重复迁移'

# 3.1 缓存与临时目录分层，旧数据复制迁移可校验、不覆盖、不删源
assert user_paths.user_cache_dir() == str(root / 'cache')
assert Path(user_paths.temp_dir('probe')).name == 'probe'
legacy = root / 'legacy'
legacy.mkdir()
(legacy / 'one.txt').write_text('旧数据', encoding='utf-8')
(legacy / 'tree').mkdir()
(legacy / 'tree' / 'a.txt').write_text('A', encoding='utf-8')
(legacy / 'tree' / 'b.txt').write_text('B', encoding='utf-8')
target = root / 'new-data'
target.mkdir()
(target / 'one.txt').write_text('用户新数据', encoding='utf-8')
(target / 'tree').mkdir()
(target / 'tree' / 'a.txt').write_text('用户修改', encoding='utf-8')
copied = user_paths.migrate_legacy_paths('probe', [(legacy / 'one.txt', target / 'one.txt'),
                                                   (legacy / 'tree', target / 'tree')])
assert copied == ['new-data/tree'], copied
assert (legacy / 'one.txt').is_file(), '迁移不能删除旧文件'
assert (legacy / 'tree' / 'b.txt').is_file(), '迁移不能删除旧目录'
assert (target / 'one.txt').read_text(encoding='utf-8') == '用户新数据'
assert (target / 'tree' / 'a.txt').read_text(encoding='utf-8') == '用户修改'
assert (target / 'tree' / 'b.txt').read_text(encoding='utf-8') == 'B'
manifest = json.loads((root / 'logs' / 'migrations' / 'probe.json').read_text(encoding='utf-8'))
statuses = {(Path(e['source']).name, e['status']) for e in manifest['entries']}
assert ('one.txt', 'conflict') in statuses
assert ('b.txt', 'copied') in statuses
b_entry = next(e for e in manifest['entries'] if Path(e['source']).name == 'b.txt')
assert b_entry['sha256'] == sha256((target / 'tree' / 'b.txt').read_bytes()).hexdigest()
probe_pairs = [(legacy / 'one.txt', target / 'one.txt'), (legacy / 'tree', target / 'tree')]
manifest_path = root / 'logs' / 'migrations' / 'probe.json'
manifest_before = manifest_path.read_bytes()
assert user_paths.migrate_legacy_paths('probe', probe_pairs) == []
assert manifest_path.read_bytes() == manifest_before, '源数据未变化时不应重复写清单'
(legacy / 'tree' / 'c.txt').write_text('C', encoding='utf-8')
assert user_paths.migrate_legacy_paths('probe', probe_pairs) == ['new-data/tree']
assert (target / 'tree' / 'c.txt').read_text(encoding='utf-8') == 'C'
assert user_paths.migrate_legacy_paths('probe', [(legacy / 'tree', target / 'tree')]) == []
assert (target / 'tree' / 'c.txt').read_text(encoding='utf-8') == 'C'

# 3.2 排他创建竞争时不能删除另一进程已创建的目标
race_source = root / 'race-source.txt'
race_target = root / 'race-target.txt'
race_source.write_text('源数据', encoding='utf-8')
real_link = os.link

def racing_link(source, destination):
    if Path(destination) == race_target:
        race_target.write_bytes('另一进程的数据'.encode('utf-8'))
        raise FileExistsError(str(race_target))
    return real_link(source, destination)

with patch.object(user_paths.os, 'link', racing_link):
    race_record = user_paths._copy_legacy_file(race_source, race_target)
assert race_record['status'] == 'conflict'
assert race_target.read_bytes() == '另一进程的数据'.encode('utf-8')

rollback_source = root / 'rollback-source.txt'
rollback_target = root / 'rollback-target.txt'
rollback_source.write_text('旧数据', encoding='utf-8')
def modify_then_fail(source, destination):
    Path(destination).write_text('并发修改', encoding='utf-8')
    raise OSError('injected metadata failure')
with patch.object(user_paths.shutil, 'copystat', modify_then_fail):
    try:
        user_paths._copy_legacy_file(rollback_source, rollback_target)
    except OSError:
        pass
    else:
        raise AssertionError('应注入复制元数据失败')
assert rollback_target.read_text(encoding='utf-8') == '并发修改'

# 3.3 目标删除后必须重新迁移；用户主动修改则保留且不反复搬运
retry_source = root / 'retry-source.txt'
retry_target = root / 'retry-target.txt'
retry_source.write_text('可恢复数据', encoding='utf-8')
retry_pairs = [(retry_source, retry_target)]
assert user_paths.migrate_legacy_paths('retry', retry_pairs) == ['retry-target.txt']
retry_target.unlink()
assert user_paths.migrate_legacy_paths('retry', retry_pairs) == ['retry-target.txt']
assert retry_target.read_text(encoding='utf-8') == '可恢复数据'
retry_target.write_text('用户修改', encoding='utf-8')
assert user_paths.migrate_legacy_paths('retry', retry_pairs) == []
assert retry_target.read_text(encoding='utf-8') == '用户修改'

conflict_source = root / 'conflict-source.txt'
conflict_target = root / 'conflict-target.txt'
conflict_source.write_text('旧数据', encoding='utf-8')
conflict_target.write_text('用户数据', encoding='utf-8')
conflict_pairs = [(conflict_source, conflict_target)]
assert user_paths.migrate_legacy_paths('conflict-retry', conflict_pairs) == []
conflict_manifest = root / 'logs' / 'migrations' / 'conflict-retry.json'
conflict_before = conflict_manifest.read_bytes()
assert user_paths.migrate_legacy_paths('conflict-retry', conflict_pairs) == []
assert conflict_manifest.read_bytes() == conflict_before
conflict_target.unlink()
assert user_paths.migrate_legacy_paths('conflict-retry', conflict_pairs) == ['conflict-target.txt']
assert conflict_target.read_text(encoding='utf-8') == '旧数据'

retry_tree_source = root / 'retry-tree-source'
retry_tree_target = root / 'retry-tree-target'
retry_tree_source.mkdir()
(retry_tree_source / 'a.txt').write_text('A', encoding='utf-8')
(retry_tree_source / 'b.txt').write_text('B', encoding='utf-8')
retry_tree_pairs = [(retry_tree_source, retry_tree_target)]
assert user_paths.migrate_legacy_paths('tree-retry', retry_tree_pairs) == ['retry-tree-target']
(retry_tree_target / 'b.txt').unlink()
assert user_paths.migrate_legacy_paths('tree-retry', retry_tree_pairs) == ['retry-tree-target']
assert (retry_tree_target / 'b.txt').read_text(encoding='utf-8') == 'B'

project = root / 'legacy-project'
(project / 'output').mkdir(parents=True)
(project / 'output' / 'keep.png').write_bytes(b'png')
assert user_paths.migrate_project_user_data(str(project), str(root)) == ['output']
assert (project / 'output' / 'keep.png').is_file(), '启动迁移必须保留工程旧副本'
assert (root / 'output' / 'keep.png').read_bytes() == b'png'
alternate_home = root / 'alternate-home'
alternate_project = root / 'alternate-project'
(alternate_project / 'output').mkdir(parents=True)
(alternate_project / 'output' / 'other.png').write_bytes(b'other')
assert user_paths.migrate_project_user_data(str(alternate_project), str(alternate_home)) == ['output']
assert (alternate_home / 'output' / 'other.png').read_bytes() == b'other'
assert (alternate_project / 'output' / 'other.png').is_file()

# 4. 业务模块全部走统一布局（不再出现 accounts/*）
# 导入 main 前先掐掉工程目录迁出，避免测试动到仓库 data/
import core.user_paths
core.user_paths.migrate_project_user_data = lambda *a, **k: []
core.user_paths.migrate_legacy_paths = lambda *a, **k: []
import core.media_migration
core.media_migration.migrate = lambda *a, **k: {}

import main
assert Path(main.ability_library_dir()) == lib
assert Path(main.smart_prompt_config_path()) == Path(user_paths.ability_path(root, 'smart_prompt_config'))
assert Path(main.smart_presets_dir()) == Path(user_paths.ability_path(root, 'smart_prompt_presets'))
packs = importlib.import_module('routers.ability_packs')
key = sha256(b'custom:x').hexdigest()
assert packs.memory_path('custom:x') == lib / 'personas' / key / 'memory.json'
assert packs._desk_path('custom:x') == lib / 'personas' / key / 'desk.json'
assert packs.desk_files('custom:x') == lib / 'personas' / key / 'files'
assert Path(packs.schedule_folder()) == lib / 'schedules'
assert Path(packs.template_pack_folder()) == lib / 'agent-template-packs'
assert Path(packs._library_dir()) == lib
ps = importlib.import_module('routers.persona_system')
assert ps.party_run_path('p').parent == lib / 'party-runs'
from core.agent_schedule import tick_records
assert tick_records(root) == [lib / 'schedules' / 'job.json']

# 5. 显式传库根与默认路径一致：后台线程和请求上下文读到的是同一份数据
assert packs.memory_path('custom:x', lib) == packs.memory_path('custom:x')

# 6. 运行期写入点全部落在隔离用户根
rodin = importlib.import_module('routers.rodin3d')
tripo = importlib.import_module('routers.tripo_studio')
cli = importlib.import_module('routers.cli_manager')
comfy = importlib.import_module('routers.comfyui')
provider_config = importlib.import_module('prompt.config')
assert Path(rodin.CONFIG_PATH) == root / 'rodin3d' / 'config.json'
assert Path(rodin.TASK_DIR) == root / 'rodin3d' / 'tasks'
assert Path(tripo._DATA_DIRECTORY) == root / 'tripo-studio'
assert Path(cli.LOG_DIR) == root / 'logs' / 'cli'
assert Path(comfy.COMFYUI_LOG_DIR) == root / 'logs' / 'comfyui'
assert Path(provider_config.API_PROVIDERS_PATH) == root / 'api_providers.json'
comfy_log = root / 'logs' / 'comfyui' / 'comfyui-20261129-000000.log'
comfy_log.parent.mkdir(parents=True, exist_ok=True)
comfy_log.write_text('test', encoding='utf-8')
assert main._find_latest_comfyui_log() == str(comfy_log)

print('PERSONA_LAYOUT_OK')
'''


class UserPathsLayoutTest(unittest.TestCase):
    def test_unified_layout_and_legacy_migration(self):
        with tempfile.TemporaryDirectory(prefix='persona-layout-test-') as tmp:
            env = dict(os.environ, ART_CANVAS_HOME=tmp, ISLECHAIN_HOME=tmp)
            result = subprocess.run(
                [sys.executable, '-c', SCRIPT], cwd=str(ROOT), env=env,
                capture_output=True, text=True, timeout=180,
            )
            self.assertEqual(result.returncode, 0,
                             f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}')
            self.assertIn('PERSONA_LAYOUT_OK', result.stdout)


if __name__ == '__main__':
    unittest.main()
