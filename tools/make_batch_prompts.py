import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.persona_look import normalize_look  # noqa: E402
from core.persona_template import apply_role, build_studio_prompt  # noqa: E402

STORE = os.path.expandvars(r"%APPDATA%\islechain\ability-library\personas.json")
data = json.load(open(STORE, encoding="utf-8"))

IDS = [
    "game:game-director",
    "game:systems-designer",
    "game:art-director",
    "game:stylized",
    "material:default",
    "studio:ai-programmer",
    "chat:preset-mqw2nd1o",
    "game:default",
]

out = []
for pid in IDS:
    persona = data.get(pid) or {}
    look = normalize_look(persona.get("look"), pid)   # 没配过 look 的角色按 id 稳定取一套
    look = apply_role(look, persona)
    out.append({
        "id": pid,
        "name": persona.get("name") or pid,
        "look": look,
        "prompt": build_studio_prompt(look, (persona.get("description") or "").strip()),
    })

print(json.dumps(out, ensure_ascii=False, indent=1))
