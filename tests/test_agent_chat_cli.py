from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json
import unittest
from unittest.mock import MagicMock, patch

from tools import agent_chat, agent_telegram


class AgentChatCliTests(unittest.TestCase):
    def test_telegram_round_trip_preserves_session_and_update_offset(self):
        client = MagicMock()
        update = {"update_id": 42, "message": {"chat": {"id": 7, "type": "private"}, "text": "Hello"}}
        client.post.side_effect = [
            SimpleNamespace(is_success=True, json=lambda: {"ok": True, "result": [update]}),
            SimpleNamespace(is_success=True, json=lambda: {"ok": True, "result": True}),
            KeyboardInterrupt,
        ]
        event = {"type": "done", "conversation": {"id": "role-chat"}, "message": {"content": "Reply"}}
        client.stream.return_value.__enter__.return_value = SimpleNamespace(
            is_success=True, iter_lines=lambda: ["data: " + json.dumps(event)],
        )
        with TemporaryDirectory() as directory:
            state = Path(directory) / "bridge.json"
            with (patch.object(agent_telegram.httpx, "Client") as http,
                  patch("sys.argv", ["agent_telegram.py", "role", "7", "--state", str(state)]),
                  patch.dict(agent_telegram.os.environ, {"ISLECHAIN_TELEGRAM_TOKEN": "fixture", "ISLECHAIN_TOKEN": "local"})):
                http.return_value.__enter__.return_value = client
                self.assertEqual(agent_telegram.main(), 0)
                self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["conversation"], "role-chat")
        self.assertEqual(client.post.call_args_list[1].kwargs["json"], {"chat_id": 7, "text": "Reply"})
        self.assertEqual(client.post.call_args_list[2].kwargs["json"]["offset"], 43)

    def test_telegram_only_accepts_the_bound_private_chat(self):
        reply = MagicMock()
        for chat_id, kind in ((8, "private"), (7, "group"), (7, "private")):
            agent_telegram.handle_update({"message": {
                "chat": {"id": chat_id, "type": kind}, "text": " hello ",
            }}, 7, reply)
        reply.assert_called_once_with("hello")

    def test_continue_stream(self):
        response = SimpleNamespace(raise_for_status=lambda: None, iter_lines=lambda: [
            'data: {"type":"meta","conversation":{"id":"existing"}}',
            'data: {"type":"delta","delta":"reply"}',
            'data: {"type":"done"}',
        ])
        stream = MagicMock()
        stream.return_value.__enter__.return_value = response
        out, err = StringIO(), StringIO()
        with (patch.object(agent_chat.httpx, "stream", stream),
              patch.object(agent_chat.sys, "argv", ["agent_chat.py", "custom:role", "test", "--conversation", "existing"]),
              patch.dict(agent_chat.os.environ, {"ISLECHAIN_TOKEN": "fixture"}),
              redirect_stdout(out), redirect_stderr(err)):
            self.assertEqual(agent_chat.main(), 0)
        self.assertEqual(out.getvalue(), "reply\n")
        self.assertIn("existing", err.getvalue())
        self.assertEqual(stream.call_args.kwargs["json"]["conversation_id"], "existing")
        self.assertTrue(stream.call_args.args[1].endswith("/custom%3Arole/trial/stream"))
