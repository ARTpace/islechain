"""生图模型目录与自动换渠道的单元测试。

覆盖：跨渠道归并、健康状态、置顶与排序、失败冷却、参数宽松适配。
"""

import json
import os
import tempfile
import unittest

from core import image_catalog
from tools.webai_gateway import adapt_generation_params


def _provider(pid, models, **extra):
    data = {
        "id": pid,
        "name": pid.upper(),
        "protocol": "webai2api",
        "image_models": models,
        "model_labels": {},
        "model_labels_auto": {},
        "has_key": True,
        "enabled": True,
    }
    data.update(extra)
    return data


class FakeCtx:
    def __init__(self, root):
        self.USER_DATA_DIR = root

    def atomic_write_json(self, path, data, **kwargs):
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)


class CatalogTests(unittest.TestCase):
    def setUp(self):
        image_catalog.reset_cooldowns()
        self.providers = [
            _provider("webapi", ["bt_gpt_image/gpt-image-2", "bt_gpt_image/gpt-image-2.5"]),
            _provider("gpt-cli", ["gpt-image-2"]),
            _provider("doubao", ["doubao/seedream-5.0-flash"]),
        ]

    def test_same_model_across_channels_is_one_entry(self):
        catalog = image_catalog.build_catalog(self.providers)
        by_id = {item["id"]: item for item in catalog}
        gpt = by_id["gpt-image-2"]
        self.assertEqual(gpt["channelCount"], 2)
        self.assertEqual({r["providerId"] for r in gpt["routes"]}, {"webapi", "gpt-cli"})
        self.assertEqual(gpt["readyCount"], 2)
        self.assertEqual(by_id["gpt-image-2.5"]["channelCount"], 1)

    def test_missing_key_marks_channel_unready(self):
        providers = self.providers + [_provider("nokey", ["gpt-image-2"], has_key=False, protocol="openai")]
        catalog = image_catalog.build_catalog(providers)
        routes = {r["providerId"]: r for r in catalog[0]["routes"]}
        self.assertFalse(routes["nokey"]["ready"])
        self.assertIn("API Key", routes["nokey"]["reason"])

    def test_cooldown_pushes_channel_back(self):
        image_catalog.mark_failed("webapi", "bt_gpt_image/gpt-image-2", seconds=120)
        plan = image_catalog.route_plan("gpt-image-2", self.providers)
        self.assertEqual(plan[0]["providerId"], "gpt-cli")
        self.assertEqual(plan[1]["providerId"], "webapi")
        image_catalog.mark_ok("gpt-cli", "gpt-image-2")
        self.assertEqual(image_catalog.route_plan("gpt-image-2", self.providers)[0]["providerId"], "gpt-cli")

    def test_plan_respects_max_attempts(self):
        providers = self.providers + [_provider(f"p{i}", ["gpt-image-2"]) for i in range(5)]
        self.assertLessEqual(len(image_catalog.route_plan("gpt-image-2", providers)), image_catalog.MAX_ATTEMPTS)

    def test_pin_wins_over_default_order(self):
        catalog = image_catalog.build_catalog(self.providers, prefs={"order": [], "pins": {"gpt-image-2": "gpt-cli"}})
        self.assertEqual(catalog[0]["preferred"]["providerId"], "gpt-cli")
        self.assertEqual(catalog[0]["id"], "gpt-image-2")

    def test_channel_order_pref_beats_provider_name(self):
        prefs = {"order": [], "pins": {}, "routes": {"gpt-image-2": ["webapi", "gpt-cli"]}}
        catalog = image_catalog.build_catalog(self.providers, prefs=prefs)
        order = [route["providerId"] for route in catalog[0]["routes"]]
        self.assertEqual(order[:2], ["webapi", "gpt-cli"])

    def test_pin_beats_channel_order(self):
        prefs = {"order": [], "pins": {"gpt-image-2": "gpt-cli"}, "routes": {"gpt-image-2": ["webapi", "gpt-cli"]}}
        catalog = image_catalog.build_catalog(self.providers, prefs=prefs)
        self.assertEqual(catalog[0]["routes"][0]["providerId"], "gpt-cli")

    def test_route_order_persists_through_prefs_file(self):
        with tempfile.TemporaryDirectory() as root:
            ctx = FakeCtx(root)
            image_catalog.save_prefs(ctx, routes={"gpt-image-2": ["webapi", "gpt-cli"]})
            self.assertEqual(image_catalog.load_prefs(ctx)["routes"]["gpt-image-2"], ["webapi", "gpt-cli"])

    def test_unknown_model_returns_empty_plan(self):
        self.assertEqual(image_catalog.route_plan("没有这个模型", self.providers), [])

    def test_prefs_roundtrip_and_tolerate_broken_file(self):
        with tempfile.TemporaryDirectory() as root:
            ctx = FakeCtx(root)
            image_catalog.save_prefs(ctx, order=["gpt-image-2"], pins={"gpt-image-2": "gpt-cli"})
            prefs = image_catalog.load_prefs(ctx)
            self.assertEqual(prefs["order"], ["gpt-image-2"])
            self.assertEqual(prefs["pins"]["gpt-image-2"], "gpt-cli")
            with open(os.path.join(root, image_catalog.PREF_FILE), "w", encoding="utf-8") as handle:
                handle.write("{坏文件")
            self.assertEqual(image_catalog.load_prefs(ctx)["order"], [])


class AdaptParamsTests(unittest.TestCase):
    schema = {
        "source": "website",
        "status": "ready",
        "params": [
            {"key": "ratio", "options": [{"value": "1:1"}, {"value": "2:3"}]},
            {"key": "count", "options": [{"value": 1}, {"value": 2}]},
        ],
    }

    def test_drops_unsupported_keys_instead_of_failing(self):
        adapted = adapt_generation_params(self.schema, {"ratio": "2:3", "size": "4K", "count": 3})
        self.assertEqual(adapted, {"ratio": "2:3"})

    def test_keeps_only_declared_values(self):
        self.assertEqual(adapt_generation_params(self.schema, {"ratio": "1:2"}), {})

    def test_unready_website_schema_still_raises(self):
        with self.assertRaises(ValueError):
            adapt_generation_params({"source": "website", "status": "unavailable"}, {"ratio": "1:1"})

    def test_by_provider_schema_picks_channel(self):
        schema = {
            "byProvider": {
                "a": {"status": "ready", "params": [{"key": "ratio", "options": ["1:1"]}]},
                "b": {"status": "ready", "params": [{"key": "ratio", "options": ["16:9"]}]},
            }
        }
        self.assertEqual(adapt_generation_params(schema, {"provider": "a", "ratio": "1:1"}), {"ratio": "1:1"})
        self.assertEqual(adapt_generation_params(schema, {"provider": "b", "ratio": "1:1"}), {})


if __name__ == "__main__":
    unittest.main()
