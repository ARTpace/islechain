"""记忆演进：改事实要覆盖旧的，不能越改越多。"""
import tempfile
import unittest
from importlib import import_module
from pathlib import Path

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入

ability_packs = import_module("routers.ability_packs")


class MemoryConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _facts(self, persona_id='custom:memo'):
        return ability_packs.read_persona_facts(ability_packs.memory_path(persona_id, self.root))

    def test_near_duplicate_updates_in_place(self):
        first = ability_packs.add_role_memory(
            'custom:memo', '用户叫宇良，聊天时直接叫名字就行。', account=self.root)['saved']
        again = ability_packs.add_role_memory(
            'custom:memo', '用户叫宇良，聊天时直接叫名字就行', account=self.root)
        self.assertTrue(again.get('updated'))
        self.assertEqual(again['saved']['id'], first['id'])
        self.assertEqual(len(self._facts()), 1)

    def test_replaces_disables_old_and_writes_new(self):
        ability_packs.add_role_memory('custom:memo', '用户叫宇良，聊天时直接叫名字就行。', account=self.root)
        ability_packs.add_role_memory('custom:memo', '用户偏好冷色调，排斥粉彩小清新。', account=self.root)
        result = ability_packs.add_role_memory(
            'custom:memo', '用户现用名：煜亮，打招呼直接叫名字。',
            replaces='用户叫宇良', account=self.root)
        self.assertEqual(len(result['superseded']), 1)
        facts = self._facts()
        old = [item for item in facts.values() if '宇良' in item['text']][0]
        self.assertFalse(old['enabled'])
        self.assertIn('superseded_by', old)
        self.assertEqual(len([item for item in facts.values() if item.get('enabled', True)]), 2)

    def test_similar_hint_then_replace_by_id(self):
        old = ability_packs.add_role_memory(
            'custom:memo', '用户叫宇良，聊天时直接叫名字就行。', account=self.root)['saved']
        result = ability_packs.add_role_memory(
            'custom:memo', '用户现用名：煜亮。打招呼时直接叫名字即可。', account=self.root)
        self.assertTrue(result['similar'])
        self.assertIn(old['id'], [row['id'] for row in result['similar']])
        self.assertIn('replaces', result['hint'])
        fixed = ability_packs.add_role_memory(
            'custom:memo', '用户现用名：煜亮。打招呼时直接叫名字即可。',
            replaces=old['id'], account=self.root)
        self.assertEqual(len(fixed['superseded']), 1)
        self.assertFalse(self._facts()[old['id']]['enabled'])
        self.assertEqual(ability_packs.forget_role_memory('custom:memo', old['id'], account=self.root)['disabled'], 0)

    def test_pinned_entry_cannot_be_forgotten(self):
        saved = ability_packs.add_role_memory(
            'custom:memo', '不要把生日告诉别人。', pinned=True, account=self.root)['saved']
        result = ability_packs.forget_role_memory('custom:memo', saved['id'], account=self.root)
        self.assertEqual(result['disabled'], 0)
        self.assertEqual(len(result['protected']), 1)
        self.assertTrue(self._facts()[saved['id']]['enabled'])

    def test_forget_accepts_entry_id(self):
        saved = ability_packs.add_role_memory('custom:memo', '用户叫宇良。', account=self.root)['saved']
        self.assertEqual(ability_packs.forget_role_memory(
            'custom:memo', saved['id'], account=self.root)['disabled'], 1)
        self.assertFalse(self._facts()[saved['id']]['enabled'])

    def test_value_change_supersedes_old_param(self):
        old = ability_packs.add_role_memory(
            'custom:memo', '出图固定 1024x1024、步数 28，不要用 900 的尺寸。',
            track='work', kind='param', account=self.root)['saved']
        result = ability_packs.add_role_memory(
            'custom:memo', '出图固定参数：1280x1280、步数 32，此后不再使用 1024x1024/28 的旧参数。',
            track='work', kind='param', account=self.root)
        facts = self._facts()
        self.assertFalse(facts[old['id']]['enabled'])
        self.assertEqual(len(result['superseded']), 1)
        self.assertEqual(len([item for item in facts.values() if item.get('enabled', True)]), 1)

    def test_value_change_without_track_still_supersedes(self):
        old = ability_packs.add_role_memory(
            'custom:memo', '出图固定 1024x1024、步数 28。', track='work', kind='param',
            account=self.root)['saved']
        ability_packs.add_role_memory(
            'custom:memo', '出图改用 1600x1600、步数 44，1024x1024/28 不再用。', account=self.root)
        self.assertFalse(self._facts()[old['id']]['enabled'])

    def test_unrelated_memory_is_added_not_merged(self):
        ability_packs.add_role_memory('custom:memo', '用户叫宇良。', account=self.root)
        ability_packs.add_role_memory('custom:memo', '出图固定 1024×1024，步数 28。',
                                      track='work', kind='param', account=self.root)
        self.assertEqual(len(self._facts()), 2)

    def test_deduplicate_merges_value_conflict(self):
        ability_packs.add_role_memory('custom:memo', '出图固定 1024x1024、步数 28。',
                                      track='work', kind='param', account=self.root)
        path = ability_packs.memory_path('custom:memo', self.root)
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(path) as entries:
            entries['role-dup00002'] = {
                'id': 'role-dup00002', 'text': '出图固定 1280x1280、步数 32。',
                'enabled': True, 'pinned': False, 'source': 'role',
                'track': 'work', 'kind': 'param', 'created_at': '2099-01-01T00:00:00'}
        self.assertEqual(ability_packs.deduplicate_memory_file(path), 1)
        facts = self._facts()
        self.assertEqual(len(facts), 1)
        self.assertIn('1280x1280', list(facts.values())[0]['text'])

    def test_deduplicate_merges_near_duplicates(self):
        ability_packs.add_role_memory('custom:memo', '用户叫宇良，聊天时直接叫名字就行。',
                                      account=self.root)
        path = ability_packs.memory_path('custom:memo', self.root)
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(path) as entries:
            entries['role-dup00001'] = {'id': 'role-dup00001', 'text': '用户叫宇良，聊天时直接叫名字',
                                        'enabled': True, 'pinned': False, 'source': 'role',
                                        'created_at': '2099-01-01T00:00:00'}
        removed = ability_packs.deduplicate_memory_file(path)
        self.assertEqual(removed, 1)
        facts = self._facts()
        self.assertEqual(len(facts), 1)
        self.assertIn('用户叫宇良', list(facts.values())[0]['text'])
