import json
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
from core.persona_prompt import build_persona_prompt  # noqa: E402

STORE = os.path.expandvars(r"%APPDATA%\islechain\ability-library\personas.json")
data = json.load(open(STORE, encoding="utf-8"))

CASES = [
    ("game:art-director", {
        "hair": "#6b4a2f", "skin": "#f3d1b0", "shirt": "#3f6b5a", "pants": "#2f3542",
        "accent": "#d99a4e", "eye": "#221f24", "hat": "none", "prop": "none", "species": "human"}),
    ("game:systems-designer", {
        "hair": "#2c2a33", "skin": "#f0cdb0", "shirt": "#4a5b8c", "pants": "#3a3f52",
        "accent": "#c96b6b", "eye": "#221f24", "hat": "cap", "prop": "none", "species": "rabbit"}),
    ("studio:ai-programmer", {
        "hair": "#c9cbcf", "skin": "#f6d9c2", "shirt": "#3a4a5e", "pants": "#2b3140",
        "accent": "#6fc2d9", "eye": "#221f24", "hat": "none", "prop": "tablet", "species": "cat"}),
    ("chat:preset-mqw2nd1o", {
        "hair": "#8a623c", "skin": "#f3d1b0", "shirt": "#6b5443", "pants": "#3b3a3e",
        "accent": "#d0a05a", "eye": "#221f24", "hat": "none", "prop": "camera", "species": "fox"}),
]

out = {}
for pid, look in CASES:
    persona = data.get(pid) or {"name": pid}
    prompt = build_persona_prompt(persona, look, style="sticker")
    prompt += " Keep the exact art style of the reference images: same outline weight and color, same flat shading, same dark grey background and drop shadow."
    out[pid] = {"name": persona.get("name"), "species": look["species"], "prompt": prompt}

print(json.dumps(out, ensure_ascii=False, indent=1))
