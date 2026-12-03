"""动作精灵的确定性处理自检：抠像、对齐、质检、打包都不依赖 ffmpeg 和模型。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw  # noqa: E402

from core import sprite_forge as sf  # noqa: E402

BG = (18, 20, 26)


def character(width=60, height=180, bg=BG, offset=(0, 0)):
    """纯色底上的小人：头 + 身体 + 深色靴子（靴子贴近背景色，用来验「厚部件不能当背景抠掉」）。"""
    img = Image.new("RGB", (240, 320), bg)
    draw = ImageDraw.Draw(img)
    x, y = 120 + offset[0], 60 + offset[1]
    draw.ellipse((x - width // 3, y, x + width // 3, y + width // 2), fill=(232, 195, 154))
    draw.rectangle((x - width // 2, y + width // 2, x + width // 2, y + height), fill=(63, 93, 74))
    # 靴子比背景只亮一点（超出严格容差、但在宽松容差内），用来验「厚部件不跟着背景一起抠」
    draw.rectangle((x - width // 2, y + height, x - 4, y + height + 40), fill=(40, 44, 54))
    draw.rectangle((x + 4, y + height, x + width // 2, y + height + 40), fill=(40, 44, 54))
    return img


class CutoutTests(unittest.TestCase):
    def test_removes_border_background_only(self):
        cut = sf.cut_out(character(), tolerance=26)
        alpha = cut.getchannel("A")
        self.assertEqual(alpha.getpixel((2, 2)), 0, "四角背景应被抠掉")
        self.assertEqual(alpha.getpixel((120, 200)), 255, "角色身体必须保留")
        # 深色靴子与背景色只差 4~16，靠「厚部件」规则留下，不能被当成背景吃掉
        self.assertEqual(alpha.getpixel((110, 260)), 255, "靴子属于实心前景，不能抠掉")

    def test_keeps_already_transparent_input(self):
        src = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
        self.assertEqual(sf.cut_out(src).getchannel("A").getextrema(), (0, 0))


class AlignTests(unittest.TestCase):
    def test_common_scale_and_baseline(self):
        frames = [sf.cut_out(character(offset=(0, 0))), sf.cut_out(character(offset=(10, 6)))]
        aligned, metrics = sf.align_frames(frames, (256, 384))
        self.assertTrue(all(f.size == (256, 384) for f in aligned))
        for item in metrics:
            self.assertAlmostEqual(item["feet"], sf.BASELINE, places=2)
            self.assertAlmostEqual(item["center"], sf.CENTER, places=2)
        self.assertLess(abs(metrics[0]["height"] - metrics[1]["height"]), 0.02,
                        "同一套动作共用一个缩放比例，内容高度差只来自素材本身")

    def test_empty_frames_raise(self):
        with self.assertRaises(sf.SpriteForgeError):
            sf.align_frames([Image.new("RGBA", (256, 384), (0, 0, 0, 0))], (256, 384))


class QualityTests(unittest.TestCase):
    def test_pass_and_fail(self):
        ok = [{"feet": 0.92, "center": 0.5, "height": 0.88, "empty": False} for _ in range(4)]
        self.assertTrue(sf.qa_report(ok)["pass"])

        drift = [dict(ok[0]), dict(ok[1], feet=0.99)]
        report = sf.qa_report(drift)
        self.assertFalse(report["pass"])
        self.assertTrue(any("脚底漂移" in issue for issue in report["issues"]))

    def test_empty_frames_reported(self):
        report = sf.qa_report([{"feet": 0.0, "center": 0.0, "height": 0.0, "empty": True}])
        self.assertFalse(report["pass"])
        self.assertEqual(report["empty_frames"], 1)


class PackTests(unittest.TestCase):
    def setUp(self):
        frames = [sf.cut_out(character(offset=(i * 3, 0))) for i in range(5)]
        self.frames, _ = sf.align_frames(frames, (256, 384))
        self.atlas, self.placements = sf.build_atlas(self.frames, (256, 384), columns=3)

    def test_atlas_grid(self):
        self.assertEqual(self.atlas.size, (256 * 3, 384 * 2))
        self.assertEqual(self.placements[3], {"x": 0, "y": 384, "w": 256, "h": 384})
        self.assertEqual(self.atlas.getpixel((2, 2))[3], 0, "图集空白处必须透明")

    def test_animation_json(self):
        data = sf.build_animation_json("atlas.png", (256, 384), self.placements,
                                      [{"name": "walk", "fps": 12, "loop": True, "slots": list(range(5))}],
                                      columns=3)
        self.assertEqual(data["meta"]["image"], "atlas.png")
        self.assertEqual(data["meta"]["size"], {"w": 768, "h": 768})
        self.assertEqual(len(data["frames"]), 5)
        self.assertEqual(data["frames"]["walk_0"]["duration"], 83)
        self.assertEqual(data["animations"]["walk"]["frames"][-1], "walk_4")
        self.assertTrue(data["animations"]["walk"]["loop"])

    def test_godot_tres(self):
        text = sf.build_godot_tres("atlas.png", (256, 384), self.placements,
                                   [{"name": "walk", "fps": 12, "loop": True, "slots": [0, 1]}], columns=3)
        self.assertIn('type="SpriteFrames"', text)
        self.assertIn('path="res://atlas.png"', text)
        self.assertIn('region = Rect2(0, 384, 256, 384)', text)
        self.assertIn('"name": &"walk"', text)
        self.assertIn('"speed": 12.0', text)

    def test_gif_is_transparent(self):
        moving = []
        for i in range(5):
            frame = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            frame.paste(Image.new("RGBA", (10, 10), (200, 30, 30, 255)), (i * 8, 10))
            moving.append(frame)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "preview.gif")
            sf.save_gif(moving, path, 12)
            with Image.open(path) as gif:
                self.assertEqual(getattr(gif, "n_frames", 1), 5)
                first = gif.convert("RGBA")
                self.assertEqual(first.getpixel((60, 60))[3], 0)


class HelperTests(unittest.TestCase):
    def test_drop_tail_duplicate(self):
        frames = [sf.cut_out(character()), sf.cut_out(character(offset=(6, 0))), sf.cut_out(character())]
        kept, dropped = sf.drop_tail_duplicate(frames)
        self.assertTrue(dropped)
        self.assertEqual(len(kept), 2)

    def test_spec_validation(self):
        self.assertEqual(sf.normalize_spec(256, 384, 8, 12)["canvas"], (256, 384))
        for bad in ((100, 100, 8, 12), (256, 384, 2, 12), (256, 384, 8, 40)):
            with self.assertRaises(sf.SpriteForgeError):
                sf.normalize_spec(*bad)

    def test_slug(self):
        self.assertEqual(sf.slug("walk"), "walk")
        self.assertEqual(sf.slug("攻击"), "action")
        self.assertEqual(sf.slug("Run_02"), "run_02")

    def test_clean_alpha_fills_small_hole_and_drops_speck(self):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (160, 160), (200, 200, 200, 255))
        ImageDraw.Draw(img).ellipse((30, 30, 130, 130), fill=(240, 240, 240, 255))
        mask = Image.new("L", img.size, 0)
        draw = ImageDraw.Draw(mask)
        draw.ellipse((30, 30, 130, 130), fill=255)
        draw.ellipse((77, 77, 81, 81), fill=0)   # 内部小洞，应被补上
        draw.rectangle((5, 5, 7, 7), fill=255)   # 外部碎点，应被丢掉

        cleaned = sf.clean_alpha(img, mask)
        alpha = np.asarray(cleaned.split()[3])
        self.assertGreater(alpha[78, 78], 127)
        self.assertEqual(int(alpha[6, 6]), 0)
        self.assertGreater(alpha[80, 40], 127)

    def test_clean_corner_removes_watermark(self):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (200, 200), (201, 200, 203, 255))
        ImageDraw.Draw(img).rectangle((170, 180, 198, 198), fill=(250, 250, 250, 255))
        cleaned = sf.clean_corner(img)
        self.assertEqual(cleaned.convert("RGB").getpixel((185, 190)), (201, 200, 203))

    def test_cut_out_keeps_soft_edge_color(self):
        from PIL import Image, ImageDraw

        img = Image.new("RGBA", (120, 120), (201, 200, 203, 255))
        ImageDraw.Draw(img).ellipse((20, 20, 100, 100), fill=(246, 246, 248, 255))
        out = sf.cut_out(img, tolerance=8)
        alpha = np.asarray(out.split()[3])
        self.assertGreater(alpha[60, 60], 200)
        self.assertEqual(int(alpha[2, 2]), 0)

    def test_view_catalog_and_prompt(self):
        ids = [v["id"] for v in sf.view_catalog()]
        self.assertEqual(ids, ["front", "side", "back"])
        front = sf.action_prompt("idle", "", "front")
        side = sf.action_prompt("idle", "", "side")
        self.assertIn("正对镜头", front)
        self.assertIn("侧面", side)
        self.assertIn("全程不转身", side)
        self.assertNotEqual(front, side)

    def test_unknown_view_rejected(self):
        with self.assertRaises(sf.SpriteForgeError):
            sf.view_info("quarter")
        with self.assertRaises(sf.SpriteForgeError):
            sf.action_prompt("idle", "", "quarter")

    def test_atlas_grouped_starts_each_action_on_new_row(self):
        canvas = (64, 96)
        group_a = [sf.place_on_canvas(sf.cut_out(character()), canvas) for _ in range(3)]
        group_b = [sf.place_on_canvas(sf.cut_out(character(offset=(2, 0))), canvas) for _ in range(3)]
        atlas, placements, rows = sf.build_atlas_grouped([group_a, group_b], canvas, columns=8)
        self.assertEqual(rows, 2)
        self.assertEqual(atlas.size, (64 * 3, 96 * 2))  # columns 收窄到单组最长帧数
        self.assertEqual([p["y"] for p in placements[:3]], [0, 0, 0])
        self.assertEqual([p["y"] for p in placements[3:]], [96, 96, 96])
        # 空位留在组末，下一组不会被塞进上一组的空格
        self.assertEqual(placements[3]["x"], 0)


class TurntableTests(unittest.TestCase):
    """转圈截帧：剪影比较、0 度定位、等角度切片。全部用合成剪影，不依赖视频。"""

    @staticmethod
    def pose(deg: int, size=(96, 144)):
        import math

        img = Image.new("RGBA", size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        rad = math.radians(deg)
        # 正面/背面最宽、正侧最窄，这是判断「转到多少度」的主要信号
        width = 0.42 + 0.58 * abs(math.cos(rad))
        half = max(3, int(size[0] * 0.3 * width))
        cx = size[0] // 2
        draw.rectangle((cx - half, 26, cx + half, size[1] - 16), fill=(255, 255, 255, 255))
        draw.ellipse((cx - int(half * 0.62), 6, cx + int(half * 0.62), 42), fill=(255, 255, 255, 255))
        nose = math.cos(rad)
        if abs(nose) > 0.2:  # 鼻子让「左前/右前」「左侧/右侧」可分
            nx = cx + int(nose * half * 0.7)
            draw.ellipse((nx - 4, 22, nx + 4, 32), fill=(255, 255, 255, 255))
        return img

    def test_catalog_and_prompt(self):
        items = sf.direction_catalog()
        self.assertEqual(len(items), 8)
        self.assertEqual(items[0]["id"], "front")
        self.assertEqual(items[2]["id"], "right")
        self.assertEqual([i["deg"] for i in items], [0, 45, 90, 135, 180, 225, 270, 315])
        prompt = sf.turn_prompt()
        self.assertIn("360", prompt)
        self.assertIn("原地", prompt)
        self.assertIn("风格：厚涂", sf.turn_prompt("厚涂"))

    def test_cut_is_evenly_spaced_and_wraps(self):
        frames = [self.pose(k * 45) for k in range(8)]
        cuts, indices = sf.cut_directions(frames, start=6, direction=1, count=8)
        self.assertEqual(len(cuts), 8)
        self.assertEqual(indices[0], 6)
        # start 落在末尾时按取模回绕，不能越界
        self.assertTrue(all(0 <= i < 8 for i in indices))
        self.assertEqual(indices[1], 7)
        self.assertEqual(indices[2], 0)   # 6 + 2 → 回绕到 0
        self.assertEqual(indices[-1], 5)

    def test_reverse_direction_goes_backwards(self):
        frames = [self.pose(k * 45) for k in range(8)]
        _, indices = sf.cut_directions(frames, start=2, direction=-1, count=8)
        self.assertEqual(indices[1], 1)
        self.assertEqual(indices[2], 0)
        self.assertEqual(indices[3], 7)

    def test_match_front_uses_reference(self):
        frames = [self.pose(k * 360 // 16) for k in range(16)]
        index, gap = sf.match_front(frames, ref=frames[0])
        self.assertEqual(index, 0)
        self.assertLess(gap, 0.01)
        side_index, _ = sf.match_front(frames, ref=frames[4])   # 90°
        self.assertEqual(side_index, 4)
        # 没有参考图就按约定用起始帧
        self.assertEqual(sf.match_front(frames)[0], 0)

    def test_turn_profile_rejects_a_static_clip(self):
        rotating = [self.pose(k * 360 // 16) for k in range(16)]
        self.assertTrue(sf.turn_profile(rotating, 0)["turned"])
        static = [self.pose(0) for _ in range(16)]
        info = sf.turn_profile(static, 0)
        self.assertFalse(info["turned"])
        self.assertLess(info["peak"], 0.02)


if __name__ == "__main__":
    unittest.main()
