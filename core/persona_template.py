"""统一模板（studio preset）：朝向、构图、骨架固定，只放开 7 个可变属性。

固定（任何角色都不动）：
  正面朝镜头 · 视线与镜头同高 · 全身头到脚 · 居中 · 双脚落在底部同一基线 ·
  镜头距离与角色占画面比例恒定 · 手臂位置恒定

可变（look 里的字段决定）：
  height 身高 / outfit 服装 / hair_style 发型 / hair 发色 / face_acc 脸部配件 /
  eye 瞳色 / prop 小物件（+ species 种族、hat 帽子、肤色）
"""
from __future__ import annotations

import hashlib

# —— 锁死的构图模板（纯文字描述，不依赖参考图，换渠道也能照做）——
LOCKED = (
    "画一个 Q 版 chibi 角色贴纸立绘：3.5 头身，大头小身、肩膀窄、四肢短圆；"
    "全身从头到脚完整入画；这不是正面站姿——身体侧转约 20 度（统一向画面右侧，观众视角）："
    "近侧肩膀更靠外、肩线更低，近侧手臂完整可见，远侧手臂被躯干遮住三分之一左右；"
    "鼻子和下巴偏离面部中线、偏向画面右侧，能看到一点点侧脸轮廓，两只眼睛远近略有大小差；"
    "但神态仍然是看着镜头；不回头、不弯腰、不跳跃；"
    "双脚一前一后轻微错开，都落在画面底部同一条水平线上；"
    "画面竖版 2:3，角色高度约占画面四分之三，四周留白均匀；"
    "整个轮廓包一圈粗细一致的暖棕色描边（偏柔和，不是纯黑硬边），粗细约为角色身高的六十分之一；"
    "上色是平涂色块加一层柔和的单层阴影，脸颊带一点淡腮红，没有渐变、没有高光反射、没有厚涂质感；"
    "五官简洁：圆润的眼睛带一个白色高光点、眉毛是短短一道、嘴是小微笑；"
    "纯白背景，背景里什么都没有。"
)

STYLE_ANCHOR = (
    "画风关键词：日系手游 chibi 贴纸立绘 / 干净矢量感 / 暖棕描边平涂 / 可爱亲和；"
    "不要写实、不要半写实、不要美式卡通、不要纯黑硬描边。"
)

HEIGHT_TEXT = {
    "short": "身高偏矮：约 3 头身，头更大更圆，腿更短",
    "mid": "身高中等：约 3.4 头身，标准比例",
    "tall": "身高偏高：约 3.8 头身，腿更长，躯干略瘦",
}

HAIR_STYLE_TEXT = {
    "short": "利落短发，额头露出来",
    "bob": "齐耳短发，发尾内扣",
    "medium": "中长发，发尾过颈",
    "long": "长发披肩",
    "twin": "双马尾，发圈在两侧偏高位置",
    "bun": "半扎丸子头，额前留碎发",
    "spiky": "刺猬短发，向上翘",
    "slick": "全部往后梳的背头",
}

OUTFIT_TEXT = {
    "jacket": "短款工装夹克，胸前两个口袋，内搭圆领衫，直筒长裤，短靴",
    "coat": "及膝长外套，双排扣，内搭衬衫，长裤，皮鞋",
    "hoodie": "宽松连帽卫衣，帽子垂在背后，束脚裤，运动鞋",
    "vest": "短款背心外穿，里面是长袖，短裤配长袜，小挂包",
    "robe": "宽松长袍，腰带束起，下摆有开衩，布鞋",
    "suit": "合身马甲配衬衫，挽起袖口，西裤，皮鞋",
    "dress": "简约连身裙配短外套，过膝长袜，小皮鞋",
    "tee": "宽T恤塞进高腰裤，腰间系一块布，帆布鞋",
}

FACE_ACC_TEXT = {
    "none": "不戴任何脸部配件",
    "glasses": "细框眼镜",
    "round": "圆框眼镜",
    "goggles": "护目镜架在额头上",
    "phones": "头戴式耳机挂在脖子上",
    "mask": "下半脸口罩拉到下巴",
    "monocle": "单边眼镜夹在一只眼睛上",
    "patch": "一只眼睛贴着眼罩",
}

