"""用户覆盖层、内置只读基线与临时文件隔离的回归测试。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCRIPT = r'''
import hashlib
import json
import os
from pathlib import Path

import core.user_paths as paths
_real_migrate_legacy_paths = paths.migrate_legacy_paths
paths.migrate_legacy_paths = lambda *args, **kwargs: []

from prompt import preset, builder, knowledge, config
from core import smart_prompt, wildcard_engine

root = Path(os.environ['ART_CANVAS_HOME'])
assert Path(preset.PRESETS_DIR) == root / 'ability-library' / 'smart-prompt' / 'presets'
assert Path(preset.BUILTIN_PRESETS_DIR) == Path('prompt/presets').resolve()
assert preset._read_index()['selected_preset_id'] == ''
ids = [item['id'] for item in preset.list_presets()]
assert 'default' in ids and len(ids) > 1
default_name = preset.get_preset('default')['name']

builtin_preset = preset.BUILTIN_PRESETS_DIR / 'preset-anime01.json'
builtin_hash = hashlib.sha256(builtin_preset.read_bytes()).hexdigest()
original_name = preset.get_preset('preset-anime01')['name']
preset.update_preset('preset-anime01', {'name': '用户动漫预设'})
assert preset.get_preset('preset-anime01')['name'] == '用户动漫预设'
assert (preset.PRESETS_DIR / 'preset-anime01.json').is_file()
assert hashlib.sha256(builtin_preset.read_bytes()).hexdigest() == builtin_hash
assert preset.delete_preset('preset-anime01') is True
assert preset.get_preset('preset-anime01')['name'] == original_name
assert preset.delete_preset('preset-anime01') is False

before = set(preset.PRESETS_DIR.glob('*.json'))
preset.reorder_presets(list(reversed(ids)))
assert set(preset.PRESETS_DIR.glob('*.json')) == before, '重排不能把内置预设复制成用户文件'
custom = preset.create_preset({'name': '我的预设'})
assert (preset.PRESETS_DIR / (custom['id'] + '.json')).is_file()
try:
    preset.create_preset({'id': '../bad', 'name': '非法 ID'})
except ValueError:
    pass
else:
    raise AssertionError('预设 ID 路径穿越未被拒绝')
assert preset.get_preset('../bad') is None

assert preset.import_presets({'presets': [{'id': 'imported', 'name': '导入预设'}]}, mode='replace') == 1
assert not (preset.PRESETS_DIR / 'default.json').exists()
assert preset.get_preset('default')['name'] == default_name, '替换导入不能删除内置基线'
assert preset.get_preset('imported')['name'] == '导入预设'

assert Path(builder.CUSTOM_TEMPLATES_DIR) == root / 'ability-library' / 'prompt-templates' / 'custom'
builder.save_custom_template('mine', '# 我的模板\n{{knowledge}}')
assert builder._load_template('mine').startswith('# 我的模板')
assert builder._load_template('../default') is None
assert builder.delete_custom_template('../default') is False
assert any(item['name'] == 'mine' and not item['builtin'] for item in builder.list_templates())

assert Path(knowledge.USER_KNOWLEDGE_FILE) == root / 'ability-library' / 'knowledge' / 'entries.json'
knowledge.add_entry('测试术语', ['测试'], '用户知识')
assert knowledge.USER_KNOWLEDGE_FILE.is_file()
assert json.loads(knowledge.USER_KNOWLEDGE_FILE.read_text(encoding='utf-8'))[0]['term'] == '测试术语'

builtin = root / 'wildcard-builtin'
builtin.mkdir()
(builtin / 'same.txt').write_text('内置选项\n', encoding='utf-8')
engine = wildcard_engine.WildcardEngine(str(builtin))
(engine.imported_dir / 'same.txt').write_text('用户选项\n', encoding='utf-8')
assert engine.get_wildcard('same') == ['用户选项']
assert engine.save_wildcard('same', '用户覆盖\n', overwrite=True)['success']
assert engine.get_wildcard('../same') == []
assert engine.get_wildcard_text('..\\same') == ''
assert engine.delete_wildcard('../same')['success'] is False
assert engine.delete_wildcard('same')['success']
assert engine.get_wildcard('same') == ['内置选项']
assert engine.delete_wildcard('same')['success'] is False
outside_wildcard = root / 'outside-wildcard.txt'
outside_wildcard.write_text('目录外内容\n', encoding='utf-8')
for directory, name in ((engine.imported_dir, 'escape_imported'),
                        (builtin, 'escape_builtin')):
    try:
        (directory / (name + '.txt')).symlink_to(outside_wildcard)
    except OSError:
        continue
    assert engine.resolve('__' + name + '__') == '__' + name + '__', '符号链接不能逃逸通配符根目录'
default_engine = wildcard_engine.WildcardEngine()
assert default_engine.imported_dir == root / 'wildcards' / 'imported'

def fake_download(url, destination):
    Path(destination).write_text('下载选项\n', encoding='utf-8')

wildcard_engine.temp_dir = lambda subdir=None: str(root / 'temp' / (subdir or ''))
wildcard_engine.urllib.request.urlretrieve = fake_download
result = default_engine.import_from_url('https://example.invalid/wildcards.txt')
assert result['success'], result
assert not any(path.is_file() for path in (root / 'temp').rglob('*')), 'URL 导入必须清理临时文件'

assert Path(config.API_PROVIDERS_PATH) == root / 'api_providers.json'
assert Path(smart_prompt.API_PROVIDERS_FILE) == root / 'api_providers.json'

import providers.config as provider_config
paths.migrate_legacy_paths = _real_migrate_legacy_paths
ProviderStore = provider_config.ProviderStore
legacy_provider_dir = root / 'legacy-provider'
legacy_provider_dir.mkdir()
legacy_providers = [{'id': 'legacy', 'name': '旧提供商'}]
(legacy_provider_dir / 'api_providers.json').write_text(
    json.dumps(legacy_providers, ensure_ascii=False), encoding='utf-8'
)
provider_store = ProviderStore(root / 'api_providers.json', legacy_provider_dir)
assert provider_store.load()[0]['id'] == 'legacy'
assert (legacy_provider_dir / 'api_providers.json').is_file()
provider_path = root / 'api_providers.json'
assert json.loads(provider_path.read_text(encoding='utf-8'))['version'] == 1
provider_path.unlink()
assert ProviderStore(provider_path, legacy_provider_dir).load()[0]['id'] == 'legacy'
assert provider_path.is_file(), '用户配置被删除后应重新从旧副本安全恢复'
failed_path = root / 'failed-api-providers.json'
failed_store = ProviderStore(failed_path, legacy_provider_dir)
real_provider_write = provider_config.atomic_write_json

def fail_provider_migration(*args, **kwargs):
    raise OSError('模拟迁移失败')

provider_config.atomic_write_json = fail_provider_migration
try:
    try:
        failed_store.load()
    except provider_config.ProviderConfigError:
        pass
    else:
        raise AssertionError('迁移失败必须显式报错，不能静默返回空配置')
finally:
    provider_config.atomic_write_json = real_provider_write
assert not failed_path.exists(), '迁移失败不能写入空配置并阻断下次恢复'
print('DATA_LAYOUT_OK')
'''


class DataLayoutTest(unittest.TestCase):
    def test_builtin_baseline_and_user_overlays(self):
        with tempfile.TemporaryDirectory(prefix='data-layout-test-') as tmp:
            env = dict(os.environ, ART_CANVAS_HOME=tmp, ISLECHAIN_HOME=tmp)
            result = subprocess.run(
                [sys.executable, '-c', SCRIPT], cwd=str(ROOT), env=env,
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0,
                             f'stdout:\n{result.stdout}\nstderr:\n{result.stderr}')
            self.assertIn('DATA_LAYOUT_OK', result.stdout)


if __name__ == '__main__':
    unittest.main()
