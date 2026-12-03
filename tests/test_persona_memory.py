import json
import tempfile
import unittest
from datetime import datetime
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import main
from core.persona_facts import export_legacy_facts, facts_path
ability_packs = import_module("routers.ability_packs")


class PersonaDeskAndMemoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_desk(self, persona_id, text, updated_at=0):
        path = ability_packs._desk_path(persona_id, self.root)
        path.parent.mkdir(parents=True, exist_ok=True)
        main.atomic_write_json(path, {"text": text, "revision": "r1", "updated_at": updated_at}, ensure_ascii=False)

    def test_desk_context_carries_note_and_file_names(self):
        self.write_desk("custom:desk", "用户偏好：先看结论", updated_at=1700000000)
        files = ability_packs.desk_files("custom:desk", self.root)
        files.mkdir(parents=True)
        (files / "brief.md").write_text("交付要附截图", encoding="utf-8")
        (files / "blob.bin").write_bytes(b"x" * 1024)
        context = ability_packs.desk_context("custom:desk", self.root)
        self.assertIn("先看结论", context)
        self.assertIn("brief.md", context)
        self.assertIn("blob.bin", context)
        self.assertIn("最后更新", context)
        previews = ability_packs.desk_file_previews("custom:desk", self.root)
        self.assertEqual([item["text"] for item in previews], ["交付要附截图"])

    def test_empty_desk_adds_no_section(self):
        self.assertEqual(ability_packs.desk_context("custom:empty", self.root), "")

    def test_append_note_keeps_user_text_and_forbids_empty(self):
        self.write_desk("custom:append", "用户写的正文")
        saved = ability_packs.append_desk_note("custom:append", "记住：\n周三交稿", self.root)
        self.assertIn("角色", saved["text"])
        self.assertIn("周三交稿", saved["text"])
        snapshot = ability_packs.desk_snapshot("custom:append", self.root)
        self.assertTrue(snapshot["text"].startswith("用户写的正文"))
        self.assertTrue(snapshot["revision"] != "r1")
        with self.assertRaises(ValueError):
            ability_packs.append_desk_note("custom:append", "   ", self.root)

    def test_memory_candidates_take_json_array_only(self):
        raw = '好的，这是结果：\n```json\n[{"text": "用户喜欢先看结论"}, {"text": "x"}]\n```'
        self.assertEqual(ability_packs.memory_candidates(raw), ["用户喜欢先看结论"])
        self.assertEqual(ability_packs.memory_candidates("没有 JSON"), [])

    def test_memory_duplicate_rules(self):
        entries = {"a": {"text": "用户喜欢先看结论"}}
        self.assertTrue(ability_packs.memory_is_duplicate("用户喜欢先看结论。", entries))
        self.assertFalse(ability_packs.memory_is_duplicate("交付要附截图", entries))

    def test_markdown_facts_become_the_source_without_reimporting_legacy(self):
        from core.persona_memory_timeline import _active_source_groups

        path = self.root / 'memory.json'
        record = {'id': 'legacy', 'text': '归档里的原始事实\n下一行', 'source': 'role',
                  'enabled': True, 'pinned': False, 'track': 'profile', 'created_at': '2026-12-02T09:00:00'}
        main.atomic_write_json(path, {'legacy': record})
        legacy = path.read_bytes()
        self.assertEqual(ability_packs.read_persona_facts(path), {'legacy': record})
        self.assertFalse(facts_path(path).exists())

        self.assertEqual(ability_packs.deduplicate_memory_file(path), 0)
        self.assertFalse(path.exists())
        self.assertEqual(path.with_suffix('.json.legacy.bak').read_bytes(), legacy)
        self.assertEqual(ability_packs.read_persona_facts(path), {'legacy': record})

        facts = facts_path(path)
        facts.write_text(facts.read_text(encoding='utf-8').replace('归档里的原始事实', '手改的角色偏好')
                         + '\n- 新的项目约定\n', encoding='utf-8')
        before = facts.read_bytes()
        self.assertIn('手改的角色偏好', ability_packs.recall_persona_memory('fixture', '', memory_file=path))
        self.assertEqual(_active_source_groups(path, datetime(2026, 12, 2, 10)),
                         {'2026-12-02': ['手改的角色偏好 下一行']})
        self.assertEqual(ability_packs.deduplicate_memory_file(path), 0)
        self.assertEqual(facts.read_bytes(), before)

        ability_packs.set_persona_memory_pin('fixture', '新的项目约定', True, memory_file=path)
        result = ability_packs.recall_persona_memory('fixture', '', memory_file=path)
        self.assertIn('新的项目约定', result)
        self.assertIn('手改的角色偏好', result)
        export_legacy_facts(path)
        self.assertEqual(json.loads(path.read_bytes()), ability_packs.read_persona_facts(path))
        with self.assertRaises(FileExistsError):
            export_legacy_facts(path)
        facts.write_text('- 手工重复\n- 手工重复\n', encoding='utf-8')
        self.assertEqual(len(ability_packs.read_persona_facts(path)), 2)
        self.assertEqual(ability_packs.deduplicate_memory_file(path), 1)
        facts.write_text('', encoding='utf-8')
        self.assertEqual(ability_packs.read_persona_facts(path), {})
        facts.unlink()
        with self.assertRaisesRegex(ValueError, '缺少 facts.md'):
            ability_packs.read_persona_facts(path)

    def test_fact_edits_preserve_an_external_change_and_original_backup(self):
        from core.persona_facts import edit_persona_facts

        path = self.root / 'memory.json'
        main.atomic_write_json(path, {'legacy': {'text': '原有条目'}})
        self.assertEqual(ability_packs.deduplicate_memory_file(path), 0)
        facts = facts_path(path)
        with self.assertRaisesRegex(ValueError, '已更新'):
            with edit_persona_facts(path) as entries:
                entries['legacy']['text'] = '程序编辑'
                facts.write_text('- 外部编辑\n', encoding='utf-8')
        self.assertEqual(facts.read_text(encoding='utf-8'), '- 外部编辑\n')
        self.assertIn('原有条目', path.with_suffix('.json.legacy.bak').read_text(encoding='utf-8'))

    def test_pin_updates_existing_entry_without_replacing_metadata(self):
        path = self.root / 'memory.json'
        entry = {'text': '固定这条', 'enabled': True, 'pinned': False, 'source': 'user'}
        main.atomic_write_json(path, {'a': entry})
        self.assertIn('error', ability_packs.set_persona_memory_pin('role', '找不到', True, memory_file=path))
        self.assertEqual(ability_packs.set_persona_memory_pin('role', '固定这条', True, memory_file=path),
                         {'pinned': True})
        self.assertEqual(ability_packs.read_persona_facts(path), {'a': {**entry, 'pinned': True}})
        self.assertEqual(ability_packs.set_persona_memory_pin('role', '固定这条', False, memory_file=path),
                         {'pinned': False})

    def test_memory_budget_keeps_whole_entries_and_reports_omitted_pins(self):
        path = self.root / 'memory.json'
        first, second = '第一条' * 65, '第二条' * 65
        main.atomic_write_json(path, {
            'a': {'text': first, 'enabled': True, 'pinned': True},
            'b': {'text': second, 'enabled': True, 'pinned': True},
            'c': {'text': '最终交付使用 PNG', 'enabled': True, 'pinned': False},
        }, ensure_ascii=False)

        result = ability_packs.recall_persona_memory('fixture', 'PNG', memory_file=path)

        self.assertIn(first, result)
        self.assertNotIn('第二条', result)
        self.assertIn('另有 1 条固定记忆', result)
        self.assertIn('最终交付使用 PNG', result)

    async def test_memory_debug_matches_real_recall_with_budgets_and_reasons(self):
        import httpx
        from fastapi import FastAPI, HTTPException

        path = self.root / 'memory.json'
        profile = {f'profile-{i}': {'text': f'画像 {i} ' + '甲' * 120, 'track': 'profile'} for i in range(5)}
        work = {'text': '交付图必须四比三', 'track': 'work', 'kind': 'param', 'value': '4:3', 'scope': 'image',
                'confidence': 'explicit', 'ttl_days': 10, 'created_at': '2020-01-01'}
        main.atomic_write_json(path, {**profile, 'expired-work': work,
                                      'credential': {'text': 'api_key=fixture-secret', 'pinned': True},
                                      'disabled': {'text': '停用', 'enabled': False}}, ensure_ascii=False)
        app = FastAPI()
        app.include_router(ability_packs.router)
        persona = {'id': 'custom:debug'}
        endpoint = '/api/packs/personas/custom:debug/memory/debug'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            with patch.object(ability_packs, '_username', side_effect=HTTPException(401, '请先登录')):
                self.assertEqual((await client.get(endpoint)).status_code, 401)
            with (patch.object(ability_packs, 'read_persona', return_value=persona),
                  patch.object(ability_packs, 'memory_path', return_value=path)):
                response = await client.get(endpoint, params={'q': '四比三', 'scope': 'image'})
                self.assertEqual(response.status_code, 200, response.text)
                result = response.json()
                self.assertFalse((path.parent / 'memory' / 'facts.db').exists())
                reasons = {item['id']: item['reason'] for item in result['entries']}
                self.assertEqual(reasons['expired-work'], 'expired')
                self.assertEqual(reasons['credential'], 'sensitive_or_invalid')
                self.assertEqual(reasons['disabled'], 'disabled')
                self.assertNotIn('fixture-secret', response.text)
                self.assertIn('画像记忆因预算未注入', result['text'])
                self.assertEqual(result['budget_tokens'], 2100)
                for segment in result['sections'].values():
                    self.assertLessEqual(segment['estimated_tokens'], segment['budget_tokens'])
                self.assertEqual(result['text'], ability_packs.recall_persona_memory(persona['id'], '四比三', memory_file=path))
                self.assertEqual((await client.get(endpoint, params={'scope': 'unknown'})).status_code, 422)

    def make_global_rules(self, path, rules):
        global_path = ability_packs.global_memory_path(path)
        global_path.parent.mkdir(parents=True, exist_ok=True)
        main.atomic_write_json(global_path, rules, ensure_ascii=False)
        return global_path

    def test_global_rules_come_first_for_every_persona(self):
        path = self.root / 'personas' / 'abc' / 'memory.json'
        path.parent.mkdir(parents=True)
        main.atomic_write_json(path, {'a': {'text': '本角色只写自己的偏好', 'pinned': True}}, ensure_ascii=False)
        self.make_global_rules(path, {
            'g-01': {'id': 'g-01', 'text': '全局：一律先给结论', 'pinned': True, 'enabled': True},
            'g-02': {'id': 'g-02', 'text': '停用的规则', 'pinned': True, 'enabled': False},
        })

        result = ability_packs.assemble_persona_memory(path, '随便问点什么')

        self.assertTrue(result['text'].startswith('【全局规则'))
        self.assertIn('全局：一律先给结论', result['text'])
        self.assertIn('本角色只写自己的偏好', result['text'])
        self.assertNotIn('停用的规则', result['text'])
        self.assertEqual(result['sections']['global']['included_ids'], ['global:g-01'])
        plain = ability_packs.assemble_persona_memory(path, '随便问点什么', memory_global=False)
        self.assertNotIn('全局：一律先给结论', plain['text'])

    def test_global_rules_have_their_own_budget(self):
        path = self.root / 'personas' / 'budget' / 'memory.json'
        path.parent.mkdir(parents=True)
        main.atomic_write_json(path, {'a': {'text': '角色自己的记忆', 'pinned': True}}, ensure_ascii=False)
        self.make_global_rules(path, {
            f'g-{i:02d}': {'id': f'g-{i:02d}', 'text': f'第{i}条全局规则' + '很长的规则内容' * 20,
                          'pinned': True, 'enabled': True} for i in range(1, 6)
        })

        result = ability_packs.assemble_persona_memory(path, '随便问点什么')

        global_section = result['sections']['global']
        self.assertLessEqual(global_section['estimated_tokens'], 300)
        self.assertTrue(global_section['omitted_ids'])
        self.assertIn('条全局规则因预算未注入', global_section['text'])
        self.assertIn('角色自己的记忆', result['text'])

    def test_global_rules_header_states_conversation_priority(self):
        path = self.root / 'personas' / 'prio' / 'memory.json'
        path.parent.mkdir(parents=True)
        main.atomic_write_json(path, {}, ensure_ascii=False)
        self.make_global_rules(path, {'g-01': {'id': 'g-01', 'text': '全局规则', 'pinned': True}})

        text = ability_packs.assemble_persona_memory(path, '随便问点什么')['text']

        self.assertTrue(text.startswith('【全局规则（与当前对话冲突时按对话）】'))

    def test_project_rules_walk_to_git_root_and_stop(self):
        repo = self.root / 'repo'
        (repo / '.git').mkdir(parents=True)
        (repo / 'AGENTS.md').write_text('仓库级规则', encoding='utf-8')
        (repo / 'CLAUDE.md').write_text('仓库级 CLAUDE', encoding='utf-8')
        nested = repo / 'src' / 'app'
        nested.mkdir(parents=True)
        (nested / 'AGENTS.md').write_text('目录级规则', encoding='utf-8')
        outside = self.root / 'outside'
        outside.mkdir()
        (outside / 'AGENTS.md').write_text('仓库外面的规则', encoding='utf-8')

        text = ability_packs.project_rules_text(nested)

        self.assertIn('仓库级规则', text)
        self.assertIn('仓库级 CLAUDE', text)
        self.assertIn('目录级规则', text)
        self.assertNotIn('仓库外面的规则', text)
        self.assertLess(text.index('仓库级规则'), text.index('目录级规则'))
        self.assertEqual(ability_packs.project_rules_text(''), '')
        self.assertEqual(ability_packs.project_rules_text(self.root / 'missing'), '')

    def test_project_rules_are_truncated_not_unbounded(self):
        repo = self.root / 'big'
        repo.mkdir()
        (repo / 'AGENTS.md').write_text('长' * 5000, encoding='utf-8')

        text = ability_packs.project_rules_text(repo)

        self.assertLess(len(text), ability_packs._PROJECT_RULE_CHARS + 100)
        self.assertIn('项目规则过长，已截断', text)

    def test_trial_context_puts_rules_before_dynamic_memory(self):
        path = self.root / 'personas' / 'order' / 'memory.json'
        path.parent.mkdir(parents=True)
        main.atomic_write_json(path, {'a': {'text': '用户喜欢冷色调', 'track': 'profile'}}, ensure_ascii=False)
        self.make_global_rules(path, {'g-01': {'id': 'g-01', 'text': '全局：先给结论', 'pinned': True}})
        repo = self.root / 'work'
        repo.mkdir()
        (repo / 'AGENTS.md').write_text('项目：用简体中文', encoding='utf-8')
        persona = {'id': 'game:order', 'name': '顾临', 'description': '玩法策划'}

        with patch.object(ability_packs, 'read_workspace_settings', return_value={'workdir': str(repo)}):
            sections = ability_packs.trial_context(persona, '随便问点什么', memory_file=path)
        text = '\n'.join(sections)

        self.assertLess(text.index('【全局规则'), text.index('【项目规则】'))
        self.assertIn('项目：用简体中文', text)
        self.assertLess(text.index('【项目规则】'), text.index('参考记忆'))
        self.assertIn('用户喜欢冷色调', sections[-1])
        self.assertNotIn('用户喜欢冷色调', sections[1])

    async def test_workspace_setting_is_global_and_not_stored_in_persona(self):
        import httpx
        from fastapi import FastAPI

        app = FastAPI()
        app.include_router(ability_packs.router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            with (patch.object(ability_packs, '_username', return_value='admin'),
                  patch.object(ability_packs, '_library_dir', return_value=self.root)):
                saved = await client.put('/api/packs/workspace', json={'workdir': r'H:\AI-Tools\islechain'})
                self.assertEqual(saved.status_code, 200, saved.text)
                self.assertEqual(saved.json()['workdir'], r'H:\AI-Tools\islechain')
                self.assertEqual((await client.get('/api/packs/workspace')).json()['workdir'],
                                 r'H:\AI-Tools\islechain')
                self.assertTrue((self.root / 'workspace.json').is_file())
                cleared = await client.put('/api/packs/workspace', json={'workdir': '  '})
                self.assertEqual(cleared.json()['workdir'], '')

        persona = ability_packs.PersonaEdit(name='顾临', workdir=r'H:\AI-Tools\islechain')
        self.assertNotIn('workdir', ability_packs._clean_persona_payload(persona))

    async def test_global_rules_endpoint_adds_and_deletes_rules(self):
        import httpx
        from fastapi import FastAPI, HTTPException

        app = FastAPI()
        app.include_router(ability_packs.router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            with patch.object(ability_packs, '_library_dir', return_value=self.root):
                with patch.object(ability_packs, '_username', return_value='admin'):
                    created = await client.post('/api/packs/memory/global', json={'text': '全局：别用真人肖像'})
                    self.assertEqual(created.status_code, 201, created.text)
                    entry_id = created.json()['id']
                    listed = await client.get('/api/packs/memory/global')
                    self.assertEqual([item['text'] for item in listed.json()['items']], ['全局：别用真人肖像'])
                    deleted = await client.delete(f'/api/packs/memory/global/{entry_id}')
                    self.assertEqual(deleted.status_code, 200, deleted.text)
                    self.assertEqual((await client.get('/api/packs/memory/global')).json()['items'], [])
                with patch.object(ability_packs, '_username', side_effect=HTTPException(401, '请先登录')):
                    self.assertEqual((await client.get('/api/packs/memory/global')).status_code, 401)

    async def test_summarize_only_writes_new_sentences(self):
        persona = {"id": "custom:mem"}
        path = ability_packs.memory_path(persona["id"], self.root)
        path.parent.mkdir(parents=True)
        main.atomic_write_json(
            path, {"a": {"text": "用户喜欢先看结论", "enabled": True, "pinned": False}}, ensure_ascii=False)
        records = [{"messages": [
            {"role": "user", "content": "以后都先给我结论"},
            {"role": "assistant", "content": "好"},
        ]}]
        reply = {"text": json.dumps([{"text": "用户喜欢先看结论"}, {"text": "交付要附截图"}], ensure_ascii=False)}
        with patch("routers.canvas_tasks.canvas_llm", return_value=reply) as model:
            result = await ability_packs.summarize_persona_memory(persona, records, account=self.root)
        model.assert_awaited_once()
        self.assertEqual(result["added"], ["交付要附截图"])
        self.assertEqual(result["skipped"], 1)
        entries = ability_packs.read_persona_facts(path)
        auto = [item for item in entries.values() if item.get("source") == "role"]
        self.assertEqual([item["text"] for item in auto], ["交付要附截图"])

    async def test_summarize_repairs_one_draft_without_resending_conversation(self):
        persona = {'id': 'custom:repair'}
        records = [{'messages': [{'role': 'user', 'content': '不要重发的对话原文'}]}]
        draft = '[{"text": "图标默认用蓝色"}, 7]\ntoken=example-secret'
        fixed = '```json\n[{"text": "图标默认用蓝色", "track": "profile"}]\n```'
        with patch('routers.canvas_tasks.canvas_llm', side_effect=[{'text': draft}, {'text': fixed}]) as llm:
            result = await ability_packs.summarize_persona_memory(
                persona, records, account=self.root, provider='fixture-provider', model='fixture-model')
        self.assertEqual(result['added'], ['图标默认用蓝色'])
        first, repair = [call.args[0] for call in llm.await_args_list]
        self.assertIn('不要重发的对话原文', first.message)
        self.assertNotIn('不要重发的对话原文', repair.message)
        self.assertNotIn('example-secret', repair.message)
        self.assertIn('图标默认用蓝色', repair.message)
        self.assertEqual((repair.provider, repair.model), (first.provider, first.model))

    async def test_memory_channel_falls_back_when_first_provider_fails(self):
        from fastapi import HTTPException

        persona = {'id': 'custom:fallback'}
        records = [{'messages': [{'role': 'user', 'content': '以后交付都附截图'}]}]
        reply = {'text': json.dumps([{'text': '交付要附截图'}], ensure_ascii=False)}
        with (patch.object(ability_packs, 'memory_channel_candidates',
                           return_value=[('dead', ''), ('alive', '')]),
              patch('routers.canvas_tasks.canvas_llm',
                    side_effect=[HTTPException(401, 'Invalid token'), reply]) as model):
            result = await ability_packs.summarize_persona_memory(persona, records, account=self.root)
        self.assertEqual(result['added'], ['交付要附截图'])
        self.assertEqual([call.args[0].provider for call in model.await_args_list], ['dead', 'alive'])
        self.assertEqual(ability_packs._MEMORY_CHANNEL['provider'], 'alive')

    async def test_summary_scrubs_private_data_before_storing(self):
        persona = {'id': 'custom:privacy'}
        records = [{'messages': [{'role': 'user', 'content': '有事发我邮箱'}]}]
        reply = {'text': json.dumps([
            {'text': '用户的邮箱是 yuliang@example.com，电话 13800138000', 'track': 'profile'},
        ], ensure_ascii=False)}
        with patch('routers.canvas_tasks.canvas_llm', return_value=reply):
            await ability_packs.summarize_persona_memory(persona, records, account=self.root)
        stored = list(ability_packs.read_persona_facts(
            ability_packs.memory_path(persona['id'], self.root)).values())
        self.assertEqual(stored[0]['text'], '用户的邮箱是 [邮箱]，电话 [手机号]')

    async def test_active_summary_feeds_facts_before_archive(self):
        from unittest.mock import AsyncMock

        library = self.root / 'ability-library'
        persona = {'id': 'custom:active'}
        conversation = {'id': 'c1', 'persona_id': persona['id'], 'messages': []}
        entry = {'owner': 'o', 'id': 'c1', 'persona_id': persona['id'], 'active': True}
        receipt = self.root / 'receipt.json'
        main.atomic_write_json(receipt, entry)
        batch = (10, '用户：以后出图固定 1024', ['u1', 'a1'])
        with (patch.object(ability_packs, '_active_summary_batch', side_effect=[batch, batch, None]),
              patch.object(ability_packs, '_save_session_summary', new=AsyncMock(return_value=True)),
              patch.object(ability_packs, '_role_summary_conversation', return_value=conversation),
              patch.object(ability_packs, '_compile_auto_summary',
                           new=AsyncMock(return_value='done')) as compile_facts):
            await ability_packs._summarize_active_role(
                self.root / 'summary.json', receipt, entry, persona, conversation, library)
        compile_facts.assert_awaited_once()
        self.assertEqual(compile_facts.await_args.kwargs['daily'], False)
        self.assertIn('1024', compile_facts.await_args.args[2])

    def test_memory_full_evicts_oldest_unpinned_entry(self):
        path = self.root / 'memory.json'
        entries = {
            f'e{index:03d}': {'text': f'条目 {index}', 'track': 'work', 'kind': 'param', 'value': f'v{index}',
                              'scope': 'global', 'ttl_days': 90, 'confidence': 'explicit',
                              'enabled': True, 'pinned': False,
                              'created_at': f'2026-11-{index % 28 + 1:02d}T00:00:00'}
            for index in range(ability_packs.MEMORY_LIMIT)
        }
        entries['pinned'] = {'text': '固定这条', 'pinned': True, 'created_at': '2000-01-01T00:00:00'}
        main.atomic_write_json(path, entries, ensure_ascii=False)
        with ability_packs.edit_persona_facts(path) as stored:
            self.assertTrue(ability_packs.evict_memory_entries(stored))
            self.assertEqual(len(stored), ability_packs.MEMORY_LIMIT)
            self.assertIn('pinned', stored)

    async def test_role_memory_search_tracks_chinese_and_removes_deleted_facts(self):
        import httpx
        from fastapi import FastAPI

        persona = {'id': 'custom:tracks'}
        path = ability_packs.memory_path(persona['id'], self.root)
        path.parent.mkdir(parents=True)
        main.atomic_write_json(path, {'legacy': {'text': '一直喜欢皮克斯风格', 'enabled': True}})
        work = {'text': '图标默认导出尺寸八百', 'track': 'work', 'kind': 'param', 'value': '800x800',
                'scope': 'image', 'confidence': 'explicit'}
        invalid = {**work, 'text': '无效范围', 'scope': 'other'}
        secret = {**work, 'text': '疑似凭据', 'value': 'api_key=example-secret'}
        reply = {'text': json.dumps([work, invalid, secret], ensure_ascii=False)}
        records = [{'messages': [{'role': 'user', 'content': '以后图标都导出八百，token=example-secret'}]}]
        with patch('routers.canvas_tasks.canvas_llm', return_value=reply) as llm:
            result = await ability_packs.summarize_persona_memory(persona, records, account=self.root)
        self.assertEqual(result['added'], [work['text']])
        self.assertNotIn('example-secret', llm.call_args.args[0].message)
        self.assertIn(work['text'], ability_packs.recall_persona_memory(persona['id'], '导出尺寸', memory_file=path))

        app = FastAPI()
        app.include_router(ability_packs.router)
        endpoint = '/api/packs/personas/custom:tracks/memory'
        with (patch.object(ability_packs, 'read_persona', return_value=persona),
              patch.object(ability_packs, 'memory_path', return_value=path)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                response = await client.get(endpoint + '/search', params={'q': '皮克斯', 'track': 'profile'})
                self.assertEqual([item['id'] for item in response.json()['items']], ['legacy'])
                response = await client.get(endpoint + '/search', params={'q': '800', 'track': 'work'})
                item, = response.json()['items']
                self.assertEqual(item['ttl_days'], 90)
                self.assertEqual(item['value'], '800x800')
                self.assertEqual((await client.delete(endpoint + '/' + item['id'])).status_code, 200)
                self.assertEqual((await client.get(endpoint + '/search', params={'q': '800'})).json(), {'items': []})

    def test_work_memory_expiry_filters_injection_but_explains_search_result(self):
        from core.persona_memory_index import search_memory

        path = self.root / 'memory.json'
        old = {'text': '默认照片四比三', 'track': 'work', 'kind': 'param', 'value': '4:3', 'scope': 'image',
               'confidence': 'explicit', 'ttl_days': 30, 'enabled': True, 'pinned': False,
               'created_at': '2020-01-01T00:00:00', 'source': 'role'}
        ban = {**old, 'text': '禁止使用私密素材', 'kind': 'ban', 'value': '私密素材', 'ttl_days': None}
        entries = {'old': old, 'ban': ban}
        main.atomic_write_json(path, entries, ensure_ascii=False)
        hit, expired = search_memory(path, entries, '四比三')
        self.assertEqual(hit['id'], 'ban')
        self.assertTrue(expired['expired'])
        self.assertIn(ban['text'], ability_packs.recall_persona_memory('fixture', '四比三', memory_file=path))
        self.assertIn('【固定记忆】', ability_packs.recall_persona_memory('fixture', '四比三', memory_file=path))

    def test_management_filters_include_disabled_without_touching_agent_index(self):
        from core.persona_memory_index import search_memory

        path = self.root / 'memory.json'
        work = {'text': '默认图片四比三', 'track': 'work', 'kind': 'param', 'value': '4:3', 'scope': 'image',
                'confidence': 'explicit', 'enabled': False, 'created_at': '2026-01-01', 'source': 'role'}
        entries = {'work': work, 'pin': {'text': '固定角色简介', 'track': 'profile', 'pinned': True}}
        result, = search_memory(path, entries, '', scope='image', track='work', manage=True)
        self.assertEqual(result['id'], 'work')
        self.assertFalse(result['enabled'])
        self.assertEqual(result['source'], 'role')
        self.assertEqual(search_memory(path, entries, '没有匹配', manage=True), [])
        self.assertFalse((path.parent / 'memory' / 'facts.db').exists())
        result, = search_memory(path, entries, '四比三', scope='image', track='work')
        self.assertEqual(result['id'], 'pin')

    async def test_auto_summary_respects_flag_and_daily_interval(self):
        # accounts/ 只作为「会话来源」遍历；记忆统一落在 ability-library/
        account = self.root / "accounts" / "owner"
        account.mkdir(parents=True, exist_ok=True)
        library_root = self.root / "ability-library"
        conversations = self.root / "conversations"
        people = [{"id": "custom:auto", "memory_auto": True}, {"id": "custom:off", "memory_auto": False}]
        reply = {"text": json.dumps([{"text": "用户要先看结论"}], ensure_ascii=False)}
        with (patch.object(main, "CONVERSATION_DIR", str(conversations)),
              patch.object(ability_packs, "personas", return_value=people),
              patch("routers.canvas_tasks.canvas_llm", return_value=reply) as model):
            record = main.new_conversation("owner", "自动记")
            record["persona_id"] = "custom:auto"
            record["messages"] = [
                {"role": "user", "content": "以后先给结论"},
                {"role": "assistant", "content": "好"},
            ]
            main.save_conversation("owner", record)
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=1e9), 1)
            model.assert_awaited_once()
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=1e9 + 60), 0)
            model.assert_awaited_once()
        entries = ability_packs.read_persona_facts(ability_packs.memory_path("custom:auto", library_root))
        self.assertEqual([item["text"] for item in entries.values()], ["用户要先看结论"])
        self.assertEqual(ability_packs.read_persona_facts(ability_packs.memory_path("custom:off", library_root)), {})

    async def test_auto_summary_checks_logical_day_exact_material_and_retries_bad_json(self):
        (self.root / 'accounts' / 'owner').mkdir(parents=True)
        library = self.root / 'ability-library'
        state_path = library / 'auto-memory.json'
        role = {'id': 'custom:compile'}
        memory_path = ability_packs.memory_path(role['id'], library)
        record = {'id': 'chat', 'messages': [{'role': 'user', 'content': '保存原稿'}]}
        before = datetime(2026, 12, 2, 3, 55).timestamp()
        after = datetime(2026, 12, 2, 4, 5).timestamp()
        with (patch.object(ability_packs, 'personas', return_value=[role]),
              patch.object(main, 'list_conversations', return_value=[record]),
              patch.object(main, 'load_conversation', return_value=record),
              patch('routers.canvas_tasks.canvas_llm', side_effect=[
                  {'text': '[{"text": "保存旧原稿"}]'},
                  {'text': '[malformed]'},
                  {'text': '[{"text": "可能的半成品"}, {"missing": true}]'},
                  {'text': '[]'},
              ]) as model):
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=before), 1)
            old_state = state_path.read_bytes()
            old_memory = facts_path(memory_path).read_bytes()
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=after), 0)
            model.assert_awaited_once()
            record['messages'][0]['content'] = '采用新原稿'
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=after), 0)
            self.assertEqual(state_path.read_bytes(), old_state)
            self.assertEqual(facts_path(memory_path).read_bytes(), old_memory)
            self.assertEqual(model.await_count, 3)
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=after + 1800), 1)
            self.assertEqual(model.await_count, 4)
        state = json.loads(state_path.read_text(encoding='utf-8'))[role['id']]
        self.assertEqual(state['day'], '2026-12-02')
        self.assertEqual(len(state['fingerprints']), 2)
        self.assertNotIn('原稿', state_path.read_text(encoding='utf-8'))

    async def test_legacy_archive_receipt_retries_invalid_summary_up_to_three_attempts(self):
        library = self.root / 'ability-library'
        persona = {'id': 'custom:legacy-archive'}
        conversation = {
            'id': 'legacy-chat', 'persona_id': persona['id'], 'archived_at': 100,
            'messages': [{'role': 'user', 'content': '保存归档原稿'}],
        }
        receipt = ability_packs._archive_summary_receipt(library, 'owner', conversation['id'])
        original_receipt = {'owner': 'owner', 'id': conversation['id'], 'persona_id': persona['id']}
        main.atomic_write_json(receipt, original_receipt)
        summary_path = ability_packs._archive_session_summary_path(library, persona['id'], receipt)
        invalid = {'text': '### 事情经过\n- 顺序颠倒\n### 重要事实\n- 无'}
        valid = {'text': '### 重要事实\n- 无\n### 事情经过\n- 原稿已更改'}
        with (patch.object(main, 'load_conversation', return_value=conversation),
              patch.object(ability_packs, 'resolve_persona', return_value=persona),
              patch('routers.canvas_tasks.canvas_llm', side_effect=[
                  invalid, invalid, {'text': '[{"text":"已有的归档事实"}]'},
                  invalid, invalid, invalid, invalid, valid, {'text': '[]'},
              ]) as model):
            for attempt in range(1, 4):
                await ability_packs.retry_archived_role_summaries(self.root)
                state = ability_packs.read_memories(summary_path)
                self.assertEqual(state['attempts'], attempt)
                self.assertNotIn('summary', state)
                self.assertEqual(receipt.exists(), attempt < 3)
                self.assertTrue(ability_packs.read_persona_facts(ability_packs.memory_path(persona['id'], library)))
            main.atomic_write_json(receipt, original_receipt)
            await ability_packs.retry_archived_role_summaries(self.root)
            self.assertFalse(receipt.exists())
            self.assertEqual(model.await_count, 7)
            conversation['messages'][0]['content'] = '归档原稿已经更改'
            main.atomic_write_json(receipt, original_receipt)
            await ability_packs.retry_archived_role_summaries(self.root)
            self.assertFalse(receipt.exists())
            self.assertEqual(ability_packs.read_memories(summary_path)['summary'], valid['text'])
            self.assertEqual(model.await_count, 9)

    async def test_daily_distillation_preserves_archive_and_retries_invalid_reply(self):
        from core.persona_memory_timeline import refresh_timeline

        library = self.root / 'ability-library'
        role = {'id': 'custom:distill'}
        path = ability_packs.memory_path(role['id'], library)
        entries = [{'text': '昨天批准了底图', 'enabled': True, 'source': 'role', 'created_at': '2026-12-01T22:00:00'},
                   {'text': '今天等待复核', 'enabled': True, 'source': 'role', 'created_at': '2026-12-02T09:00:00'}]
        main.atomic_write_json(path, {str(i): item for i, item in enumerate(entries)})
        now = datetime(2026, 12, 2, 10)
        refresh_timeline(path, entries, now=datetime(2026, 12, 1, 23))
        refresh_timeline(path, entries, now=now)
        archive = path.parent / 'memory' / 'daily' / '2026-12-01.md'
        output = path.parent / 'memory' / 'daily-distilled' / archive.name
        with (patch.object(ability_packs, 'personas', return_value=[role]),
              patch('routers.canvas_tasks.canvas_llm', side_effect=[{'text': ''}, {'text': '底图已经批准。'}]) as model):
            self.assertEqual(await ability_packs.distill_yesterday_role_memory(self.root, now=now), 0)
            self.assertFalse(output.exists())
            self.assertEqual(await ability_packs.distill_yesterday_role_memory(self.root, now=now), 1)
            self.assertEqual(model.await_args.args[0].message, '昨天批准了底图')
            self.assertEqual(output.read_text(encoding='utf-8'), '底图已经批准。')
            output.write_text('人工修订后的日记', encoding='utf-8')
            self.assertEqual(await ability_packs.distill_yesterday_role_memory(self.root, now=now), 0)
            self.assertEqual(model.await_count, 2)
        self.assertEqual(archive.read_text(encoding='utf-8'), '昨天批准了底图')
        self.assertEqual(output.read_text(encoding='utf-8'), '人工修订后的日记')

    async def test_longterm_distillation_folds_only_rolled_daily_material(self):
        from core.persona_memory_timeline import refresh_timeline, save_daily_distillation, pending_daily_distillation

        library = self.root / 'ability-library'
        role = {'id': 'custom:longterm'}
        path = ability_packs.memory_path(role['id'], library)
        entries = [{'text': '一直使用分层底稿', 'enabled': True, 'source': 'role', 'created_at': '2026-12-01T22:00:00'},
                   {'text': '后续测试材质', 'enabled': True, 'source': 'role', 'created_at': '2026-12-02T09:00:00'}]
        main.atomic_write_json(path, {str(i): item for i, item in enumerate(entries)})
        refresh_timeline(path, entries, now=datetime(2026, 12, 1, 23))
        second = datetime(2026, 12, 2, 10)
        refresh_timeline(path, entries, now=second)
        key, _, _ = pending_daily_distillation(path, now=second)
        self.assertTrue(save_daily_distillation(path, key, '分层稿为长期偏好', now=second))
        refresh_timeline(path, entries, now=datetime(2026, 12, 3, 10))
        day_six = datetime(2026, 12, 7, 10)
        day_seven = datetime(2026, 12, 8, 10)
        day_eight = datetime(2026, 12, 9, 10)
        views = path.parent / 'memory'
        first = views / 'longterm-distilled' / '2026-12-01.md'
        next_output = views / 'longterm-distilled' / '2026-12-02.md'
        replies = [{'text': ''}, {'text': '记住分层底稿。'}, {'text': '记住分层底稿并复核材质。'}]
        with (patch.object(ability_packs, 'personas', return_value=[role]),
              patch('routers.canvas_tasks.canvas_llm', side_effect=replies) as model):
            refresh_timeline(path, entries, now=day_six)
            self.assertEqual(await ability_packs.distill_longterm_role_memory(self.root, now=day_six), 0)
            model.assert_not_awaited()
            refresh_timeline(path, entries, now=day_seven)
            self.assertIn('一直使用分层底稿', (views / 'longterm.md').read_text(encoding='utf-8'))
            self.assertEqual(await ability_packs.distill_longterm_role_memory(self.root, now=day_seven), 0)
            self.assertFalse(first.exists())
            self.assertEqual(await ability_packs.distill_longterm_role_memory(self.root, now=day_seven), 1)
            self.assertEqual(model.await_args.args[0].message, '2026-12-01 · 分层稿为长期偏好')
            self.assertEqual(await ability_packs.distill_longterm_role_memory(self.root, now=day_seven), 0)
            self.assertEqual(model.await_count, 2)
            refresh_timeline(path, entries, now=day_eight)
            self.assertEqual(await ability_packs.distill_longterm_role_memory(self.root, now=day_eight), 1)
            self.assertIn('已有长期摘要：\n记住分层底稿。', model.await_args.args[0].message)
            self.assertIn('2026-12-02 · 后续测试材质', model.await_args.args[0].message)
            assembled = ability_packs.assemble_persona_memory(path, '', now=day_eight)
            self.assertIn('长期摘要 · 记住分层底稿并复核材质。', assembled['text'])
            self.assertEqual(assembled['sections']['timeline']['included_ids'], ['1', '0'])
            self.assertNotIn('记住分层底稿并复核材质',
                             ability_packs.assemble_persona_memory(path, '', memory_auto=False, now=day_eight)['text'])
            next_output.write_text('人工修订长期记录', encoding='utf-8')
            self.assertEqual(await ability_packs.distill_longterm_role_memory(self.root, now=day_eight), 0)
            self.assertEqual(model.await_count, 3)
        self.assertEqual(next_output.read_text(encoding='utf-8'), '人工修订长期记录')
        self.assertEqual(first.read_text(encoding='utf-8'), '记住分层底稿。')

    async def test_distillation_recall_excludes_deleted_disabled_and_expired_sources(self):
        from core.persona_memory_timeline import pending_daily_distillation, refresh_timeline, save_daily_distillation

        path = self.root / 'memory.json'
        work = {'text': '默认采用网格层', 'enabled': True, 'source': 'role', 'created_at': '2026-12-01T22:00:00',
                'track': 'work', 'kind': 'style', 'value': '网格层', 'scope': 'image', 'ttl_days': 1,
                'confidence': 'explicit'}
        entries = {'one': work}
        main.atomic_write_json(path, entries)
        refresh_timeline(path, entries.values(), now=datetime(2026, 12, 1, 23))
        now = datetime(2026, 12, 2, 9)
        refresh_timeline(path, entries.values(), now=now)
        key, _, _ = pending_daily_distillation(path, now=now)
        self.assertTrue(save_daily_distillation(path, key, '已经确认网格。', now=now))
        self.assertIn('已经确认网格', ability_packs.assemble_persona_memory(path, '', now=now)['text'])
        for records, when in [({}, now), ({'one': {**work, 'enabled': False}}, now),
                              (entries, datetime(2026, 12, 3, 9))]:
            main.atomic_write_json(path, records)
            self.assertNotIn('已经确认网格', ability_packs.assemble_persona_memory(path, '', now=when)['text'])

    async def test_summarize_endpoint_turns_recent_chat_into_memory(self):
        from fastapi import FastAPI
        import httpx

        app = FastAPI()
        app.include_router(ability_packs.router)
        persona = {"id": "custom:http"}
        reply = {"text": json.dumps([{"text": "用户先要结论"}], ensure_ascii=False)}
        with (patch.object(main, "CONVERSATION_DIR", str(self.root / "conversations")),
              patch.object(main, "USER_DATA_DIR", str(self.root)),
              patch.object(ability_packs, "_username", return_value="owner"),
              patch.object(ability_packs, "read_persona", return_value=persona),
              patch("routers.canvas_tasks.canvas_llm", return_value=reply) as llm):
            record = main.new_conversation("owner", "试聊")
            record["persona_id"] = persona["id"]
            record["messages"] = [
                {"role": "user", "content": "以后先给结论"},
                {"role": "assistant", "content": "好"},
            ]
            main.save_conversation("owner", record)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post(
                    "/api/packs/personas/custom:http/memory/summarize",
                    json={"limit": 3, "provider": "agnet", "model": "agnes-2.5-flash"})
                self.assertEqual(response.status_code, 200, response.text)
                summarized_with = llm.await_args.args[0]
                self.assertEqual((summarized_with.provider, summarized_with.model), ("agnet", "agnes-2.5-flash"))
                data = response.json()
                self.assertEqual(data["added"], ["用户先要结论"])
                self.assertEqual([item["source"] for item in data["memories"]], ["role"])
                empty = await client.post("/api/packs/personas/custom:http/memory/summarize", json={"limit": 3})
                self.assertEqual(empty.json()["added"], [])

    def test_schedule_material_carries_task_results(self):
        library_root = self.root / "ability-library"
        folder = library_root / "schedules"
        folder.mkdir(parents=True)
        (folder / "a.json").write_text(json.dumps({
            "persona_id": "custom:job", "task": "每早看竞品",
            "history": [{"at": 1, "status": "done", "result": "竞品A降价 10%"}],
        }, ensure_ascii=False), encoding="utf-8")
        text = ability_packs.schedule_material("custom:job", library_root)
        self.assertIn("每早看竞品", text)
        self.assertIn("竞品A降价", text)
        self.assertEqual(ability_packs.schedule_material("custom:other", library_root), "")

    async def test_auto_summary_runs_by_default_and_reads_schedule_results(self):
        library_root = self.root / "ability-library"
        folder = library_root / "schedules"
        folder.mkdir(parents=True)
        (self.root / "accounts" / "owner").mkdir(parents=True, exist_ok=True)
        (folder / "a.json").write_text(json.dumps({
            "persona_id": "custom:job", "task": "每早看竞品",
            "history": [{"at": 1, "status": "done", "result": "竞品A降价 10%"}],
        }, ensure_ascii=False), encoding="utf-8")
        reply = {"text": json.dumps([{"text": "竞品A在降价"}], ensure_ascii=False)}
        with (patch.object(main, "CONVERSATION_DIR", str(self.root / "conversations")),
              patch.object(ability_packs, "personas", return_value=[{"id": "custom:job"}]),
              patch("routers.canvas_tasks.canvas_llm", return_value=reply) as model):
            self.assertEqual(await ability_packs.auto_summarize_accounts(self.root, now=1e9), 1)
            model.assert_awaited_once()
        entries = ability_packs.read_persona_facts(ability_packs.memory_path("custom:job", library_root))
        self.assertEqual([item["text"] for item in entries.values()], ["竞品A在降价"])
