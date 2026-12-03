"""记忆整理（dream）：语义去重、合并、忘过时项，并可整轮往返撤销。"""
import asyncio
import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入

ability_packs = import_module("routers.ability_packs")
dream = import_module("core.persona_memory_dream")


def make_caller(plan, verify=None):
    async def call(system_prompt, payload):
        if system_prompt is dream.VERIFY_PROMPT:
            return json.dumps(verify or {'ok': True, 'issues': []}, ensure_ascii=False)
        return json.dumps(plan, ensure_ascii=False)
    return call


class MemoryDreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.id = 'custom:dream'

    def tearDown(self):
        self.tmp.cleanup()

    @property
    def path(self):
        return ability_packs.memory_path(self.id, self.root)

    def facts(self):
        return ability_packs.read_persona_facts(self.path)

    def seed(self):
        first = ability_packs.add_role_memory(self.id, '用户叫宇良，聊天时直接叫名字就行。', account=self.root)['saved']
        second = ability_packs.add_role_memory(self.id, '用户现用名：煜亮。打招呼时直接叫名字。', account=self.root)['saved']
        ability_packs.add_role_memory(self.id, '用户偏好冷色调和赛博朋克质感。', account=self.root)
        return first['id'], second['id']

    def run_dream(self, plan, verify=None):
        return asyncio.run(dream.dream_memory(self.path, call=make_caller(plan, verify)))

    def plan_merge(self, first, second):
        rest = [key for key in self.facts() if key not in (first, second)][0]
        return {'groups': [
            {'ids': [first, second], 'relation': 'same_meaning',
             'text': '用户现用名煜亮，打招呼直接叫名字。', 'keep': second},
            {'ids': [rest], 'relation': 'distinct'},
        ], 'forget': []}

    def test_merge_same_meaning_keeps_one_and_records_revision(self):
        first, second = self.seed()
        report = self.run_dream(self.plan_merge(first, second))
        self.assertTrue(report['changed'])
        self.assertEqual(report['merged'], 1)
        facts = self.facts()
        self.assertNotIn(first, facts)           # 合掉的条目真删，不留灰条
        self.assertEqual(len(facts), 2)
        self.assertEqual(facts[second]['text'], '用户现用名煜亮，打招呼直接叫名字。')
        self.assertEqual(len(dream.live_entries(facts)), 2)
        self.assertTrue(dream.list_revisions(self.path))
        raw = dream.facts_file(self.path).read_text(encoding='utf-8')
        self.assertNotIn('用户叫宇良', raw)

    def test_restore_brings_back_before_snapshot(self):
        first, second = self.seed()
        before = self.facts()
        report = self.run_dream(self.plan_merge(first, second))
        dream.restore_revision(self.path, report['revision'])
        after = self.facts()
        self.assertEqual(set(after), set(before))
        self.assertTrue(after[first]['enabled'])

    def test_forget_obsolete(self):
        first, second = self.seed()
        rest = [key for key in self.facts() if key not in (first, second)][0]
        plan = {'groups': [{'ids': [second], 'relation': 'distinct'},
                           {'ids': [rest], 'relation': 'distinct'}],
                'forget': [{'ids': [first], 'reason': 'obsolete'}]}
        report = self.run_dream(plan)
        self.assertEqual(report['forgotten'], 1)
        self.assertNotIn(first, self.facts())    # 忘记＝真删

    def test_stale_disabled_entries_are_purged(self):
        first, second = self.seed()
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(self.path) as entries:
            entries[first]['enabled'] = False
        report = self.run_dream({'groups': [], 'forget': []})
        self.assertEqual(report['purged'], 1)
        self.assertNotIn(first, self.facts())
        self.assertIn(second, self.facts())

    def test_verifier_rejects_and_writes_nothing(self):
        first, second = self.seed()
        with self.assertRaises(dream.DreamRejected):
            self.run_dream(self.plan_merge(first, second), verify={'ok': False, 'issues': ['误合并']})
        self.assertTrue(self.facts()[first]['enabled'])
        self.assertFalse(dream.list_revisions(self.path))

    def test_uncovered_entry_is_kept_as_is(self):
        first, second = self.seed()
        plan = {'groups': [{'ids': [first], 'relation': 'distinct'}], 'forget': []}
        report = self.run_dream(plan)
        self.assertFalse(report['changed'])
        self.assertTrue(self.facts()[second]['enabled'])

    def test_pinned_entry_is_never_touched(self):
        first, second = self.seed()
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(self.path) as entries:
            entries[first]['pinned'] = True
        rest = [key for key in self.facts() if key not in (first, second)][0]
        plan = {'groups': [{'ids': [second], 'relation': 'distinct'},
                           {'ids': [rest], 'relation': 'distinct'}], 'forget': []}
        self.run_dream(plan)
        facts = self.facts()
        self.assertTrue(facts[first]['enabled'])
        self.assertTrue(facts[first]['pinned'])

    def test_disabled_entry_is_ignored(self):
        first, second = self.seed()
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(self.path) as entries:
            entries[second]['enabled'] = False
        rest = [key for key in self.facts() if key not in (first, second)][0]
        plan = {'groups': [{'ids': [first, second], 'relation': 'same_meaning',
                            'text': '用户现用名煜亮。'},
                           {'ids': [rest], 'relation': 'distinct'}], 'forget': []}
        report = self.run_dream(plan)
        facts = self.facts()
        self.assertEqual(report['merged'], 0)
        self.assertNotEqual(facts[first]['text'], '用户现用名煜亮。')
        self.assertNotIn(second, facts)        # 停用条目不再参与整理，顺手清掉

    def test_literal_duplicate_is_merged_before_model(self):
        self.seed()
        from core.persona_facts import edit_persona_facts
        with edit_persona_facts(self.path) as entries:
            dup = dict(next(iter(entries.values())))
            dup['id'] = 'dup-copy'
            entries['dup-copy'] = dup
        before = len(self.facts())
        report = self.run_dream({'groups': [], 'forget': []})
        self.assertEqual(report['merged'], 1)          # 完全一样的两条，不用模型就该收掉
        self.assertEqual(len(self.facts()), before - 1)

    def test_merging_unknown_id_is_rejected(self):
        self.seed()
        plan = {'groups': [{'ids': ['不存在', '也不存在'], 'relation': 'same_meaning', 'text': 'x'}], 'forget': []}
        with self.assertRaises(dream.DreamRejected):
            self.run_dream(plan)
