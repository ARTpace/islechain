import json
import tempfile
import unittest
from pathlib import Path

from core.persona_card_png import blank_png, embed, extract
from core.persona_growth import apply_proposal, compare_eval, feedback, load_growth, recall_incident, rollback_skill
from core.persona_party import StepGuard, allow_reassign, checklist_conflict, should_skip, skill_owner, suggest_party
from core.persona_runtime import (
    build_context, collect_remote_package, completion_ready, parse_frontmatter, search_skills,
    search_tools, skill_meta, strip_handoff, suggest_skills, write_package,
)


def _skill(root, name, text):
    folder = Path(root) / name
    folder.mkdir(parents=True)
    (folder / 'SKILL.md').write_text(text, encoding='utf-8')
    return skill_meta(folder / 'SKILL.md')


class RuntimeTests(unittest.TestCase):
    def test_old_skill_and_pin_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            pin = _skill(tmp, 'optimizer', '---\nname: optimizer\ndescription: "减面"\nmode: pin\naffinity: 建模\nrequires_packs: [blender]\ndone:\n  - 面数达标\ntool_order:\n  - measure_tris\ncut_mark: "## 标杆脚本"\n---\n\n先测量\n## 标杆脚本\nprint(1)\n')
            auto = _skill(tmp, 'audit', '---\ndescription: "看面数"\nmode: auto\n---\n\n只读检查\n')
            other = _skill(tmp, 'photo', '---\ndescription: "出图"\n---\n\n不要出现\n')
            self.assertNotIn('标杆脚本', pin['body'])
            catalog = {item['name']: item for item in (pin, auto, other)}
            persona = {'prompt': '判断', 'skill_bindings': [
                {'skill': 'optimizer', 'mode': 'pin'},
                {'skill': 'audit', 'mode': 'auto'},
            ], 'server_ids': ['local'], 'keywords_legacy': True}
            built = build_context(persona, catalog, task='减面')
            text = '\n'.join(built['sections'])
            self.assertIn('先测量', text)
            self.assertIn('audit：看面数', text)
            self.assertNotIn('不要出现', text)
            self.assertNotIn('只读检查', text)
            self.assertEqual(built['scope'], ['blender', 'local'])
            tools = search_tools([
                {'name': 'exec', 'description': '运行', 'server': 'blender'},
                {'name': 'secret', 'description': '运行', 'server': 'other'},
            ], '运行', built['scope'])
            self.assertEqual([item['name'] for item in tools], ['exec'])
            self.assertFalse(completion_ready(pin, [], {'面数达标': True}))
            self.assertTrue(completion_ready(pin, ['measure_tris'], {'面数达标': True}))
            found = search_skills(catalog, '帮我给模型减面')
            self.assertEqual(found[0]['name'], 'optimizer')
            self.assertNotIn('body', found[0])

    def test_legacy_keyword_still_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            skill = _skill(tmp, 'notes', '没有前言的正文')
            meta, body = parse_frontmatter('没有前言的正文')
            self.assertEqual(meta, {})
            self.assertIn('没有前言', body)
            built = build_context({'skill_bindings': [{'skill': 'notes', 'keywords': ['减面']}]}, {skill['name']: skill}, task='请减面')
            self.assertIn('没有前言的正文', '\n'.join(built['sections']))
            quiet = build_context({'skill_bindings': [{'skill': 'notes', 'keywords': ['减面']}]}, {skill['name']: skill}, task='出图')
            self.assertEqual(quiet['sections'], [])

    def test_suggest_keeps_remote_uninstalled(self):
        with tempfile.TemporaryDirectory() as tmp:
            local = _skill(tmp, 'optimizer', '---\ndescription: "减面"\naffinity: 建模\nrequires_packs: [blender]\n---\n\n减面\n')
            draft = suggest_skills(
                {local['name']: local}, '减面并看材质', '建模', ['blender'],
                remote=[{'name': 'uv-check', 'source': 'acme/skills', 'installs': 3, 'id': 'acme/skills/uv-check'}],
            )
            self.assertEqual(draft['pin'][0]['skill'], 'optimizer')
            self.assertTrue(draft['remote'][0]['remote'])
            self.assertFalse((Path(tmp) / 'uv-check').exists())

    def test_remote_package_rejects_escape_and_does_not_run(self):
        with self.assertRaises(ValueError):
            collect_remote_package([('../SKILL.md', b'x')])
        with tempfile.TemporaryDirectory() as tmp:
            write_package(tmp, 'uv-check', [('SKILL.md', b'---\ndescription: "uv"\n---\n\nlook\n'), ('scripts/run.py', b'print(1)\n')])
            self.assertTrue((Path(tmp) / 'uv-check' / 'SKILL.md').is_file())
            self.assertIn('print(1)', (Path(tmp) / 'uv-check' / 'scripts' / 'run.py').read_text(encoding='utf-8'))
            with self.assertRaises(FileExistsError):
                write_package(tmp, 'uv-check', [('SKILL.md', b'---\n---\n\nagain\n')])


