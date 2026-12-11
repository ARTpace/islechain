"""按模型键自动换渠道的失败跳转测试（不真发生图）。"""

import unittest
from unittest import mock

from fastapi import HTTPException

import main


def _plan(*providers):
    return [
        {"modelKey": "gpt-image-2", "providerId": pid, "upstreamModel": "gpt-image-2"}
        for pid in providers
    ]


class RouteFallbackTests(unittest.IsolatedAsyncioTestCase):
    def _payload(self, **extra):
        data = {"prompt": "一只猫", "model": "gpt-image-2", "model_key": "gpt-image-2"}
        data.update(extra)
        return main.OnlineImageRequest(**data)

    async def test_failed_channel_skips_to_next(self):
        calls = []

        async def fake_once(payload, attempt, username=None, on_progress=None, adaptive=False):
            calls.append((attempt["providerId"], adaptive))
            if attempt["providerId"] == "a":
                raise HTTPException(status_code=502, detail="渠道挂了")
            return {"images": ["x.png"], "model": attempt["upstreamModel"], "provider_id": attempt["providerId"]}

        catalog = mock.Mock()
        async def fake_plan(key):
            return catalog, _plan("a", "b")

        with mock.patch.object(main, "_build_online_image_once", fake_once), \
                mock.patch.object(main, "_image_route_plan", fake_plan):
            result = await main.build_online_image_result(self._payload())

        self.assertEqual([item[0] for item in calls], ["a", "b"])
        self.assertTrue(all(item[1] for item in calls), "自动换渠道时要走宽松参数适配")
        self.assertEqual(result["route"]["attempts"], 2)
        self.assertEqual(result["route"]["providerId"], "b")
        catalog.mark_failed.assert_called_once()
        catalog.mark_ok.assert_called_once()

    async def test_user_side_param_error_is_not_retried(self):
        calls = []

        async def fake_once(payload, attempt, username=None, on_progress=None, adaptive=False):
            calls.append(attempt["providerId"])
            raise HTTPException(status_code=400, detail="该模型不支持参考图")

        async def fake_plan(key):
            return mock.Mock(), _plan("a", "b")

        with mock.patch.object(main, "_build_online_image_once", fake_once), \
                mock.patch.object(main, "_image_route_plan", fake_plan):
            with self.assertRaises(HTTPException) as caught:
                await main.build_online_image_result(self._payload())

        self.assertEqual(calls, ["a"])
        self.assertEqual(caught.exception.status_code, 400)

    async def test_all_channels_failed_reports_count(self):
        async def fake_once(payload, attempt, username=None, on_progress=None, adaptive=False):
            raise HTTPException(status_code=502, detail="上游 502")

        async def fake_plan(key):
            return mock.Mock(), _plan("a", "b")

        with mock.patch.object(main, "_build_online_image_once", fake_once), \
                mock.patch.object(main, "_image_route_plan", fake_plan):
            with self.assertRaises(HTTPException) as caught:
                await main.build_online_image_result(self._payload())

        self.assertIn("2 条渠道", str(caught.exception.detail))

    async def test_without_model_key_keeps_direct_provider(self):
        calls = []

        async def fake_once(payload, attempt, username=None, on_progress=None, adaptive=False):
            calls.append((attempt["providerId"], attempt["upstreamModel"], adaptive))
            return {"images": ["x.png"]}

        with mock.patch.object(main, "_build_online_image_once", fake_once):
            result = await main.build_online_image_result(
                main.OnlineImageRequest(prompt="猫", model="m1", provider_id="webapi")
            )

        self.assertEqual(calls, [("webapi", "m1", False)])
        self.assertNotIn("route", result)

    async def test_model_key_overrides_stale_provider_id(self):
        calls = []

        async def fake_once(payload, attempt, username=None, on_progress=None, adaptive=False):
            calls.append(attempt["providerId"])
            return {"images": ["x.png"]}

        async def fake_plan(key):
            return mock.Mock(), _plan("b")

        with mock.patch.object(main, "_build_online_image_once", fake_once), \
                mock.patch.object(main, "_image_route_plan", fake_plan):
            await main.build_online_image_result(
                main.OnlineImageRequest(prompt="猫", model="m1", provider_id="webapi", model_key="gpt-image-2")
            )

        self.assertEqual(calls, ["b"], "选了模型就不该被旧的 provider_id 钉死在一条渠道上")

    async def test_unknown_model_key_falls_back_to_payload(self):
        async def fake_plan(key):
            return mock.Mock(), []

        calls = []

        async def fake_once(payload, attempt, username=None, on_progress=None, adaptive=False):
            calls.append((attempt["providerId"], attempt["upstreamModel"]))
            return {"images": ["x.png"]}

        with mock.patch.object(main, "_image_route_plan", fake_plan), \
                mock.patch.object(main, "_build_online_image_once", fake_once):
            await main.build_online_image_result(
                main.OnlineImageRequest(prompt="猫", model="m1", provider_id="webapi", model_key="没有这个模型")
            )

        self.assertEqual(calls, [("webapi", "m1")])


if __name__ == "__main__":
    unittest.main()
