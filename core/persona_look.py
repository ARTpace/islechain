"""角色小人形象（look）的契约：名册、详情、对话选择器共用的像素头像。

为什么单独一份：角色库的视觉语言是「像素小人 + 浮岛」，而 `visual` 是给出图模型看的
长相锚定词。两者服务不同对象（渲染 vs 生成），混在一起会让「换个头像」变成「改出图参数」。
字段只加不改：

    look = {
        "hair": "#c8ccd6",   # 头发
        "skin": "#f3d1b0",
        "shirt": "#2f4a6b",  # 上衣
        "pants": "#2a3140",
        "accent": "#e0a33c", # 帽子/腰带/道具的点缀色
        "eye": "#221f24",
        "hat": "none" | "beret" | "goggles" | "cap" | "bun",
        "prop": "none" | "wrench" | "brush" | "tablet" | "cube" | "camera" | "leaf",
        "island": "grass" | "sand" | "blossom",
    }

缺字段从 PALETTE 里按角色 id 稳定取一套补上——同一角色永远同一套，
不随角色列表顺序变（早前前端按下标取色，插一个角色全员换脸）。
颜色只接受 `#rgb` / `#rrggbb` / `#rrggbbaa`，因为最终会拼进 SVG 属性。
"""

import hashlib
import re

LOOK_FIELDS = ('hair', 'skin', 'shirt', 'pants', 'accent', 'eye', 'hat', 'prop', 'island', 'species',
               'height', 'hair_style', 'outfit', 'face_acc')
COLOR_FIELDS = ('hair', 'skin', 'shirt', 'pants', 'accent', 'eye')
HATS = ('none', 'beret', 'goggles', 'cap', 'bun')
PROPS = ('none', 'wrench', 'brush', 'tablet', 'cube', 'camera', 'leaf')
ISLANDS = ('grass', 'sand', 'blossom')
# 种族：人类之外只是在小人身上加耳朵/尾巴/花纹
SPECIES = ('human', 'cat', 'fox', 'rabbit', 'panda', 'bear')

# —— 统一模板放开的四个外观属性（朝向/构图/骨架全部锁死，不在这里）——
HEIGHTS = ('short', 'mid', 'tall')                      # 3.0 / 3.4 / 3.8 头身
HAIR_STYLES = ('short', 'bob', 'medium', 'long', 'twin', 'bun', 'spiky', 'slick')
OUTFITS = ('jacket', 'coat', 'hoodie', 'vest', 'robe', 'suit', 'dress', 'tee')
FACE_ACCS = ('none', 'glasses', 'round', 'goggles', 'phones', 'mask', 'monocle', 'patch')
# 头像两种来源：像素小人（默认，随角色库视觉语言）/ 立绘缩略图（AI 生成，封面用）
AVATAR_STYLES = ('pixel', 'portrait')
DEFAULT_AVATAR_STYLE = 'pixel'