class GrowthTests(unittest.TestCase):
    def test_accept_archive_and_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills = root / 'skills'
            _skill(skills, 'optimizer', '---\ndescription: "减面"\n---\n\n第一步\n')
            data = feedback(root, 'custom:a', 'verify', 'optimizer', note='面数达标')
            self.assertGreaterEqual(data['xp'], 15)
            self.assertEqual(data['level'], 1)
            archive = (root / 'archive' / 'custom_a.jsonl').read_text(encoding='utf-8')
            self.assertIn('verified', archive)
            feedback(root, 'custom:a', 'correct', 'optimizer', note='先对称', signature='Error: tris')
            data = feedback(root, 'custom:a', 'correct', 'optimizer', note='先对称', signature='Error: tris')
            proposal = next(item for item in data['proposals'] if item['kind'] == 'upgrade')
            original = (skills / 'optimizer' / 'SKILL.md').read_text(encoding='utf-8')
            apply_proposal(root, 'custom:a', proposal['id'], skills, [])
            updated = (skills / 'optimizer' / 'SKILL.md').read_text(encoding='utf-8')
            self.assertIn('先对称', updated)
            version = sorted((skills / 'optimizer' / '.versions').glob('*.md'))[0].name
            rollback_skill(skills / 'optimizer', version)
            self.assertEqual((skills / 'optimizer' / 'SKILL.md').read_text(encoding='utf-8'), original)
            recalled = recall_incident(root, 'custom:a', 'Error: tris')
            self.assertTrue(recalled['untrusted'])
            self.assertIn('先对称', recalled['fix'])

    def test_fork_keeps_original_and_eval(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skills = root / 'skills'
            _skill(skills, 'optimizer', '---\ndescription: "减面"\n---\n\n原技能\n')
            data = load_growth(root, 'p')
            data['proposals'] = [{'id': 'prop_fork', 'kind': 'fork', 'skill': 'optimizer', 'title': '派生'}]
            from core.persona_growth import _save
            _save(root, 'p', data)
            apply_proposal(root, 'p', 'prop_fork', skills, [])
            self.assertIn('原技能', (skills / 'optimizer' / 'SKILL.md').read_text(encoding='utf-8'))
            self.assertIn('原技能', (skills / 'optimizer-fork' / 'SKILL.md').read_text(encoding='utf-8'))
            sample = skills / 'optimizer' / 'evals'
            sample.mkdir(parents=True)
            (sample / 'sample.json').write_text(json.dumps({'expected': {'exit_code': 0}, 'actual': {'exit_code': 1}}), encoding='utf-8')
            report = compare_eval(skills / 'optimizer')
            self.assertFalse(report['ok'])


class PartyTests(unittest.TestCase):
    def test_suggest_order_captain_and_overlap(self):
        people = [
            {'id': 'make', 'name': '制作', 'category': '建模', 'skill_bindings': [{'skill': 'hard', 'mode': 'pin'}], 'requires_packs': ['blender']},
            {'id': 'lead', 'name': '导演', 'category': '导演', 'skill_bindings': [{'skill': 'plan', 'mode': 'pin'}], 'requires_packs': []},
            {'id': 'check', 'name': '检查', 'category': '优化', 'skill_bindings': [{'skill': 'audit', 'mode': 'pin'}], 'requires_packs': ['blender']},
        ]
        draft = suggest_party(people, '导演 建模 检查', ['blender', 'missing-pack'])
        self.assertGreaterEqual(len(draft['members']), 2)
        self.assertLessEqual(len(draft['members']), 4)
        self.assertEqual(draft['captain'], 'lead')
        self.assertEqual(draft['gaps'], [{'pack': 'missing-pack'}])
        self.assertEqual(skill_owner(people, 'audit', '优化'), 'check')
        self.assertTrue(should_skip([{'skill': 'audit', 'checks': ['面数']}], 'audit', ['面数']))
        self.assertTrue(checklist_conflict(['保持面数'], ['降低面数']))
        self.assertFalse(allow_reassign('Error: tris', 'make', [{'signature': 'Error: tris', 'persona_id': 'make'}]))
        from core.persona_party import plan_steps
        plan = plan_steps([{'persona_id': 'lead'}, {'persona_id': 'make'}], '先设计，再建模')
        self.assertFalse(plan['ask'])
        self.assertEqual(plan['steps'][0]['persona_id'], 'lead')
        self.assertTrue(plan_steps([{'persona_id': 'lead'}], '做')['ask'])

    def test_unfinished_blocks_claim_and_eval_runs_script(self):
        from core.persona_runtime import block_claim, suggest_skills, unfinished
        skill = {'name': 'optimizer', 'tool_order': ['measure_tris'], 'done': ['面数达标']}
        self.assertIn('measure_tris', unfinished([skill], []))
        self.assertEqual(unfinished([{'name': 'plain'}], []), [])
        blocked = block_claim([skill], set(), '已完成')
        self.assertIn('还不能算完成', blocked)
        self.assertEqual(block_claim([skill], {'measure_tris'}, '继续'), '')
        self.assertTrue(suggest_skills({}, '做')['ask'])
        with tempfile.TemporaryDirectory() as tmp:
            skill_dir = Path(tmp) / 'optimizer'
            script = skill_dir / 'ok.py'
            script.parent.mkdir()
            script.write_text('raise SystemExit(0)\n', encoding='utf-8')
            sample = skill_dir / 'evals'
            sample.mkdir()
            (sample / 'sample.json').write_text(json.dumps({'argv': ['ok.py'], 'expected': {'exit_code': 0}}), encoding='utf-8')
            report = compare_eval(skill_dir)
            self.assertTrue(report['ok'])
            self.assertEqual(report['checks'][0]['actual'], 0)

    def test_guard_stops_on_seventh_and_repeat(self):
        guard = StepGuard()
        for index in range(6):
            self.assertEqual(guard.observe(f'tool{index}', {'n': index}, 'ok'), '')
        self.assertEqual(guard.observe('tool6', {'n': 6}, 'ok'), 'budget')
        again = StepGuard()
        again.observe('exec', {'a': 1}, 'ok')
        self.assertEqual(again.observe('exec', {'a': 1}, 'ok'), 'repeat')
        signed = StepGuard()
        signed.observe('exec', {'a': 1}, 'Error: tris')
        self.assertEqual(signed.observe('exec', {'a': 2}, 'Error: tris'), 'signature')


class CardTests(unittest.TestCase):
    def test_png_strips_secrets_and_roundtrips(self):
        png = embed(blank_png(), {'name': '导演', 'prompt': '判断', 'api_key': 'secret', 'ref': 'C:/Users/a.png'})
        data = extract(png)
        self.assertEqual(data['name'], '导演')
        self.assertNotIn('api_key', data)
        self.assertEqual(data['ref'], '')
        self.assertEqual(strip_handoff({'token': 'x', 'note': 'ok'})['note'], 'ok')


if __name__ == '__main__':
    unittest.main()
