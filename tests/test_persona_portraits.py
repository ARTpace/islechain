import io
import json
import tempfile
import unittest
from importlib import import_module
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from PIL import Image, ImageDraw

import main

portraits = import_module("routers.ability_packs")


class PortraitTests(unittest.IsolatedAsyncioTestCase):
    async def test_defringe_preserves_white_details_and_alpha(self):
        image = Image.new("RGBA", (7, 7), (255, 255, 255, 0))
        draw = ImageDraw.Draw(image)
        draw.rectangle((1, 1, 5, 5), fill=(250, 250, 250, 100))
        draw.rectangle((2, 2, 4, 4), fill=(30, 90, 50, 255))
        draw.point((3, 3), fill="white")
        cleaned = portraits._defringe_portrait(image)
        self.assertEqual(cleaned.getchannel("A").tobytes(), image.getchannel("A").tobytes())
        self.assertEqual(cleaned.getpixel((1, 3))[:3], (30, 90, 50))
        self.assertEqual(cleaned.getpixel((3, 3)), (255, 255, 255, 255))

    async def test_history_single_retry_import_choice_and_account_isolation(self):
        app = FastAPI()
        app.include_router(portraits.router)
        persona = {"id": "one", "name": "Artist", "description": "Design characters"}
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sheet = Image.new("RGBA", (600, 400))
            colors = ["red", "blue", "green", "yellow", "cyan", "purple"]
            for index, color in enumerate(colors):
                x, y = index % 3 * 200, index // 3 * 200
                ImageDraw.Draw(sheet).ellipse((x + 45, y + 30, x + 155, y + 170), fill=color)
            sheet.save(root / "sheet.png")
            single = Image.new("RGBA", (240, 240))
            ImageDraw.Draw(single).rectangle((50, 30, 190, 210), fill="orange")
            single.save(root / "single.png")

            async def run_model(payload, username):
                self.assertEqual(payload.model, "test-image")
                self.assertEqual(username, "alice")
                return {"images": ["/output/single.png" if payload.size == "1024x1024" else "/output/sheet.png"]}

            def atomic_write(path, value, **kwargs):
                Path(path).write_text(json.dumps(value), encoding="utf-8")

            with (
                patch.object(main, "OUTPUT_DIR", str(root)),
                patch.object(main, "build_online_image_result", side_effect=run_model),
                patch.object(main, "_resolve_image_provider", return_value={"protocol": "test"}),
                patch.object(main, "atomic_write_json", side_effect=atomic_write),
                patch.object(portraits, "_library_dir", return_value=root),
                patch.object(portraits, "_username", return_value="alice") as username,
                patch.object(portraits, "read_persona", return_value=persona),
            ):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    path = "/api/packs/personas/one"
                    self.assertEqual((await client.get(path + "/portrait-history")).json()["batches"], [])
                    payload = {"provider_id": "test", "model": "test-image"}
                    response = await client.post(path + "/portrait-candidates", json=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    first = response.json()
                    self.assertEqual(len(first["candidates"]), 6)
                    response = await client.post(path + "/portrait-candidates/" + first["id"] + "/2", json=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    second = response.json()
                    self.assertNotEqual(second["candidates"][2], first["candidates"][2])
                    for index in (0, 1, 3, 4, 5):
                        self.assertEqual(second["candidates"][index], first["candidates"][index])
                    history = (await client.get(path + "/portrait-history")).json()["batches"]
                    self.assertEqual([batch["id"] for batch in history], [first["id"], second["id"]])
                    for image in first["candidates"]:
                        self.assertTrue((root / "thumbnails" / image.rsplit("/", 1)[-1]).exists())

                    # A failed retry leaves history and the selected portrait untouched.
                    with patch.object(main, "build_online_image_result", side_effect=RuntimeError("offline")):
                        with self.assertRaises(RuntimeError):
                            await client.post(path + "/portrait-candidates/" + first["id"] + "/1", json=payload)
                    self.assertEqual(len((await client.get(path + "/portrait-history")).json()["batches"]), 2)
                    self.assertEqual((await client.post(path + "/portrait-candidates/" + first["id"] + "/7", json=payload)).status_code, 404)

                    buffer = io.BytesIO()
                    single.save(buffer, format="PNG")
                    response = await client.post(path + "/portrait-import", files={"file": ("own.png", buffer.getvalue(), "image/png")})
                    self.assertEqual(response.status_code, 200, response.text)
                    imported = response.json()
                    self.assertEqual(len(imported["candidates"]), 1)
                    filename = imported["candidates"][0].rsplit("/", 1)[-1]
                    response = await client.put(path + "/portrait-choice", json={"filename": filename, "base": "stone"})
                    self.assertEqual(response.status_code, 200, response.text)
                    record = json.loads((root / "personas.json").read_text())["one"]
                    self.assertEqual(record["portrait_base"], "stone")
                    self.assertEqual(record["avatar_style"], "portrait")
                    self.assertEqual(len((await client.get(path + "/portrait-history")).json()["batches"]), 3)
                    self.assertEqual((await client.put(path + "/portrait-choice", json={"filename": filename, "base": "bad"})).status_code, 422)
                    username.return_value = "bob"
                    self.assertEqual((await client.get(path + "/portrait-history")).json()["batches"], [])
                    self.assertEqual((await client.put(path + "/portrait-choice", json={"filename": filename})).status_code, 404)

    async def test_duplicate_sheet_is_not_published(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            sheet = Image.new("RGBA", (600, 400))
            for row in range(2):
                for col in range(3):
                    ImageDraw.Draw(sheet).rectangle((col * 200 + 30, row * 200 + 30, col * 200 + 160, row * 200 + 160), fill="red")
            sheet.save(root / "sheet.png")
            with patch.object(main, "OUTPUT_DIR", str(root)), patch.object(portraits, "_library_dir", return_value=root):
                with self.assertRaisesRegex(Exception, "重复"):
                    portraits._split_portrait_sheet("/output/sheet.png", "a" * 16)
            self.assertEqual(list((root / "thumbnails").glob("*.png")), [])


if __name__ == "__main__":
    unittest.main()