# 十二套现成的配色：与前端原来的 LOOKS 一致，老角色换过来的观感不变。
# 每套顺带定义好统一模板里的身高/发型/服装/脸部配件，保证「同一个人换到新体系也还是他」。
PALETTE = (
    {'hair': '#8a623c', 'skin': '#f3d1b0', 'shirt': '#5b7c65', 'pants': '#3b4252',
     'accent': '#e09f5a', 'eye': '#4a3428', 'hat': 'goggles', 'prop': 'wrench', 'island': 'grass',
     'height': 'mid', 'hair_style': 'short', 'outfit': 'jacket', 'face_acc': 'goggles'},
    {'hair': '#4a3731', 'skin': '#f5d6b8', 'shirt': '#7c658f', 'pants': '#353746',
     'accent': '#e8a87c', 'eye': '#3c5a7a', 'hat': 'beret', 'prop': 'brush', 'island': 'blossom',
     'height': 'mid', 'hair_style': 'medium', 'outfit': 'coat', 'face_acc': 'glasses'},
    {'hair': '#6b4932', 'skin': '#f3d1b0', 'shirt': '#d68c59', 'pants': '#465362',
     'accent': '#7bc6a4', 'eye': '#4f6b3a', 'hat': 'bun', 'prop': 'cube', 'island': 'sand',
     'height': 'short', 'hair_style': 'bun', 'outfit': 'vest', 'face_acc': 'none'},
    {'hair': '#383b4a', 'skin': '#f1cfb0', 'shirt': '#4f7a94', 'pants': '#2f3440',
     'accent': '#e7be62', 'eye': '#8a5a2a', 'hat': 'cap', 'prop': 'tablet', 'island': 'grass',
     'height': 'tall', 'hair_style': 'spiky', 'outfit': 'hoodie', 'face_acc': 'phones'},
    {'hair': '#2e3440', 'skin': '#f4d5b6', 'shirt': '#496e68', 'pants': '#2e3440',
     'accent': '#6ec4db', 'eye': '#5c4a86', 'hat': 'goggles', 'prop': 'leaf', 'island': 'grass',
     'height': 'mid', 'hair_style': 'long', 'outfit': 'robe', 'face_acc': 'mask'},
    {'hair': '#594236', 'skin': '#f5d5b7', 'shirt': '#8f6b53', 'pants': '#3b3d47',
     'accent': '#e0a96d', 'eye': '#3f6a74', 'hat': 'cap', 'prop': 'camera', 'island': 'sand',
     'height': 'tall', 'hair_style': 'slick', 'outfit': 'suit', 'face_acc': 'monocle'},
    {'hair': '#3f2f45', 'skin': '#f2cfae', 'shirt': '#6b5b95', 'pants': '#33304a',
     'accent': '#b8a1e8', 'eye': '#2f5e58', 'hat': 'none', 'prop': 'tablet', 'island': 'blossom',
     'height': 'short', 'hair_style': 'bob', 'outfit': 'tee', 'face_acc': 'round'},
    {'hair': '#c9ccd4', 'skin': '#f4d3b4', 'shirt': '#2f4a6b', 'pants': '#2a3140',
     'accent': '#e0a33c', 'eye': '#7c9fc4', 'hat': 'none', 'prop': 'wrench', 'island': 'grass',
     'height': 'tall', 'hair_style': 'spiky', 'outfit': 'hoodie', 'face_acc': 'phones'},
    {'hair': '#2b3a3a', 'skin': '#eccbae', 'shirt': '#3f7d78', 'pants': '#2b3336',
     'accent': '#7fd8c8', 'eye': '#4a3a52', 'hat': 'goggles', 'prop': 'leaf', 'island': 'blossom',
     'height': 'mid', 'hair_style': 'bun', 'outfit': 'robe', 'face_acc': 'patch'},
    {'hair': '#5c3a2e', 'skin': '#f6d8bb', 'shirt': '#a85c3d', 'pants': '#3f3230',
     'accent': '#f0c26a', 'eye': '#a05a42', 'hat': 'beret', 'prop': 'brush', 'island': 'sand',
     'height': 'short', 'hair_style': 'twin', 'outfit': 'dress', 'face_acc': 'none'},
    {'hair': '#4a4f39', 'skin': '#f1d0b2', 'shirt': '#6f7d44', 'pants': '#333826',
     'accent': '#c9d16a', 'eye': '#6b6a35', 'hat': 'cap', 'prop': 'cube', 'island': 'grass',
     'height': 'tall', 'hair_style': 'slick', 'outfit': 'jacket', 'face_acc': 'glasses'},
    {'hair': '#3a2b34', 'skin': '#f5d6b8', 'shirt': '#7a4460', 'pants': '#302530',
     'accent': '#e58ba8', 'eye': '#7a4a62', 'hat': 'bun', 'prop': 'camera', 'island': 'blossom',
     'height': 'mid', 'hair_style': 'long', 'outfit': 'coat', 'face_acc': 'mask'},
)

_COLOR = re.compile(r'^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')


def _color(value, fallback):
    text = str(value or '').strip()
    return text.lower() if _COLOR.match(text) else fallback


def _choice(value, options, fallback):
    text = str(value or '').strip().lower()
    return text if text in options else fallback


def seed_index(seed):
    """角色 id → 调色板下标。取 sha1 前 8 位，跨进程稳定。"""
    digest = hashlib.sha1(str(seed or '').encode('utf-8')).hexdigest()
    return int(digest[:8], 16) % len(PALETTE)


def default_look(seed=''):
    look = dict(PALETTE[seed_index(seed)])
    look['species'] = 'human'
    return look


def normalize_look(raw, seed=''):
    """永远返回完整 dict：缺的字段按 seed 补默认，非法颜色/样式静默降级。"""
    base = default_look(seed)
    source = raw if isinstance(raw, dict) else {}
    look = {}
    for key in COLOR_FIELDS:
        look[key] = _color(source.get(key), base[key])
    look['hat'] = _choice(source.get('hat'), HATS, base['hat'])
    look['prop'] = _choice(source.get('prop'), PROPS, base['prop'])
    look['island'] = _choice(source.get('island'), ISLANDS, base['island'])
    look['species'] = _choice(source.get('species'), SPECIES, base.get('species', 'human'))
    look['height'] = _choice(source.get('height'), HEIGHTS, base['height'])
    look['hair_style'] = _choice(source.get('hair_style'), HAIR_STYLES, base['hair_style'])
    look['outfit'] = _choice(source.get('outfit'), OUTFITS, base['outfit'])
    look['face_acc'] = _choice(source.get('face_acc'), FACE_ACCS, base['face_acc'])
    return look


def has_look(raw):
    """只声明了默认值不算自定义：用来区分「用户配过」和「系统兜底」。"""
    source = raw if isinstance(raw, dict) else {}
    return any(str(source.get(key) or '').strip() for key in LOOK_FIELDS)


def normalize_avatar_style(raw):
    return _choice(raw, AVATAR_STYLES, DEFAULT_AVATAR_STYLE)


def palette():
    """给编辑器的现成配色。前端不复制这份清单，只消费接口。"""
    return [normalize_look(item) for item in PALETTE]

