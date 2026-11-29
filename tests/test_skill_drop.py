import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from core import skill_drop


def _skill_md(name='dropped-skill', body='# 规则\n\n先做什么'):
    return f'---\nname: {name}\ndescription: "测试技能"\nmode: auto\n---\n\n{body}\n'.encode('utf-8')


def _zip_bytes(entries):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as bundle:
        for path, blob in entries:
            bundle.writestr(path, blob)
    return buffer.getvalue()


class SkillDropTests(unittest.TestCase):
    def test_folder_with_skill_at_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            name = skill_drop.install(root, [('SKILL.md', _skill_md()), ('references/a.md', '# 参考'.encode('utf-8'))])
            self.assertEqual(name, 'dropped-skill')
            self.assertTrue((root / name / 'SKILL.md').is_file())
            self.assertTrue((root / name / 'references' / 'a.md').is_file())

    def test_folder_with_extra_top_directory(self):
        """压缩包里多包一层目录时也要能装。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            name = skill_drop.install(root, [('my-skill/SKILL.md', _skill_md('nested-skill'))])
            self.assertEqual(name, 'nested-skill')
            self.assertTrue((root / 'nested-skill' / 'SKILL.md').is_file())

    def test_zip_is_unpacked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            payload = _zip_bytes([('SKILL.md', _skill_md('zipped'))])
            name = skill_drop.install(root, [('bundle.zip', payload)])
            self.assertEqual(name, 'zipped')
            self.assertTrue((root / 'zipped' / 'SKILL.md').is_file())

    def test_zip_detected_by_magic_bytes(self):
        """扩展名不可信，内容是 zip 就按 zip 解。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            payload = _zip_bytes([('SKILL.md', _skill_md('magic'))])
            name = skill_drop.install(root, [('bundle', payload)])
            self.assertEqual(name, 'magic')

    def test_name_falls_back_to_folder_name(self):
        """SKILL.md 没写 name 时用来源文件夹名。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            name = skill_drop.install(root, [('SKILL.md', '# 无前言\n\n正文'.encode('utf-8'))], fallback='My Folder')
            self.assertEqual(name, 'my-folder')

    def test_name_prefers_frontmatter_over_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            name = skill_drop.install(root, [('SKILL.md', _skill_md('real-name'))], fallback='other')
            self.assertEqual(name, 'real-name')

    def test_missing_skill_md_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            with self.assertRaises(ValueError):
                skill_drop.install(root, [('readme.md', '# 说明'.encode('utf-8'))])

    def test_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            with self.assertRaises(ValueError):
                skill_drop.install(root, [('../evil.md', b'x'), ('SKILL.md', _skill_md())])

    def test_duplicate_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            with self.assertRaises(ValueError):
                skill_drop.install(root, [('SKILL.md', _skill_md()), ('skill.md', b'x')])

    def test_existing_name_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            skill_drop.install(root, [('SKILL.md', _skill_md('same'))])
            with self.assertRaises(FileExistsError):
                skill_drop.install(root, [('SKILL.md', _skill_md('same'))])

    def test_failed_install_leaves_no_partial_folder(self):
        """校验不通过时不能留下半个技能目录。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            with self.assertRaises(ValueError):
                skill_drop.install(root, [('SKILL.md', b''), ('notes.md', b'x')])
            self.assertFalse(root.exists() and any(root.iterdir()))

    def test_ignored_noise_directories_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'skills'
            name = skill_drop.install(root, [
                ('SKILL.md', _skill_md('clean')),
                ('__MACOSX/._SKILL.md', b'noise'),
                ('.git/config', b'noise'),
            ])
            self.assertEqual(name, 'clean')
            self.assertFalse((root / 'clean' / '__MACOSX').exists())
            self.assertFalse((root / 'clean' / '.git').exists())


if __name__ == '__main__':
    unittest.main()
