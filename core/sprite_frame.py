"""把生成好的角色立绘归一化到统一画布：脚底同一基线、水平居中、按身高档位缩放。

模型每次给的构图会有 3%~7% 的漂移，靠提示词喊「保持一致」压不住，
所以统一交给这一步程序化对齐：先裁到内容，再按档位缩放，最后贴到固定画布基线。
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image

# 画布与基线（所有卡片资产共用同一套数字）
CANVAS = (768, 1152)
BASELINE = 0.92          # 脚底落在画布高度的 92%
CENTER = 0.5

# 身高档位 → 内容高度占画布的比例（矮/中/高）
# 只留 6% 的差距：身高应该由「头身比」表达，主要由模型画出来；
# 这里如果按 0.66/0.75/0.83 缩放，卡片并排时角色会一大一小，像 bug。
TIER_HEIGHT = {"short": 0.86, "mid": 0.89, "tall": 0.92}


def normalize(cut: Image.Image, tier: str = "mid", canvas=CANVAS,
              baseline: float = BASELINE) -> Image.Image:
    w, h = canvas
    target_h = int(h * TIER_HEIGHT.get(tier, TIER_HEIGHT["mid"]))
    scale = target_h / cut.height
    new_w = max(1, int(round(cut.width * scale)))
    resized = cut.resize((new_w, target_h), Image.LANCZOS)

    out = Image.new("RGBA", canvas, (0, 0, 0, 0))
    left = int(round(w * CENTER - new_w / 2))
    top = int(round(h * baseline - target_h))
    out.paste(resized, (left, top), resized)
    return out


def normalize_file(src: str | Path, dst: str | Path, tier: str = "mid") -> dict:
    img = Image.open(src).convert("RGBA")
    out = normalize(img, tier)
    Path(dst).parent.mkdir(parents=True, exist_ok=True)
    out.save(dst)
    box = out.getbbox()
    return {
        "dst": str(dst),
        "feet_y_ratio": round(box[3] / out.height, 4),
        "center_x_ratio": round((box[0] + box[2]) / 2 / out.width, 4),
        "content_h_ratio": round((box[3] - box[1]) / out.height, 4),
    }
