import asyncio
import copy
import unittest
from unittest.mock import patch

import main  # noqa: F401  先加载应用，避免 routers 与 main 的循环导入
from fastapi import HTTPException
from importlib import import_module
canvas_tasks = import_module('routers.canvas_tasks')


def conversation(depth=0):
    return {
        "id": "c1", "title": "老对话", "branch_depth": depth,
        "messages": [{"id": "m%d" % i, "role": "user" if i % 2 == 0 else "assistant", "content": str(i)}
                     for i in range(6)],
    }


class BranchTests(unittest.TestCase):
    def setUp(self):
        self.source = conversation()
        self.saved = {}
        self._patches = [
            patch.object(main, "load_conversation", lambda uid, cid: copy.deepcopy(self.source)),
            patch.object(main, "save_conversation", lambda uid, conv, **kw: self.saved.update(copy.deepcopy(conv))),
            patch.object(main, "account_dirname", lambda *a, **k: "u"),
            patch.object(main, "now_ms", lambda: 123),
        ]
        for item in self._patches:
            item.start()

    def tearDown(self):
        for item in self._patches:
            item.stop()

    def fork(self, **payload):
        return asyncio.run(canvas_tasks.fork_conversation("c1", canvas_tasks.ConversationForkRequest(**payload)))

    def test_branch_at_index_keeps_prefix(self):
        result = self.fork(message_index=3)
        forked = result["conversation"]
        self.assertEqual([m["id"] for m in forked["messages"]], ["m0", "m1", "m2", "m3"])
        self.assertEqual(result["branch_at"], 3)
        self.assertEqual(forked["branch_depth"], 1)
        self.assertEqual(forked["parent_id"], "c1")
        self.assertEqual(forked["forked_from"]["message_index"], 3)
        self.assertIn("分支 1", forked["title"])
        self.assertEqual(len(self.source["messages"]), 6)

    def test_branch_by_message_id(self):
        forked = self.fork(message_id="m2")["conversation"]
        self.assertEqual(len(forked["messages"]), 3)
        self.assertEqual(forked["branch_at"], 2)

    def test_unknown_message_and_out_of_range(self):
        with self.assertRaises(HTTPException):
            self.fork(message_id="nope")
        with self.assertRaises(HTTPException):
            self.fork(message_index=99)

    def test_depth_limit(self):
        self.source = conversation(depth=canvas_tasks.MAX_BRANCH_DEPTH)
        with self.assertRaises(HTTPException) as raised:
            self.fork(message_index=1)
        self.assertEqual(raised.exception.status_code, 409)

    def test_pending_placeholder_skipped(self):
        self.source["messages"][5].update(pending_generation=True, content="")
        forked = self.fork()["conversation"]
        self.assertEqual(len(forked["messages"]), 5)


if __name__ == "__main__":
    unittest.main()
