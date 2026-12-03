import unittest

import httpx

from core.inner_voice import InnerVoiceStream, split_inner, strip_inner_tags
from core.yuan_templates import tag_for, yuan_prompt


class InnerVoiceStreamTest(unittest.TestCase):
    def test_collects_block_and_body(self):
        stream = InnerVoiceStream('mood')
        out = []
        for chunk in ['<mood>\nVibe: 有点紧\nSparks:\n  - a\n</mood>\n\n正文第一句']:
            out.extend(stream.feed(chunk))
        out.extend(stream.flush())
        inner = ''.join(text for kind, text in out if kind == 'inner')
        body = ''.join(text for kind, text in out if kind == 'content')
        self.assertIn('Vibe: 有点紧', inner)
        self.assertNotIn('<mood>', inner)
        self.assertEqual(body.strip(), '正文第一句')

    def test_survives_split_tags(self):
        stream = InnerVoiceStream('reflect')
        out = []
        for chunk in ['<refl', 'ect>\nPremise:\n  - x\n</refl', 'ect>正文']:
            out.extend(stream.feed(chunk))
        out.extend(stream.flush())
        inner = ''.join(text for kind, text in out if kind == 'inner')
        body = ''.join(text for kind, text in out if kind == 'content')
        self.assertIn('Premise', inner)
        self.assertEqual(body, '正文')

    def test_plain_reply_without_block_passes_through(self):
        stream = InnerVoiceStream('mood')
        out = stream.feed('今天可以这么排：先出三版草图。')
        out.extend(stream.flush())
        self.assertEqual(''.join(text for kind, text in out if kind == 'content'), '今天可以这么排：先出三版草图。')
        self.assertFalse([kind for kind, _ in out if kind == 'inner'])

    def test_mid_text_tag_not_eaten(self):
        stream = InnerVoiceStream('mood')
        out = stream.feed('正文开头\n<mood>不该被当成独白</mood>')
        out.extend(stream.flush())
        body = ''.join(text for kind, text in out if kind == 'content')
        self.assertIn('<mood>', body)

    def test_unfinished_block_still_counts(self):
        stream = InnerVoiceStream('mood')
        out = stream.feed('<mood>\nVibe: 写到一半')
        out.extend(stream.flush())
        self.assertEqual(''.join(text for kind, text in out if kind == 'inner').strip(), 'Vibe: 写到一半')

    def test_relay_prefix_before_block_is_dropped(self):
        """WebGate 转元宝会在开头塞一个 "Expand"，别让它把独白识别带偏、也别漏给用户。"""
        stream = InnerVoiceStream('mood')
        out = []
        for chunk in ['Expand ', '<mood>', '这人一上来就打招呼</mood>', ' 来了。']:
            out.extend(stream.feed(chunk))
        out.extend(stream.flush())
        inner = ''.join(text for kind, text in out if kind == 'inner')
        body = ''.join(text for kind, text in out if kind == 'content')
        self.assertEqual(inner, '这人一上来就打招呼')
        self.assertEqual(body, ' 来了。')
        self.assertNotIn('Expand', body)

    def test_plain_english_reply_without_block_survives(self):
        stream = InnerVoiceStream('mood')
        out = stream.feed('Expand the plan into three steps.')
        out.extend(stream.flush())
        self.assertEqual(''.join(text for kind, text in out if kind == 'content'), 'Expand the plan into three steps.')

    def test_kong_has_no_tag(self):
        self.assertEqual(tag_for('kong'), '')
        self.assertTrue(all(kind == 'content' for kind, _ in InnerVoiceStream('').feed('<mood>x</mood>正文')))

    def test_split_and_strip_helpers(self):
        inner, body, tag = split_inner('<pulse>\nVibe: 嗨\n</pulse>说话', 'butter')
        self.assertEqual((inner, body, tag), ('Vibe: 嗨', '说话', 'pulse'))
        self.assertEqual(strip_inner_tags('<mood>a</mood> 正文'), '正文')


class YuanPromptTest(unittest.TestCase):
    def test_each_yuan_has_contract_with_tag(self):
        for yuan, tag in (('hanako', '<mood>'), ('butter', '<pulse>'), ('ming', '<reflect>')):
            text = yuan_prompt(yuan, agent='顾临')
            self.assertIn(tag, text)
            self.assertIn('顾临', text)

    def test_kong_is_silent(self):
        self.assertEqual(yuan_prompt('kong'), '')

    def test_contract_goes_first_and_only_on_request(self):
        from core.persona_runtime import build_context

        on = build_context({'name': '顾临', 'yuan': 'hanako'}, {}, inner_voice=True)['sections']
        off = ' '.join(build_context({'name': '顾临', 'yuan': 'hanako'}, {})['sections'])
        self.assertTrue(on[0].startswith('心里话'))
        self.assertIn('<mood>', on[0])
        self.assertNotIn('<mood>', off)  # 没有解析层的链路不能注入，否则标签会漏给用户



class ChatStreamInnerVoiceTest(unittest.IsolatedAsyncioTestCase):
    async def test_chat_route_asks_for_contract(self):
        """对话主链路必须显式要契约：默认 False，漏了这个参数心里话就整块消失。"""
        import importlib

        import main
        from fastapi import FastAPI, Response
        from routers import ability_packs

        chat_router = importlib.import_module('routers.chat')

        captured = {}

        async def fake_read_persona(name, request):
            return {'id': name, 'name': '顾临', 'yuan': 'hanako', 'prompt': '你是顾临。'}

        async def fake_stream_chat(payload, request, persona_id='', context_sections=None, **kwargs):
            captured['sections'] = context_sections or []
            return Response(content=b'ok')

        original = (ability_packs.read_persona, chat_router.stream_chat)
        ability_packs.read_persona = fake_read_persona
        chat_router.stream_chat = fake_stream_chat
        main.load_users = lambda: {'alice': {'token': 'local'}}
        self.addCleanup(lambda: (setattr(ability_packs, 'read_persona', original[0]),
                                 setattr(chat_router, 'stream_chat', original[1])))
        app = FastAPI()
        app.include_router(chat_router.router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://127.0.0.1:7000') as client:
            response = await client.post('/api/chat/stream', headers={'origin': 'http://127.0.0.1:7000',
                                                                     'authorization': 'Bearer local'},
                                         json={'message': '你好', 'persona_id': 'game:systems-designer'})
        self.assertEqual(response.status_code, 200)
        joined = '\n'.join(captured['sections'])
        self.assertIn('<mood>', joined)
        self.assertIn('心里话', joined)


if __name__ == '__main__':
    unittest.main()
