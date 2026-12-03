"""角色立绘的「唯一位置」与派生资源。

立绘文件只有一份，放在 <用户数据根>/ability-library/thumbnails/ 下
（应用本来就认这一份，personas.json 的 thumbnail 指向它）。
本模块只做两件派生的事，避免再出现第二份大图：

    thumbnails/avatars/<id>.png   160×240 头像缩略图，列表/卡片用小图
    gallery/index.json            图库元数据
    gallery/library-data.js       图库页面直接引用的同一份数据
    gallery/contact-sheet.png     总览拼图

业务代码（路由、脚本、页面）都用这里的函数，别自己拼路径。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

THUMB_SIZE = (160, 240)
MEDIA_PREFIX = "/character-library/media/"

# 内容不可用（不是 chibi 角色立绘 / 带底座 / 剪影）的老图，挡在图库外
EXCLUDE_IDS = {
    "chat:default",           # 黑色人物剪影
    "chat:preset-anime01",    # 踩圆形草托，画风与其余不一致
    "chat:preset-mrvnr1y1",   # 巨构建筑，不是角色
}

AGE_LABEL = {"young": "少年", "adult": "青年", "mature": "中年", "senior": "老年"}
BODY_LABEL = {"slim": "偏瘦", "normal": "标准", "sturdy": "壮实", "heavy": "偏胖"}
HEIGHT_LABEL = {"short": "矮", "mid": "中", "tall": "高"}
SPECIES_LABEL = {"human": "人类", "cat": "猫耳", "fox": "狐耳", "rabbit": "兔耳",
                 "panda": "熊猫耳", "bear": "熊耳"}
HAIR_LABEL = {"short": "短发", "bob": "齐耳", "medium": "中长发", "long": "长发",
              "twin": "双马尾", "bun": "丸子头", "spiky": "刺猬头", "slick": "背头"}
OUTFIT_LABEL = {"jacket": "夹克", "coat": "长外套", "hoodie": "卫衣", "vest": "马甲",
                "robe": "长袍", "suit": "西装", "dress": "连衣裙", "tee": "T恤"}

FONT_CANDIDATES = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\msyhbd.ttc"]
MASTER_PATTERN = re.compile(r"[0-9a-f]{32}\.(?:png|jpe?g|webp)")


def thumbnails_dir(library_root) -> Path:
    return Path(library_root) / "thumbnails"


def avatars_dir(library_root) -> Path:
    return thumbnails_dir(library_root) / "avatars"


def heads_dir(library_root) -> Path:
    """头像裁切：组队槽、小队头像这些小圆形格子用，只截头部。"""
    return thumbnails_dir(library_root) / "heads"


def gallery_dir(library_root) -> Path:
    return Path(library_root) / "gallery"


def safe_id(identifier: str) -> str:
    text = re.sub(r"[^0-9A-Za-z_-]+", "-", str(identifier or "")).strip("-")
    return (text or "persona")[:90]


def avatar_name(identifier: str) -> str:
    return safe_id(identifier) + ".png"


def master_name(persona) -> str:
    """personas.json 里 thumbnail 的文件名，不是角色图就返回空串。"""
    name = str((persona or {}).get("thumbnail") or "").rsplit("/", 1)[-1]
    return name if MASTER_PATTERN.fullmatch(name) else ""


def _font(size):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def make_avatar(master: Path, library_root, identifier: str, force: bool = False) -> Path | None:
    """从立绘主图生成 160×240 头像；主图更新后强制重做。"""
    if not master.is_file():
        return None
    target = avatars_dir(library_root) / avatar_name(identifier)
    if target.is_file() and not force and target.stat().st_mtime >= master.stat().st_mtime:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(master) as opened:
        art = opened.convert("RGBA")
    art.thumbnail(THUMB_SIZE, Image.LANCZOS)
    canvas = Image.new("RGBA", THUMB_SIZE, (0, 0, 0, 0))
    canvas.alpha_composite(art, ((THUMB_SIZE[0] - art.width) // 2, THUMB_SIZE[1] - art.height))
    canvas.save(target, "PNG", optimize=True)
    return target


def guess_gender(persona, look) -> str:
    """性别自动分类：look 里有就用，否则看名字/描述，再退回服装发型。

    数据里从来没有性别字段，这里只做「能自动就自动」，识别不出的留空，
    图库里显示为「未识别」，不再让人手点。
    """
    explicit = str((look or {}).get("gender") or "").lower()
    if explicit in ("male", "female"):
        return explicit
    text = " ".join(str(persona.get(key) or "") for key in ("name", "description")).lower()
    female_words = ("女性", "女孩", "女生", "女神", "女装", "少妇", "少女", "她", "姐", "妹", "妈", "娘", "姑", "姨")
    if any(word in text for word in female_words):
        return "female"
    if any(word in text for word in ("男性", "男孩", "男生", "男神", "哥", "弟", "爸", "父", "叔")):
        return "male"
    look = look or {}
    # 这套人设没有性别字段，文字里也基本不写：退回发型/服装判断，
    # 长发、中长发、齐耳、双马尾、连衣裙一律归女，其余归男。
    if look.get("outfit") == "dress" or look.get("hair_style") in ("twin", "long", "bob", "medium"):
        return "female"
    return "male"


def make_head(master: Path, library_root, identifier: str, force: bool = False) -> Path | None:
    """从立绘主图裁头部头像，按「头有多大」归一化，而不是按画布比例。

    各批立绘在画布里的占幅不一样（有的画得小、有的几乎撑满），
    所以先量出人物边界，再取顶部约 42% 作为头部，按头部宽度定方形裁切框，
    这样 86 个头像的头围看起来一致。
    """
    if not master.is_file():
        return None
    target = heads_dir(library_root) / avatar_name(identifier)
    if target.is_file() and not force and target.stat().st_mtime >= master.stat().st_mtime:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(master) as opened:
        art = opened.convert("RGBA")

    alpha = art.getchannel("A").point(lambda value: 255 if value >= 24 else 0)
    bounds = alpha.getbbox() or (0, 0, art.width, art.height)
    x0, y0, x1, y1 = bounds
    height, width = y1 - y0, x1 - x0
    band_h = max(1, int(height * 0.42))
    band_box = alpha.crop((x0, y0, x1, y0 + band_h)).getbbox() or (0, 0, width, band_h)
    head_left, head_right = x0 + band_box[0], x0 + band_box[2]
    side = int(max((head_right - head_left) * 1.14, band_h * 1.06))
    center_x = (head_left + head_right) // 2
    top = max(0, y0 - int(side * 0.05))
    canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    crop = art.crop((center_x - side // 2, top, center_x + side // 2, top + side))
    canvas.alpha_composite(crop, (0, 0))
    canvas.resize((160, 160), Image.LANCZOS).save(target, "PNG", optimize=True)
    return target


def _record(persona, look, index, master: str) -> dict:
    age = look.get("age") or "adult"
    body = look.get("body") or "normal"
    height = look.get("height") or "mid"
    species = (look.get("species") or "human").lower()
    hair = look.get("hair_style") or "short"
    outfit = look.get("outfit") or "jacket"
    return {
        "index": index,
        "id": persona.get("id"),
        "name": persona.get("name") or persona.get("id"),
        "source": persona.get("source") or "other",
        "description": (persona.get("description") or "").strip()[:120],
        "age": AGE_LABEL.get(age, age), "age_key": age,
        "body": BODY_LABEL.get(body, body), "body_key": body,
        "height": HEIGHT_LABEL.get(height, height), "height_key": height,
        "species": SPECIES_LABEL.get(species, species),
        "hair": HAIR_LABEL.get(hair, hair),
        "outfit": OUTFIT_LABEL.get(outfit, outfit),
        "hair_color": look.get("hair"),
        # 男女不再靠人工点：能识别就自动归类，识别不出留空（筛选里叫「未识别」）
        "gender": guess_gender(persona, look),
        "gender_guess": "female" if (outfit == "dress" or hair == "twin") else "",
        "file": master,
        # 图库页直接读静态挂载（不需要登录令牌，也不会再复制一份图）
        "url": MEDIA_PREFIX + master,
        "avatar": str(persona.get("avatar") or ""),
        "avatar_url": MEDIA_PREFIX + "avatars/" + avatar_name(persona.get("id")),
    }


def contact_sheet(records, library_root, columns=8, tile=(150, 225), pad=14):
    cell_w, cell_h = tile[0] + pad, tile[1] + 42
    height = ((len(records) + columns - 1) // columns) * cell_h + pad
    sheet = Image.new("RGB", (columns * cell_w + pad, height), (26, 27, 32))
    draw = ImageDraw.Draw(sheet)
    small = _font(13)
    thumbs = thumbnails_dir(library_root)
    for index, row in enumerate(records):
        col, line = index % columns, index // columns
        x = pad + col * cell_w
        y = pad + line * cell_h
        box = Image.new("RGB", tile, (245, 245, 245))
        with Image.open(thumbs / row["file"]) as opened:
            art = opened.convert("RGBA")
            art.thumbnail(tile, Image.LANCZOS)
            box.paste(art, ((tile[0] - art.width) // 2, tile[1] - art.height), art)
        sheet.paste(box, (x, y))
        draw.text((x + 2, y + tile[1] + 4), row["name"][:11], fill=(220, 220, 225), font=small)
        draw.text((x + 2, y + tile[1] + 21),
                  f"{row['age']}·{row['body']}·{row['height']}", fill=(120, 120, 130), font=small)
    out = gallery_dir(library_root) / "contact-sheet.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, "PNG")
    return out


def build(personas, library_root, make_sheets: bool = True) -> list:
    """重建图库元数据 + 头像，返回入库记录。调用方负责把 avatar 写回 personas.json。"""
    from core.persona_look import normalize_look
    from core.persona_template import apply_role

    rows = sorted(personas, key=lambda r: (r.get("source") or "", r.get("name") or ""))
    records = []
    for item in rows:
        if item.get("id") in EXCLUDE_IDS:
            continue
        master = master_name(item)
        if not master or not (thumbnails_dir(library_root) / master).is_file():
            continue
        seed = item.get("id") or item.get("name") or "persona"
        look = apply_role(normalize_look(item.get("look"), seed), item)
        avatar = make_avatar(thumbnails_dir(library_root) / master, library_root, item["id"])
        make_head(thumbnails_dir(library_root) / master, library_root, item["id"])
        records.append(_record(item, look, len(records) + 1, master))
    out = gallery_dir(library_root)
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "library-data.js").write_text(
        "window.LIBRARY = " + json.dumps(records, ensure_ascii=False) + ";\n", encoding="utf-8")
    if make_sheets and records:
        contact_sheet(records, library_root)
    _prune_avatars(records, library_root)
    _prune_heads(records, library_root)
    return records


def _prune_avatars(records, library_root) -> None:
    keep = {Path(r["avatar"]).name for r in records if r.get("avatar")}
    folder = avatars_dir(library_root)
    if not folder.is_dir():
        return
    for path in folder.glob("*.png"):
        if path.name not in keep:
            path.unlink(missing_ok=True)


def _prune_heads(records, library_root) -> None:
    folder = heads_dir(library_root)
    if not folder.is_dir():
        return
    keep = {avatar_name(r["id"]) for r in records if r.get("id")}
    for path in folder.glob("*.png"):
        if path.name not in keep:
            path.unlink(missing_ok=True)


def delete(ids, personas, library_root) -> dict:
    """按角色 id 删掉磁盘上的立绘主图与头像，返回删掉的文件与字节数。"""
    thumbs = thumbnails_dir(library_root)
    avatars = avatars_dir(library_root)
    heads = heads_dir(library_root)
    files, freed = [], 0
    for identifier in ids:
        item = personas.get(identifier) or {}
        master = master_name(item)
        targets = []
        if master:
            targets.append(thumbs / master)
        targets.append(avatars / avatar_name(identifier))
        targets.append(heads / avatar_name(identifier))
        for path in targets:
            if path.is_file():
                freed += path.stat().st_size
                path.unlink()
                files.append(path)
    return {"files": [str(path) for path in files], "bytes": freed}
