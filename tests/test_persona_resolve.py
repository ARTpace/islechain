"""resolve_persona 的裸名字兼容。

`chat:` 源下线后，裸名字不能再默认拼成 `chat:xxx`（那条来源已不存在），
但老卡片、老的小队成员、外部 MCP 调用存的仍可能是裸名字，得按现存来源依次试。
"""
import unittest
from importlib import import_module
from unittest.mock import patch

import main  # noqa: F401  先完成装配，再取子模块本体
ability_packs = import_module('routers.ability_packs')

ROWS = [
    {'id': 'game:art-director', 'name': '游戏美术总监', 'source': 'game'},
    {'id': 'material:wood', 'name': '木头材质', 'source': 'material'},
    {'id': 'custom:abc', 'name': '画师', 'source': 'custom'},
    {'id': 'chat:preset-game01', 'name': '游戏原画', 'source': 'chat'},
]


class ResolvePersonaTests(unittest.TestCase):
    def _resolve(self, wanted):
        with patch.object(ability_packs, 'personas', lambda include_hidden=False: iter(ROWS)), \
                patch.object(ability_packs, '_persona_overrides', dict):
            return ability_packs.resolve_persona(wanted)

    def test_bare_name_hits_existing_source(self):
        self.assertEqual(self._resolve('art-director')['id'], 'game:art-director')
        self.assertEqual(self._resolve('wood')['id'], 'material:wood')

    def test_prefixed_id_is_used_as_is(self):
        self.assertEqual(self._resolve('custom:abc')['id'], 'custom:abc')

    def test_legacy_chat_prefix_still_resolves(self):
        self.assertEqual(self._resolve('preset-game01')['id'], 'chat:preset-game01')

    def test_unknown_name_is_none(self):
        self.assertIsNone(self._resolve('no-such-persona'))
        self.assertIsNone(self._resolve(''))


if __name__ == '__main__':
    unittest.main()