PROP_STUDIO_TEXT = {
    "none": "手里不拿东西，双手自然下垂",
    "swatch": "一手在胸前举着一小叠色卡",
    "stylus": "一手拿着一支触控笔",
    "notebook": "双手抱着一本翻开的小笔记本",
    "tablet": "双手抱一块小尺寸平板",
    "camera": "双手捧着一台小相机",
    "brush": "一手拿着一支画笔",
    "wrench": "一手拿着一把小扳手",
    "cube": "一手托着一个小方块",
    "scroll": "一手拿着一卷纸",
}


# —— 专属套装：职业道具之外的「脚边小伙伴」和「随身小物」——
# 只锁摆放规则（位置/大小/基线固定），物种和动作跟着职业走，毛色跟角色的点缀色走，
# 于是同一批角色看起来各有一只不同的伙伴，构图却仍然整齐。
SIGNATURE = {
    "none":     ("一只圆滚滚的奶猫", "坐着歪头看镜头，尾巴绕到脚前", "胸口别着一枚小圆徽章"),
    "swatch":   ("一只叼着迷你色卡的小仓鼠", "腮帮鼓鼓地站在脚边", "腰侧挂着一串小色卡"),
    "notebook": ("一只趴在便签上的小白兔", "耳朵垂下来、被翻开的便签压住一只耳朵", "胯边挂着一本小记事本"),
    "tablet":   ("一只戴着迷你耳机的小猫", "两只前爪搭在小平板上", "卫衣口袋里露出半截数据线"),
    "camera":   ("一只背着迷你相机的小松鼠", "蹲在脚边，大尾巴竖在身后", "斜挎一条窄相机背带"),
    "brush":    ("一只叼着画笔的小狐狸", "趴着，尾巴卷住颜料管", "围裙口袋插着几支画笔"),
    "wrench":   ("一只戴着迷你护目镜的小刺猬", "站在小工具箱旁", "腰带上挂着一把小螺丝刀"),
    "cube":     ("一只蹲在小方块上的方块猫", "身体也带一点方角，和方块拼在一起", "肩带上扣着一把小刻刀"),
    "scroll":   ("一只背着小卷轴的刺猬", "慢慢走在角色脚边", "怀里多夹着一张折角的纸"),
    "leaf":     ("一只头顶一片叶子的小青蛙", "蹲在脚边，眼睛圆圆的", "领口别着一片小小的叶子别针"),
}

PET_LINE = (
    "脚边伙伴：{pet}，{pose}；毛色用点缀色的浅色调（{accent} 提亮），"
    "位置固定在角色右脚外侧、与脚踩同一条基线，高度约为角色的五分之一，"
    "画得比角色简单一点（线条更细、只有一层阴影），不遮挡角色的腿。"
)

TRINKET_LINE = "随身小物：{trinket}，画小一点，作为点缀不抢主体；"

# —— 年龄感：不是所有人都二十岁，用脸部和发丝上的细节区分，比例仍是 chibi ——
AGE_TEXT = {
    "young": "年龄感二十岁上下：脸圆、脸颊饱满、面部光滑没有一条皱纹，眼神活",
    "adult": "年龄感三十岁上下：脸型略收长，眼下有一道很浅的眼袋线，法令纹极淡",
    "mature": "年龄感四十岁上下：脸型偏方、下颌略宽，眼角各画两三条短细纹，"
              "鼻翼到嘴角有一条淡法令纹，眼神沉稳",
    "senior": "年龄感五十岁上下：鬓角和头顶混入成片灰白发丝（约占三成），"
              "眼角鱼尾纹和额头两三条横纹清楚可见，法令纹明显，颈部略粗",
}
AGE_GUARD = ("年龄感要一眼能看出来，不要把所有角色都画成同一张年轻的脸；"
             "但身体比例仍然保持 chibi，不要画成写实的老态或皱纹堆满脸。")

# —— 体型：不是所有人都瘦，肩宽、肚子、脖子、四肢粗细都要跟着变 ——
BODY_TEXT = {
    "slim": "体型偏瘦（要看得出来）：肩窄、锁骨明显、四肢细长，衣服在身上有空隙，手腕脚踝很细",
    "normal": "体型匀称普通：不胖不瘦，肩膀宽度正常",
    "sturdy": "体型偏壮（要看得出来）：肩明显比胯宽、背厚、脖子短粗，上衣被肩膀撑出接近方的轮廓，手臂粗",
    "heavy": "体型偏胖（要看得出来）：整体轮廓是梨形，肚子把上衣顶成圆弧、腰比肩宽，"
             "衣服在肚子处有两三道横向褶皱，脸圆、下巴有一点点肉、四肢短而粗，站立时双脚稍微分开",
}
BODY_ORDER = ("slim", "normal", "sturdy", "heavy")
BODY_WEIGHTS = (0.2, 0.34, 0.3, 0.16)
BODY_GUARD = "这批角色里胖瘦必须肉眼可分，不要默认把所有人画成同一种匀称身材。"

