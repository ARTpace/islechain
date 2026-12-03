import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.persona_template import build_studio_prompt  # noqa: E402

CASES = [
    ("美术总监", {"height": "short", "outfit": "jacket", "hair_style": "short", "hair": "#2f2b33",
              "eye": "#8a623c", "face_acc": "none", "prop": "swatch", "shirt": "#2f6b58",
              "accent": "#d99a4e", "pants": "#2a2f3a", "skin": "#f4d3b4", "species": "human",
              "hat": "none"}, "沉着、果断的负责人"),
    ("玩法策划", {"height": "mid", "outfit": "coat", "hair_style": "medium", "hair": "#1e1c22",
              "eye": "#4a6fa5", "face_acc": "round", "prop": "notebook", "shirt": "#4a5b8c",
              "accent": "#c96b6b", "pants": "#343a4c", "skin": "#f0cdb0", "species": "human",
              "hat": "none"}, "认真、条理清晰的策划"),
    ("AI 程序员", {"height": "tall", "outfit": "hoodie", "hair_style": "spiky", "hair": "#c9cbcf",
               "eye": "#6fc2d9", "face_acc": "phones", "prop": "tablet", "shirt": "#33414f",
               "accent": "#6fc2d9", "pants": "#2b3140", "skin": "#f6d9c2", "species": "cat",
               "hat": "none"}, "安静、聪明、有点宅"),
    ("摄影", {"height": "short", "outfit": "vest", "hair_style": "twin", "hair": "#c96a3a",
            "eye": "#6aa564", "face_acc": "goggles", "prop": "camera", "shirt": "#6b5443",
            "accent": "#d0a05a", "pants": "#3b3a3e", "skin": "#f3d1b0", "species": "fox",
            "hat": "none"}, "活泼、爱到处拍"),
    ("概念设计", {"height": "mid", "outfit": "robe", "hair_style": "bun", "hair": "#4b3a5c",
              "eye": "#8a5cc2", "face_acc": "mask", "prop": "brush", "shirt": "#5c4a6e",
              "accent": "#c9a35a", "pants": "#3a3346", "skin": "#eed0bb", "species": "human",
              "hat": "none"}, "神秘、慢条斯理"),
    ("制作人", {"height": "tall", "outfit": "suit", "hair_style": "slick", "hair": "#26364f",
             "eye": "#b8455a", "face_acc": "monocle", "prop": "scroll", "shirt": "#2c3444",
             "accent": "#b8935a", "pants": "#232a36", "skin": "#f2d2b8", "species": "human",
             "hat": "none"}, "严厉、精于算计"),
]

out = [{"name": n, "prompt": build_studio_prompt(look, hint)} for n, look, hint in CASES]
print(json.dumps(out, ensure_ascii=False, indent=1))