# 长相多样性：chibi 也要分得出「哪个人是谁」，不能都是同一张漂亮脸
FACE_VARIETY = (
    "五官按职业和性格做区分，不要每个角色都用同一张精致脸："
    "眼睛可以大小不一、单眼皮或内双、圆鼻头或小翘鼻、"
    "允许有小雀斑、虎牙、不对称的眉毛；长相是挨得住的普通人，不是滤镜下的帅哥美女。"
)
AGE_ORDER = ("young", "adult", "mature", "senior")
# 权重：年轻和中年各占大头，五十岁的占一成——避免清一色小年轻
AGE_WEIGHTS = (0.28, 0.34, 0.26, 0.12)
# 有宠物的角色比例：不是人人带宠物
PET_RATE = 0.42


def _stable_ratio(seed, salt: str) -> float:
    """同一个角色永远同一个结果：0~1 的稳定伪随机，跨进程一致。"""
    digest = hashlib.sha1(("{0}|{1}".format(seed or "", salt)).encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / 0xFFFFFFFF


def build_studio_prompt(look: dict, role_hint: str = "") -> str:
    """统一模板版提示词：只有 7 个属性在变，其余全部锁死。

    注意：这里不用「参考图」的说法——走 API 时只有文字没有图，
    写「沿用参考图」模型会一脸茫然，反而把 chibi 比例画丢。
    """
    species = (look.get("species") or "human").lower()
    parts = [
        STYLE_ANCHOR,
        LOCKED,
        "按下面的设定上色和定型：",
        HEIGHT_TEXT.get(look.get("height") or "mid", HEIGHT_TEXT["mid"]) + "；",
        BODY_TEXT.get(look.get("body") or "normal", BODY_TEXT["normal"]) + "；",
        BODY_GUARD,
        FACE_VARIETY,
        "服装：" + OUTFIT_TEXT.get(look.get("outfit") or "jacket", OUTFIT_TEXT["jacket"]) + "；",
        "发型：" + HAIR_STYLE_TEXT.get(look.get("hair_style") or "short", HAIR_STYLE_TEXT["short"]) + "；",
        "发色 {}（用这个色相，明度抬高一点更贴纸感）；".format(look.get("hair", "#2f2b33")),
        "瞳色 {}，瞳孔里保留一个小高光点；".format(look.get("eye", "#4a3f52")),
        "脸部配件：" + FACE_ACC_TEXT.get(look.get("face_acc") or "none", FACE_ACC_TEXT["none"]) + "；",
        "手里：" + PROP_STUDIO_TEXT.get(look.get("prop") or "none", PROP_STUDIO_TEXT["none"]) + "；",
        AGE_TEXT.get(look.get("age") or "adult", AGE_TEXT["adult"]) + "；",
        AGE_GUARD,
    ]
    if look.get("pet_on"):
        parts.append(PET_LINE.format(
            pet=SIGNATURE.get(look.get("prop") or "none", SIGNATURE["none"])[0],
            pose=SIGNATURE.get(look.get("prop") or "none", SIGNATURE["none"])[1],
            accent=look.get("accent", "#d99a4e"),
        ))
    else:
        parts.append("这个角色身边没有宠物、没有小动物，脚边是空的；")
    parts.extend([
        TRINKET_LINE.format(
            trinket=SIGNATURE.get(look.get("prop") or "none", SIGNATURE["none"])[2]),
        "上衣主色 {}，点缀色 {}，下装 {}，肤色 {}；".format(
            look.get("shirt", "#3f6b5a"), look.get("accent", "#d99a4e"),
            look.get("pants", "#2f3542"), look.get("skin", "#f3d1b0")),
        _species_line(species) + "。",
    ])
    if role_hint:
        parts.append("角色气质：" + role_hint + "。")
    parts.append("不要文字、不要边框、不要场景、不要地面线、不要脚底影子、不要投影、"
                 "不要写实肌肉结构、不要长腿成人比例；"
                 "角色以外最多一只小动物（按上面说的来），不要出现第二只动物或一堆杂物。")
    return " ".join(parts)


def _species_line(species: str) -> str:
    return {
        "human": "种族保持人类，普通人耳",
        "cat": "种族：猫耳拟人，头顶一对猫耳，背后一条细长猫尾，人耳不保留",
        "fox": "种族：狐狸耳拟人，头顶一对大狐耳，身后一条蓬松大尾巴",
        "rabbit": "种族：兔耳拟人，头顶一对长兔耳，身后一个小圆尾巴",
        "panda": "种族：熊猫拟人，圆黑耳与黑眼圈，不画人类耳朵",
        "bear": "种族：熊拟人，圆小耳与浅色吻部",
    }.get(species, "种族保持人类")


# —— 职业 → 小物件：优先于调色板里的默认道具，避免「美术总监拿着树叶」这种错配 ——
# 顺序即优先级：越具体的职业越靠前，否则「风格化矮模师」会被「风格」抢成色卡。
ROLE_PROP = [
    (("通用助手",), "none"),
    (("制作人", "producer", "导演", "项目负责人"), "scroll"),
    (("材质", "3d", "建模", "模型", "矮模", "model"), "cube"),
    (("程序", "代码", "工程", "技术", "programmer", "code"), "tablet"),
    (("摄影", "镜头", "运镜", "camera", "photo"), "camera"),
    (("美术", "配色", "art", "style", "风格"), "swatch"),
    (("策划", "玩法", "关卡", "系统设计", "design", "level"), "notebook"),
    (("音频", "音乐", "音效", "audio", "sound"), "none"),
    (("文案", "写作", "剧本", "writer", "story"), "scroll"),
    (("概念", "原画", "插画", "concept", "illustrat"), "brush"),
]


def apply_role(look: dict, persona: dict) -> dict:
    """按角色名/简介把道具改成对得上职业的那一个，其余字段原样保留。

    先看「名字」，命中不了才看「简介」——否则美术总监的简介里出现「镜头」，
    就会被摄影规则抢走，拿着相机走来走去。
    """
    name = str(persona.get("name") or "").lower()
    desc = str(persona.get("description") or "").lower()
    seed = str(persona.get("id") or persona.get("name") or "")
    out = dict(look)
    out["age"] = persona_age(seed)
    out["body"] = persona_body(seed)
    out["pet_on"] = has_pet(seed)
    for text in (name, desc):
        if not text:
            continue
        for keys, prop in ROLE_PROP:
            if any(k in text for k in keys):
                out["prop"] = prop
                return out
    return out


def persona_age(seed) -> str:
    """按角色 id 稳定分配年龄档位：同一角色每次都是同一个年纪。"""
    ratio = _stable_ratio(seed, "age")
    acc = 0.0
    for key, weight in zip(AGE_ORDER, AGE_WEIGHTS):
        acc += weight
        if ratio < acc:
            return key
    return AGE_ORDER[-1]


def persona_body(seed) -> str:
    """按角色 id 稳定分配体型档位：同一角色每次都是同一个胖瘦。"""
    ratio = _stable_ratio(seed, "body")
    acc = 0.0
    for key, weight in zip(BODY_ORDER, BODY_WEIGHTS):
        acc += weight
        if ratio < acc:
            return key
    return BODY_ORDER[-1]


def has_pet(seed) -> bool:
    """约四成角色带宠物，其余脚边留空——避免整排卡片人人一只小动物。"""
    return _stable_ratio(seed, "pet") < PET_RATE

# 候选图的统一美术标准：和单张模板同一套，只是排成格子
SHEET_STYLE = (
    "chibi 贴纸风全身立绘：3 到 3.8 头身、大头小身、身体侧转约 20 度、全身头到脚、"
    "暖棕色统一描边、平涂加单层柔和阴影加淡腮红、五官简洁、眼睛圆润带一个小高光点；"
)


def build_sheet_prompt(persona: dict, look: dict, columns: int = 3, rows: int = 2) -> str:
    """一次出「多方案候选图」：同一角色的若干外观变体，画风/视角/构图完全统一。"""
    name = str(persona.get("name") or "角色").strip()
    desc = str(persona.get("description") or "").strip()
    variants = max(1, columns * rows)
    return " ".join([
        f"一张图里画 {columns} 列 × {rows} 行共 {variants} 个角色方案，每个格子正中间放一个完整角色，"
        "所有格子大小一致、角色高度占比一致、双脚落在各自格子的同一高度，格与格之间留出大片空白。",
        SHEET_STYLE,
        f"六个方案都是同一个角色「{name}」的六种外观变体：职业气质和小物件保持一致，"
        "只在发型、发色、服装款式与配色、脸部配件上做区分；是同一个人的六套造型，不是六个不同物种。",
        "第一个方案作为基准：{}。".format(
            "，".join([
                HEIGHT_TEXT.get(look.get("height") or "mid", HEIGHT_TEXT["mid"]),
                AGE_TEXT.get(look.get("age") or "adult", AGE_TEXT["adult"]),
                OUTFIT_TEXT.get(look.get("outfit") or "jacket", OUTFIT_TEXT["jacket"]),
                HAIR_STYLE_TEXT.get(look.get("hair_style") or "short", HAIR_STYLE_TEXT["short"]),
                "发色 " + str(look.get("hair", "#2f2b33")),
                "瞳色 " + str(look.get("eye", "#4a3f52")),
                FACE_ACC_TEXT.get(look.get("face_acc") or "none", FACE_ACC_TEXT["none"]),
                PROP_STUDIO_TEXT.get(look.get("prop") or "none", PROP_STUDIO_TEXT["none"]),
                _species_line((look.get("species") or "human").lower()),
            ])
        ),
        ("角色设定参考：" + desc + "。") if desc else "",
        "纯白背景，角色之外不要任何场景、地板、投影、网格线、方框、文字或数字；"
        "角色不要触到格子边缘，每格都留出安全边距；不要裁切、不要改画风。",
    ]).strip()


GROUP_CELLS = ("左上格", "右上格", "左下格", "右下格")


def build_group_sheet_prompt(items: list, looks: list, columns: int = 2, rows: int = 2) -> str:
    """一张图排多个【互相不同】的角色，每格一个；2×2 时每格约 512×768，正好当缩略图。

    和 build_sheet_prompt 的区别：那个是"同一个人六套造型"，这个是"四个人各一张脸"，
    所以必须逐格给出身份描述，并明确禁止串味。
    """
    count = max(1, columns * rows)
    items = list(items)[:count]
    looks = list(looks)[:count]
    parts = [
        f"一张图里画 {columns} 列 × {rows} 行共 {count} 个互相不同角色的贴纸立绘，"
        "每个格子正中间放一个完整角色，格子大小一致、角色高度占比一致、"
        "双脚落在各自格子的同一高度，格与格之间留出大片空白。",
        SHEET_STYLE,
        f"{count} 个角色是 {count} 个不同的人，发型、发色、服装配色、道具、胖瘦、年龄都要明显不同，"
        "禁止把几个角色的特征混到一个身上，也不要画成同一张脸换了衣服。",
    ]
    for index, (item, look) in enumerate(zip(items, looks)):
        name = str(item.get("name") or "角色").strip()
        desc = str(item.get("description") or "").strip()
        traits = "，".join([
            HEIGHT_TEXT.get(look.get("height") or "mid", HEIGHT_TEXT["mid"]),
            AGE_TEXT.get(look.get("age") or "adult", AGE_TEXT["adult"]),
            BODY_TEXT.get(look.get("body") or "normal", BODY_TEXT["normal"]),
            OUTFIT_TEXT.get(look.get("outfit") or "jacket", OUTFIT_TEXT["jacket"]),
            HAIR_STYLE_TEXT.get(look.get("hair_style") or "short", HAIR_STYLE_TEXT["short"]),
            "发色 " + str(look.get("hair", "#2f2b33")),
            "瞳色 " + str(look.get("eye", "#4a3f52")),
            FACE_ACC_TEXT.get(look.get("face_acc") or "none", FACE_ACC_TEXT["none"]),
            PROP_STUDIO_TEXT.get(look.get("prop") or "none", PROP_STUDIO_TEXT["none"]),
            _species_line((look.get("species") or "human").lower()),
        ])
        line = f"{GROUP_CELLS[index] if index < len(GROUP_CELLS) else f'第{index + 1}格'}：角色「{name}」，{traits}"
        if desc:
            line += f"；人设参考：{desc[:120]}"
        parts.append(line + "。")
    parts.append(
        "纯白背景，角色之外不要任何场景、地板、投影、网格线、方框、文字或数字；"
        "每个角色都不要触到格子边缘，每格留出安全边距；不要裁切、不要改画风。"
    )
    return " ".join(parts).strip()
