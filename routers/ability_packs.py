"""能力包目录、校验与共享人设与技能管理。"""

import json
import logging
import re
import shutil
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path, PureWindowsPath

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import main as _main
from core import ability_packs
from core import skill_drop
from core import user_paths
from core.persona_look import (
    AVATAR_STYLES, HATS, ISLANDS, PROPS, has_look, normalize_avatar_style, normalize_look,
    palette as look_palette,
)
from core.persona_visual import has_visual, normalize_visual

router = APIRouter(prefix='/api/packs', tags=['packs'])


class ValidateRequest(BaseModel):
    folder: str = Field(min_length=1, max_length=1024)


def _username(request: Request):
    _main.ensure_same_origin_request(request)
    return _main.require_valid_token(_main.request_auth_token(request))


@router.get('')
async def list_packs(request: Request):
    _username(request)
    rows = [ability_packs.summary(entry) for entry in ability_packs.catalog()]
    return {
        'packs': rows,
        'counts': {
            'installed': sum(1 for row in rows if row['status'] == 'installed'),
            'installable': sum(1 for row in rows if row['status'] == 'installable'),
            'blocked': sum(1 for row in rows if row['status'] == 'blocked'),
            'invalid': sum(1 for row in rows if row['status'] == 'invalid'),
        },
    }


@router.get('/discover')
async def discover(request: Request):
    """软件与包的合并视图：只读探测，不执行任何应用代码。"""
    _username(request)
    return ability_packs.discover()


@router.post('/validate')
async def validate(payload: ValidateRequest, request: Request):
    """第三方作者用：校验一个包目录，逐条回显将被执行的 argv。"""
    _username(request)
    folder = Path(payload.folder).expanduser()
    if not folder.is_dir():
        raise HTTPException(status_code=400, detail='目录不存在：%s' % payload.folder)
    result = ability_packs.validate_folder(folder)
    if not result.get('ok'):
        raise HTTPException(status_code=400, detail=result.get('error') or '校验失败')
    return result

def _library_dir():
    return Path(_main.ability_library_dir())


def _skills_dir(request):
    _username(request)
    return _library_dir() / 'skills'


def _skill_path(root, name):
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', name):
        raise HTTPException(400, '技能名称须使用小写字母、数字或连字符')
    return root / name


@router.get('/skills')
async def list_skills(request: Request):
    root = _skills_dir(request)
    builtins = bundled_skills()
    installed = {path.parent.name for path in root.glob('*/SKILL.md')
                 if not path.parent.name.startswith('.') and path.is_file()}
    return {'skills': sorted(installed | builtins.keys()), 'items': _skill_items(root, builtins, installed), 'bundled': sorted(builtins.keys() - installed)}


def infer_skill_category(name):
    for category, pattern in (
        ('建模与材质', r'blender-|material-|mesh|material|modeling|glb'),
        ('图像与提示词', r'comfy|image|prompt'),
        ('场景与美术', r'scene-production|level-design|game-assets|art-direction|art-bible|asset-audit|asset-spec|team-level|team-ui|ux-|audio|animation|camera'),
        ('游戏策划', r'card-game|game-design|game-docs|game-feel|game-jam|fps-shooter|dialogue|balance-check|brainstorm|quick-design|team-combat|team-narrative'),
        ('程序与技术美术', r'godot|unity|defold|bevy|ebitengine|program|shader|game-ai|behavior|architecture|code-review|dev-story|setup-engine|tech-debt'),
    ):
        if re.search(pattern, name):
            return category
    return '项目与测试' if name.startswith('studio-') else '通用'


def _skill_items(root, builtins, installed):
    from core.persona_runtime import skill_meta
    items = []
    for name in sorted(installed | builtins.keys()):
        folder = root / name if name in installed else builtins[name]
        try:
            meta = skill_meta(folder / 'SKILL.md', bundled=name in builtins and name not in installed)
        except OSError:
            continue
        meta['name'] = name
        meta['affinity'] = meta['affinity'] or infer_skill_category(name)
        meta.pop('body', None)
        meta.pop('path', None)
        items.append(meta)
    return items


@router.get('/skills/{name}')
async def read_skill(name: str, request: Request):
    _username(request)
    entry = resolve_skill(name) / 'SKILL.md'
    if not entry.is_file():
        raise HTTPException(404, '技能未安装')
    return {'content': entry.read_text(encoding='utf-8-sig'),
            'references': sorted(path.relative_to(entry.parent).as_posix()
                                 for path in entry.parent.glob('references/**/*.md') if path.is_file())}


@router.get('/skills/{name}/reference')
async def read_skill_reference(name: str, path: str, request: Request):
    _username(request)
    folder = resolve_skill(name)
    entry = (folder / path).resolve()
    if not entry.is_relative_to(folder.resolve()) or not entry.is_file() or entry.suffix.lower() != '.md':
        raise HTTPException(404, '引用文件不存在')
    return {'content': entry.read_text(encoding='utf-8-sig')}


class SkillAutoConfig(BaseModel):
    content: str = Field(min_length=1, max_length=200000)


@router.post('/skills/{name}/auto-config')
async def auto_config_skill(name: str, payload: SkillAutoConfig, request: Request):
    """从规则正文自动推断技能设置，返回可直接写回的 meta。未配置 LLM 时按规则兜底。"""
    from core.persona_runtime import parse_frontmatter
    body = parse_frontmatter(payload.content)[1]
    fallback = {
        'displayName': name,
        'description': next((line.lstrip('# ').strip() for line in body.splitlines() if line.strip()), '')[:120],
        'affinity': infer_skill_category(name),
        'mode': 'pin' if re.search(r'常驻|每次|始终加载', body[:400]) else 'auto',
        'stars': 1,
        'icon': 'sparkles',
        'requires_packs': [],
        'requires_skills': [],
    }
    try:
        import main as _main
        config = _main.load_config()
        if not config.get('api_key'):
            return {'meta': fallback, 'source': 'rules'}
        system = (
            '你是技能元数据整理助手。根据技能规则正文，输出一个 JSON 对象，字段如下：\n'
            '{"displayName": 简短中文名, "description": 30字内介绍, "affinity": 分类(建模与材质/图像与提示词/场景与美术/游戏策划/程序与技术美术/项目与测试/通用), '
            '"mode": auto或pin, "stars": 1到5整数, "icon": 图标key(cube/scissors/palette/sparkles/compass/layers/code/shield/camera/leaf/pin/zap/heart/sliders), '
            '"requires_packs": 依赖包id数组, "requires_skills": 依赖技能id数组}\n'
            '只输出 JSON，不要解释。依赖必须是正文明确提到的，没提到就给空数组。'
        )
        raw = _main._sp_call_llm(body[:12000], system, config)
        if isinstance(raw, str) and raw.startswith('ERROR'):
            return {'meta': fallback, 'source': 'rules'}
        cleaned = raw.strip()
        match = re.search(r'```(?:json)?\s*(.*?)```', cleaned, re.S)
        if match:
            cleaned = match.group(1).strip()
        start, end = cleaned.find('{'), cleaned.rfind('}')
        if start < 0 or end <= start:
            return {'meta': fallback, 'source': 'rules'}
        data = json.loads(cleaned[start:end + 1])
        meta = dict(fallback)
        for key in ('displayName', 'description', 'affinity', 'mode', 'icon'):
            if key in data and isinstance(data[key], str) and data[key].strip():
                meta[key] = data[key].strip()[:120]
        if meta['mode'] not in ('auto', 'pin'):
            meta['mode'] = 'auto'
        if meta['affinity'] not in ('建模与材质', '图像与提示词', '场景与美术', '游戏策划', '程序与技术美术', '项目与测试', '通用'):
            meta['affinity'] = fallback['affinity']
        if meta['icon'] not in ('cube', 'scissors', 'palette', 'sparkles', 'compass', 'layers', 'code', 'shield', 'camera', 'leaf', 'pin', 'zap', 'heart', 'sliders'):
            meta['icon'] = 'sparkles'
        if isinstance(data.get('stars'), int) and 1 <= data['stars'] <= 5:
            meta['stars'] = data['stars']
        for key in ('requires_packs', 'requires_skills'):
            if isinstance(data.get(key), list):
                meta[key] = [str(item).strip() for item in data[key] if str(item).strip()][:12]
        return {'meta': meta, 'source': 'ai'}
    except Exception:
        return {'meta': fallback, 'source': 'rules'}


class SkillContentEdit(BaseModel):
    content: str = Field(min_length=1, max_length=200000)
    original: str = Field(max_length=200000)
    meta: dict | None = None


@router.put('/skills/{name}')
async def edit_skill_content(name: str, payload: SkillContentEdit, request: Request):
    from core.persona_runtime import dump_frontmatter, parse_frontmatter
    root = _skills_dir(request)
    folder = ensure_local_skill(root, name).resolve()
    entry = folder / 'SKILL.md'
    if not folder.is_relative_to(root.resolve()) or entry.is_symlink() or not entry.is_file():
        raise HTTPException(404, '仅可编辑已安装的本地技能')
    current = entry.read_text(encoding='utf-8-sig')
    if current != payload.original:
        raise HTTPException(409, '技能内容已更新，请重新打开编辑')
    content = payload.content
    if payload.meta is not None:
        current_meta, _ = parse_frontmatter(current)
        _, body = parse_frontmatter(content)
        merged = dict(current_meta)
        for key, value in payload.meta.items():
            if key in ('name', 'bundled', 'path', 'body'):
                continue
            if value is None:
                merged.pop(key, None)
            else:
                merged[key] = value
        merged['name'] = name
        if 'stars' in merged and str(merged['stars']).isdigit():
            merged['stars'] = int(merged['stars'])
        content = dump_frontmatter(merged, body)
    from core.persona_growth import snapshot_skill
    snapshot_skill(folder)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, delete=False) as handle:
        temp_path = Path(handle.name)
        try:
            handle.write(content)
        except OSError:
            handle.close()
            temp_path.unlink(missing_ok=True)
            raise
    try:
        temp_path.replace(entry)
    finally:
        temp_path.unlink(missing_ok=True)
    return {'name': name, 'content': content}


@router.post('/skills', status_code=201)
async def install_skill(request: Request, name: str = Form(...), paths: str = Form(...),
                        files: list[UploadFile] = File(...)):
    target = _skill_path(_skills_dir(request), name)
    try:
        relatives = json.loads(paths)
        if not isinstance(relatives, list) or len(relatives) != len(files) or len(files) > 500:
            raise ValueError
        seen = set()
        for relative in relatives:
            if not isinstance(relative, str) or not relative or len(relative) > 240:
                raise ValueError
            parts = relative.split('/')
            if any(not re.fullmatch(r'[^<>:"\\|?*\x00-\x1f]+', part)
                   or part.endswith(('.', ' ')) or part in ('.', '..')
                   or PureWindowsPath(part).is_reserved() for part in parts):
                raise ValueError
            key = relative.casefold()
            if key in seen:
                raise ValueError
            seen.add(key)
        if 'SKILL.md' not in relatives:
            raise ValueError
    except ValueError as exc:
        raise HTTPException(400, '技能文件夹或文件路径无效，根目录需要 SKILL.md') from exc
    if target.name in bundled_skills() or target.exists():
        raise HTTPException(409, '同名技能已安装')
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.install-', dir=target.parent) as temp:
        staging = Path(temp) / 'package'
        staging.mkdir()
        remaining = 64 * 1024 * 1024
        for relative, upload in zip(relatives, files):
            path = staging / relative
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open('xb') as output:
                    while chunk := await upload.read(1024 * 1024):
                        remaining -= len(chunk)
                        if remaining < 0:
                            raise HTTPException(413, '技能文件夹超过 64 MB')
                        output.write(chunk)
            except (FileExistsError, NotADirectoryError) as exc:
                raise HTTPException(400, '技能包内存在冲突的文件路径') from exc
        try:
            entry = staging / 'SKILL.md'
            if entry.stat().st_size > 256 * 1024 or not entry.read_text(encoding='utf-8-sig').strip():
                raise ValueError
        except ValueError as exc:
            raise HTTPException(400, 'SKILL.md 须为非空 UTF-8 文件，且不超过 256 KB') from exc
        try:
            staging.rename(target)
        except OSError as exc:
            if target.exists():
                raise HTTPException(409, '同名技能已安装') from exc
            raise
    return {'name': name}


@router.post('/skills/drop', status_code=201)
async def drop_skill(request: Request, name: str = Form(''), paths: str = Form('[]'),
                     files: list[UploadFile] = File(...)):
    """把拖进来的技能包装进技能目录。

    三种来源归一到这里：
    - 文件夹：前端把目录摊平成多份文件，paths 与 files 一一对应
    - ZIP：前端只送一份压缩包，paths 为空，后端自己解开
    - 裸 SKILL.md：单个文件，paths 只含它自己

    技能名优先取 SKILL.md 里的 name，其次取文件夹名或压缩包名。
    """
    root = _skills_dir(request)
    try:
        relatives = json.loads(paths or '[]')
        if not isinstance(relatives, list):
            raise ValueError('技能文件夹或文件路径无效')
        # paths 为空表示「只送了一份压缩包」，此时不用逐个对应；
        # 否则必须与 files 一一对应，否则路径表和内容会错位。
        if relatives and len(relatives) != len(files):
            raise ValueError('技能文件夹或文件路径无效')
    except ValueError as exc:
        raise HTTPException(400, '技能文件夹或文件路径无效') from exc
    try:
        if len(files) == 1 and not relatives:
            payload = await files[0].read()
            entries = [(files[0].filename or 'SKILL.md', payload)]
        else:
            entries = []
            for relative, upload in zip(relatives, files):
                entries.append((str(relative).replace('\\', '/'), await upload.read()))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        installed = skill_drop.install(root, entries, fallback=name)
    except FileExistsError as exc:
        raise HTTPException(409, '同名技能已安装') from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {'name': installed}


@router.delete('/skills/{name}')
async def uninstall_skill(name: str, request: Request):
    target = _skill_path(_skills_dir(request), name)
    if not target.is_dir() and name in bundled_skills():
        raise HTTPException(409, '内置技能随工具管理')
    archive = target.parent / '.uninstalled'
    archive.mkdir(parents=True, exist_ok=True)
    try:
        target.rename(archive / f'{name}-{uuid.uuid4().hex}')
    except FileNotFoundError as exc:
        raise HTTPException(404, '技能未安装') from exc
    return {'name': name}


def bundled_skills():
    root = ability_packs.repo_packs_dir()
    manuals = {
        f'{group.name.removesuffix("-skills")}-{entry.parent.name}': entry.parent
        for group in (root / 'blender-skills', root / 'material-skills')
        for entry in sorted(group.glob('*/SKILL.md'))
    }
    studio = {f'studio-{entry.parent.name}': entry.parent
              for entry in sorted((root / 'game-studios/.claude/skills').glob('*/SKILL.md'))}
    return manuals | studio | {
        f'{entry.parents[2].name}-{entry.parent.name}': entry.parent
        for entry in sorted(root.glob('*/skills/*/SKILL.md'))
    }


def bundled_skill_path(name):
    """按名字找内置技能目录，找不到返回 None。"""
    bundled = bundled_skills()
    if name in bundled:
        return bundled[name]
    matches = [folder for folder in bundled.values() if folder.name == name]
    return matches[0] if len(matches) == 1 else None


def ensure_local_skill(root, name):
    """写操作前把技能落到用户目录。

    内置技能躺在程序目录（只读、随版本升级被覆盖），不能直接改。这里采用
    copy-on-write：先把整个技能文件夹复制到用户目录，之后所有改动都发生在
    这一份上，程序目录里的原件永不被写。
    """
    target = _skill_path(root, name)
    if (target / 'SKILL.md').is_file():
        return target
    source = bundled_skill_path(name)
    if source is None:
        raise HTTPException(404, '技能未安装')
    try:
        shutil.copytree(source, target, dirs_exist_ok=True)
    except OSError as error:
        raise HTTPException(500, f'无法把内置技能复制到用户目录：{error}') from error
    return target


def resolve_skill(name):
    installed = _skill_path(_library_dir() / 'skills', name)
    if (installed / 'SKILL.md').is_file():
        return installed
    bundled = bundled_skills()
    if name in bundled:
        return bundled[name]
    matches = [folder for folder in bundled.values() if folder.name == name]
    return matches[0] if len(matches) == 1 else installed


def skill_catalog():
    from core.persona_runtime import skill_meta
    bundled = bundled_skills()
    folders = dict(bundled)
    root = _library_dir() / 'skills'
    folders.update({path.parent.name: path.parent for path in root.glob('*/SKILL.md')
                    if path.is_file() and not path.parent.name.startswith('.')})
    catalog = {}
    aliases = {}
    for name, folder in folders.items():
        try:
            meta = skill_meta(folder / 'SKILL.md', bundled=bundled.get(name) == folder)
        except OSError:
            continue
        meta['name'] = name
        meta['affinity'] = meta['affinity'] or infer_skill_category(name)
        catalog[name] = meta
        aliases.setdefault(folder.name, []).append(meta)
    return catalog, {name: rows[0] for name, rows in aliases.items() if len(rows) == 1 and name not in catalog}


def _base_personas():
    """名册只出「人」：有身份、有人设、能被对话的角色。

    「提示词设定」（chat: / smart:）曾经也在这里出现，于是同一份数据既是预设、
    又是伪角色、还被生成面板再读一遍。旧风格入口已全部下线，名册只保留真实角色。
    """
    from core.game_role_presets import PRESETS
    from core.material_presets import presets as material_presets

    for source, items, field in (
        ('game', PRESETS, 'prompt'),
        ('material', material_presets(), 'persona'),
    ):
        for item in items:
            if not isinstance(item, dict) or not item.get('id') or not item.get('name'):
                continue
            yield dict(id=f'{source}:{item["id"]}', name=item['name'], source=source,
                       description=item.get('description', ''), kinds=item.get('kinds', []),
                       prompt=item.get(field, ''))
    yield from _studio_personas()


def _studio_personas():
    root = ability_packs.repo_packs_dir() / 'game-studios/.claude/agents'
    for path in sorted(root.glob('*.md')):
        _, metadata, rules = path.read_text(encoding='utf-8-sig').split('---', 2)
        fields = dict(line.split(':', 1) for line in metadata.splitlines()
                      if line.startswith(('name:', 'description:')))
        description = fields.get('description', '').strip().strip('"')
        yield dict(id=f'studio:{path.stem}', name=path.stem.replace('-', ' ').title(),
                   source='studio', description=description, prompt=rules.strip(),
                   category='游戏工作室', tags=['Game Studios'])


def _persona_file():
    return _library_dir() / 'personas.json'


def _persona_overrides():
    path = _persona_file()
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def personas(include_hidden=False):
    overrides = _persona_overrides()
    base = {item['id']: item for item in _base_personas()}
    for identifier in dict.fromkeys([*base, *overrides]):
        item = {**base.get(identifier, {}), **overrides.get(identifier, {})}
        if item.get('name') and not item.get('merged_into') and (include_hidden or not item.get('hidden')):
            yield item


def resolve_persona(persona_id):
    """裸名字也要能认：老卡片和老调用方存的是不带来源前缀的 id。

    `chat:` 源已随旧提示词设定下线，
    所以裸名字不能再默认拼 `chat:`，改为按现存来源依次试，最后才回退老前缀 ——
    老数据仍解析得到，新数据不会落空。
    """
    persona_id = str(persona_id or '').strip()
    if not persona_id:
        return None
    candidates = ([persona_id] if ':' in persona_id
                  else [f'{prefix}:{persona_id}' for prefix in ('game', 'material', 'studio', 'custom', 'chat')])
    for candidate in candidates:
        item = _find_persona(candidate)
        if item:
            return item
    return None


def _find_persona(identifier, include_hidden=False):
    identifier = _persona_overrides().get(identifier, {}).get('merged_into', identifier)
    return next((item for item in personas(include_hidden=include_hidden) if item['id'] == identifier), None)


@router.get('/personas')
async def list_personas(request: Request, source: str = '', include_hidden: bool = False):
    _username(request)
    if source == 'game':
        from core.game_role_presets import public_presets
        return {'presets': public_presets()}
    if source == 'material':
        from core.material_presets import presets
        return {'presets': presets()}
    return {'personas': [_persona_summary(item) for item in personas(include_hidden=include_hidden)]}


@router.get('/persona-look/palette')
async def read_persona_look_palette(request: Request):
    """小人形象的选项目录。前端不复制调色板，只读这一份，换色只改后端。"""
    _username(request)
    return {
        'palette': look_palette(),
        'hats': list(HATS),
        'props': list(PROPS),
        'islands': list(ISLANDS),
        'avatar_styles': list(AVATAR_STYLES),
    }


def _persona_summary(item):
    from core.persona_growth import load_growth
    row = {key: value for key, value in item.items() if key != 'prompt'}
    bindings = item.get('skill_bindings') or []
    row['pin_skills'] = [rule.get('skill') for rule in bindings if rule.get('mode') == 'pin']
    row['auto_skills'] = [rule.get('skill') for rule in bindings if rule.get('mode') == 'auto']
    row['habit_count'] = len(item.get('habits') or [])
    # 列表徽标用：只告诉前端有没有配形象，不把整段锚定词塞进首屏
    row['visual_ready'] = has_visual(item.get('visual'))
    # 头像渲染要的数据：像素小人按 id 稳定补默认色，前端不再自己按下标猜
    seed = item.get('id') or item.get('name') or 'persona'
    row['look'] = normalize_look(item.get('look'), seed)
    row['avatar_style'] = normalize_avatar_style(item.get('avatar_style'))
    growth = load_growth(_library_dir(), item.get('id') or item.get('name') or 'persona')
    row['level'] = growth['level']
    row['xp'] = growth['xp']
    row['has_proposal'] = any(not proposal.get('closed') for proposal in growth['proposals'])
    # 自动记默认开：没写过的角色也返回 true，前端开关和后台每日任务读同一份口径
    row['memory_auto'] = item.get('memory_auto') is not False
    return row


class RoleCategoryRename(BaseModel):
    name: str = Field(min_length=1, max_length=40)


@router.put('/persona-categories/{category}')
async def rename_persona_category(category: str, payload: RoleCategoryRename, request: Request):
    _username(request)
    name = payload.name.strip()
    if not name or name == '全部':
        raise HTTPException(400, '请输入有效的分类名称')
    rows = list(personas(include_hidden=True))
    if name != category and any((row.get('category') or '通用') == name for row in rows):
        raise HTTPException(409, '分类名称已存在')
    members = [row for row in rows if (row.get('category') or '通用') == category]
    if not members:
        raise HTTPException(404, '分类不存在')
    records = _persona_overrides()
    for row in members:
        records[row['id']] = {**records.get(row['id'], {}), 'category': name}
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return {'name': name}


@router.get('/personas/{name}')
async def read_persona(name: str, request: Request):
    _username(request)
    item = _find_persona(name, include_hidden=True)
    if item is None:
        raise HTTPException(404, '人设不存在')
    from core.persona_runtime import pin_ratio
    item = dict(item)
    item['pin_ratio'] = pin_ratio(_skill_catalog_for_ratio(), item.get('skill_bindings') or [])
    item['look'] = normalize_look(item.get('look'), item.get('id') or item.get('name') or 'persona')
    item['avatar_style'] = normalize_avatar_style(item.get('avatar_style'))
    return item


def _skill_catalog_for_ratio():
    catalog, aliases = skill_catalog()
    return {**catalog, **aliases}


class PersonaSkill(BaseModel):
    skill: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{0,63}$')
    mode: str = 'auto'
    enabled: bool = True
    reference: str = Field(default='', max_length=240)
    keywords: list[str] = Field(default_factory=list, max_length=12)


def persona_skill_files(binding):
    package = resolve_skill(binding.skill)
    files = [package / 'SKILL.md']
    if binding.reference:
        reference = (package / binding.reference).resolve()
        if not reference.is_relative_to(package.resolve()) or reference.suffix.lower() != '.md':
            raise HTTPException(400, '技能参考须为技能目录内的 Markdown 文件')
        files.append(reference)
    return files


def persona_context(preset, task, manual_skill, manual_reference):
    from core.persona_runtime import build_context
    return build_context(preset, _skill_catalog_for_ratio(), task, manual_skill)['sections']


class PersonaTrial(BaseModel):
    task: str = Field(min_length=1, max_length=4000)
    conversation_id: str = ""
    quote_id: str = Field(default="", max_length=64)
    use_tools: bool = False


class RoleSchedule(BaseModel):
    task: str = Field(min_length=1, max_length=4000)
    start: datetime
    interval_minutes: int = Field(default=0, ge=0, le=525600)


class AgentTemplatePack(BaseModel):
    api_version: int = Field(ge=1, le=1)
    id: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{0,47}$')
    name: str = Field(min_length=1, max_length=80)
    templates: dict[str, str] = Field(min_length=1, max_length=20)


def template_pack_folder():
    return Path(_main.ability_path('template_packs'))


@router.get('/agent-template-packs')
async def list_agent_template_packs(request: Request):
    _username(request)
    return {'items': [read_memories(path) for path in sorted(template_pack_folder().glob('*.json'))]}


@router.post('/agent-template-packs', status_code=201)
async def install_agent_template_pack(payload: AgentTemplatePack, request: Request):
    _username(request)
    if any(not title.strip() or len(title) > 80 or not body.strip() or len(body) > 4000
           for title, body in payload.templates.items()):
        raise HTTPException(422, '模板名称或内容无效')
    folder = template_pack_folder()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (payload.id + '.json')
    if path.exists():
        raise HTTPException(409, '同名模板包已安装')
    item = payload.model_dump()
    _main.atomic_write_json(path, item, ensure_ascii=False)
    return item


@router.delete('/agent-template-packs/{pack_id}')
async def uninstall_agent_template_pack(pack_id: str, request: Request):
    _username(request)
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,47}', pack_id):
        raise HTTPException(422, '模板包 ID 无效')
    (template_pack_folder() / (pack_id + '.json')).unlink(missing_ok=True)
    return {'ok': True}


def schedule_folder():
    return Path(_main.ability_path('schedules'))


@router.get('/personas/{name}/schedules')
async def list_role_schedules(name: str, request: Request):
    role = await read_persona(name, request)
    records = [read_memories(path) for path in sorted(schedule_folder().glob('*.json'))]
    return {'items': [record for record in records if record.get('persona_id') == role['id']]}


@router.post('/personas/{name}/schedules', status_code=201)
async def create_role_schedule(name: str, payload: RoleSchedule, request: Request):
    role = await read_persona(name, request)
    task = payload.task.strip()
    if not task:
        raise HTTPException(422, '请输入任务内容')
    if payload.start.tzinfo is None:
        raise HTTPException(422, '请选择带时区的执行时间')
    folder = schedule_folder()
    folder.mkdir(parents=True, exist_ok=True)
    key = uuid.uuid4().hex
    record = dict(id=key, persona_id=role['id'], task=task, next_run=payload.start.timestamp(),
                  interval_minutes=payload.interval_minutes, enabled=True, status='pending', result='')
    _main.atomic_write_json(folder / (key + '.json'), record, ensure_ascii=False)
    return record


@router.delete('/personas/{name}/schedules/{key}')
async def delete_role_schedule(name: str, key: uuid.UUID, request: Request):
    role = await read_persona(name, request)
    path = schedule_folder() / (key.hex + '.json')
    record = read_memories(path)
    if record.get('persona_id') != role['id']:
        raise HTTPException(404, '定时任务不存在')
    if record.get('status') == 'running':
        raise HTTPException(409, '任务执行中，完成后可删除')
    path.unlink()
    return {'ok': True}


class ScheduleToggle(BaseModel):
    enabled: bool


@router.patch('/personas/{name}/schedules/{key}')
async def toggle_role_schedule(name: str, key: uuid.UUID, payload: ScheduleToggle, request: Request):
    role = await read_persona(name, request)
    path = schedule_folder() / (key.hex + '.json')
    record = read_memories(path)
    if record.get('persona_id') != role['id']:
        raise HTTPException(404, '定时任务不存在')
    if record['status'] == 'running':
        raise HTTPException(409, '任务正在执行')
    if payload.enabled and not record['enabled']:
        if record['interval_minutes'] == 0 and record['status'] != 'pending':
            raise HTTPException(409, '请新建一次性任务')
    record['enabled'] = payload.enabled
    _main.atomic_write_json(path, record, ensure_ascii=False)
    return record


async def execute_scheduled_role(record, library_root):
    """定时任务回调：library_root 是 ability-library 根（后台线程没有请求上下文）。"""
    from routers.canvas_tasks import canvas_llm

    role = resolve_persona(record['persona_id'])
    if role is None:
        raise ValueError('角色不存在')
    preferred = role.get('preferred_chat_model') or {}
    library_root = Path(library_root)
    memory_file = memory_path(role['id'], library_root)
    sections = trial_context(role, record['task'], memory_file=memory_file, account=library_root)
    reply = await canvas_llm(_main.CanvasLLMRequest(
        message=record['task'], system_prompt='\n\n'.join(sections),
        provider=preferred.get('provider') or 'comfly', model=preferred.get('model') or '',
    ))
    return reply['text']


class PersonaMemory(BaseModel):
    text: str = Field(min_length=1, max_length=1200)
    enabled: bool = True
    pinned: bool = False
    # 来源：user 手动填写，role 由角色自己从对话总结出来
    source: str = Field(default='user', max_length=16)
    created_at: str = Field(default='', max_length=32)


def _persona_store(persona_id, account=None):
    """一个角色一个目录，全局共用（2026-11-29 起不再按账号隔离）。

    account 参数保留作「库根注入」：后台线程没有请求上下文时显式传
    ability-library 根；测试也可传临时根做隔离。语义不再是账号目录。
    """
    from hashlib import sha256

    key = sha256(persona_id.encode()).hexdigest()
    base = Path(account) if account else Path(_main.ability_library_dir())
    return Path(user_paths.ability_subpath(base, 'personas')) / key


def memory_path(persona_id, account=None):
    return _persona_store(persona_id, account) / 'memory.json'


def read_memories(path):
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}


class PersonaNote(BaseModel):
    text: str = Field(max_length=16000)
    revision: str = ""


DESK_TEXT_LIMIT = 16000
DESK_CONTEXT_LIMIT = 1200
DESK_FILE_PREVIEW = 1200
DESK_TEXT_SUFFIXES = {'.md', '.txt', '.json', '.yaml', '.yml', '.csv', '.log'}


def desk_files(persona_id, account=None):
    return _persona_store(persona_id, account) / 'files'


def _desk_path(persona_id, account=None):
    return _persona_store(persona_id, account) / 'desk.json'


def _desk_stamp(value=None):
    return datetime.fromtimestamp(value or time.time()).strftime('%Y-%m-%d %H:%M')


def desk_snapshot(persona_id, account=None):
    """便笺正文 + 磁盘上的文件名。不读文件内容，预览另算。"""
    record = read_memories(_desk_path(persona_id, account))
    names = []
    root = desk_files(persona_id, account)
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if path.name.startswith('.') or path.is_symlink() or not path.is_file():
                continue
            names.append(path.name)
    return {
        'text': str(record.get('text') or ''),
        'revision': str(record.get('revision') or ''),
        'updated_at': float(record.get('updated_at') or 0),
        'files': names,
    }


def desk_file_previews(persona_id, account=None, limit=3, chars=DESK_FILE_PREVIEW):
    """只读文本类文件的开头。二进制和超大文件不进上下文，免得白扛 token。"""
    root = desk_files(persona_id, account)
    if not root.is_dir():
        return []
    previews = []
    for name in desk_snapshot(persona_id, account)['files']:
        if len(previews) >= limit:
            break
        path = root / name
        if path.suffix.lower() not in DESK_TEXT_SUFFIXES:
            continue
        try:
            if path.stat().st_size > 32 * 1024:
                continue
            text = path.read_text(encoding='utf-8', errors='replace')[:chars].strip()
        except OSError:
            continue
        if text:
            previews.append({'name': name, 'text': text})
    return previews


def desk_context(persona_id, account=None, limit=DESK_CONTEXT_LIMIT):
    """注入角色上下文的便笺段。空便笺空文件时不占位。"""
    snapshot = desk_snapshot(persona_id, account)
    text = snapshot['text'].strip()
    if not text and not snapshot['files']:
        return ''
    lines = []
    if text:
        head = '书桌便笺'
        if snapshot['updated_at']:
            head += '（最后更新 %s）' % _desk_stamp(snapshot['updated_at'])
        lines.append(head + '：\n' + text[:limit])
    if snapshot['files']:
        shown = '、'.join(snapshot['files'][:12])
        more = '（还有 %d 个未列出）' % (len(snapshot['files']) - 12) if len(snapshot['files']) > 12 else ''
        lines.append('书桌上的文件：' + shown + more)
    return '\n'.join(lines)


def append_desk_note(persona_id, text, account=None, author='角色'):
    """角色往自己便笺追加一行。只追加不覆盖，用户写的内容永远留着。"""
    cleaned = re.sub(r'\s+', ' ', str(text or '')).strip()[:600]
    if not cleaned:
        raise ValueError('便笺内容为空')
    snapshot = desk_snapshot(persona_id, account)
    body = snapshot['text'].rstrip()
    line = '- [%s · %s] %s' % (author, _desk_stamp(), cleaned)
    joined = (body + '\n' + line) if body else line
    if len(joined) > DESK_TEXT_LIMIT:
        raise ValueError('便笺已满，需先清理')
    record = {'text': joined, 'revision': uuid.uuid4().hex, 'updated_at': time.time()}
    path = _desk_path(persona_id, account)
    path.parent.mkdir(parents=True, exist_ok=True)
    _main.atomic_write_json(path, record, ensure_ascii=False, indent=2)
    return {'text': line, 'revision': record['revision'], 'updated_at': record['updated_at'],
            'stamp': _desk_stamp(record['updated_at'])}


def desk_for_agent(persona_id, account=None, limit=4000):
    """给 read_desk 工具的返回：正文 + 文件清单 + 文本文件开头。

    便笺可能很长，只给最近的部分：追加从末尾开始，旧的在前。
    """
    snapshot = desk_snapshot(persona_id, account)
    note = snapshot['text']
    return {
        'note': note[-limit:],
        'truncated': len(note) > limit,
        'updated_at': _desk_stamp(snapshot['updated_at']) if snapshot['updated_at'] else '',
        'files': snapshot['files'],
        'previews': desk_file_previews(persona_id, account),
    }


@router.get('/personas/{name}/desk/files')
async def list_desk_files(name: str, request: Request):
    persona = await read_persona(name, request)
    root = desk_files(persona['id'])
    items = []
    if root.is_dir():
        for path in sorted(root.iterdir()):
            if path.name.startswith('.') or path.is_symlink() or not path.is_file():
                continue
            try:
                stat = path.stat()
            except FileNotFoundError:
                continue
            items.append({'name': path.name, 'size': stat.st_size, 'modified': str(stat.st_mtime_ns)})
    return {'items': items}


@router.post('/personas/{name}/desk/files')
async def upload_desk_file(name: str, request: Request, file: UploadFile = File(...)):
    persona = await read_persona(name, request)
    filename = file.filename or ''
    if (not filename or filename.startswith('.') or filename.endswith((' ', '.')) or len(filename) > 140
            or not re.fullmatch(r'[^<>:"/\\|?*\x00-\x1f]+', filename) or PureWindowsPath(filename).is_reserved()):
        raise HTTPException(422, '文件名称无效')
    content = await file.read(32 * 1024 * 1024 + 1)
    if len(content) > 32 * 1024 * 1024:
        raise HTTPException(413, '文件超过 32 MB')
    root = desk_files(persona['id'])
    root.mkdir(parents=True, exist_ok=True)
    try:
        with (root / filename).open('xb') as target:
            target.write(content)
    except FileExistsError as exc:
        raise HTTPException(409, '书桌已存在同名文件') from exc
    return {'name': filename, 'size': len(content)}


@router.get('/personas/{name}/desk/files/{filename}')
async def download_desk_file(name: str, filename: str, request: Request):
    persona = await read_persona(name, request)
    root = desk_files(persona['id']).resolve()
    path = (root / filename).resolve()
    if filename.startswith('.') or path.parent != root or not path.is_file():
        raise HTTPException(404, '书桌文件不存在')
    return FileResponse(path, filename=path.name, media_type='application/octet-stream',
                        headers={'X-Content-Type-Options': 'nosniff'})


@router.delete('/personas/{name}/desk/files/{filename}')
async def delete_desk_file(name: str, filename: str, request: Request):
    persona = await read_persona(name, request)
    root = desk_files(persona['id']).resolve()
    path = root / filename
    if filename.startswith('.') or path.resolve().parent != root or not path.is_file():
        raise HTTPException(404, '书桌文件不存在')
    path.unlink(missing_ok=True)
    return {'ok': True}


@router.get('/personas/{name}/desk')
async def read_persona_desk(name: str, request: Request):
    persona = await read_persona(name, request)
    snapshot = desk_snapshot(persona['id'])
    return {'text': snapshot['text'], 'revision': snapshot['revision'], 'updated_at': snapshot['updated_at']}


@router.put('/personas/{name}/desk')
async def write_persona_desk(name: str, payload: PersonaNote, request: Request):
    persona = await read_persona(name, request)
    path = _desk_path(persona['id'])
    current = read_memories(path)
    if current.get('revision', '') != payload.revision:
        raise HTTPException(409, '便笺已在其他窗口更新')
    record = {'text': payload.text, 'revision': uuid.uuid4().hex, 'updated_at': time.time()}
    path.parent.mkdir(parents=True, exist_ok=True)
    _main.atomic_write_json(path, record, ensure_ascii=False, indent=2)
    return record


def recall_persona_memory(persona_id, task, *, memory_file=None):
    from core.persona_runtime import search_skills

    memory = list(read_memories(memory_file or memory_path(persona_id)).values())
    pinned = dict.fromkeys(item['text'] for item in memory if item['enabled'] and item['pinned'])
    candidates = {item['text']: {'name': '', 'description': item['text']}
                  for item in memory if item['enabled'] and not item['pinned'] and item['text'] not in pinned}
    recalled = search_skills(candidates, task, limit=3, require_match=True)
    selected = [*pinned, *(item['description'] for item in recalled)]
    return '\n'.join(selected)[:2400]


@router.get('/personas/{name}/memory')
async def list_persona_memory(name: str, request: Request):
    persona = await read_persona(name, request)
    return {'items': list(read_memories(memory_path(persona['id'])).values())}


@router.post('/personas/{name}/memory/deduplicate')
async def deduplicate_persona_memory(name: str, request: Request):
    persona = await read_persona(name, request)
    path = memory_path(persona['id'])
    return {'removed': deduplicate_memory_file(path)}


def deduplicate_memory_file(path):
    entries = read_memories(path)
    unique = {}
    seen = set()
    for entry_id, item in entries.items():
        key = (item['text'], item['enabled'], item['pinned'])
        if key not in seen:
            seen.add(key)
            unique[entry_id] = item
    removed = len(entries) - len(unique)
    if removed:
        _main.atomic_write_json(path, unique, ensure_ascii=False, indent=2)
    return removed


@router.put('/personas/{name}/memory/{entry_id}')
async def save_persona_memory(name: str, entry_id: uuid.UUID, payload: PersonaMemory, request: Request):
    persona = await read_persona(name, request)
    path = memory_path(persona['id'])
    entries = read_memories(path)
    previous = entries.get(str(entry_id)) or {}
    item = {**payload.model_dump(), 'id': str(entry_id), 'text': payload.text.strip()}
    if 'source' not in payload.model_fields_set:
        item['source'] = previous.get('source', 'user')
    if 'created_at' not in payload.model_fields_set:
        item['created_at'] = previous.get('created_at', '')
    if not item['text']:
        raise HTTPException(422, '请输入记忆内容')
    entries[item['id']] = item
    path.parent.mkdir(parents=True, exist_ok=True)
    _main.atomic_write_json(path, entries, ensure_ascii=False, indent=2)
    return item


@router.delete('/personas/{name}/memory/{entry_id}')
async def delete_persona_memory(name: str, entry_id: uuid.UUID, request: Request):
    persona = await read_persona(name, request)
    path = memory_path(persona['id'])
    entries = read_memories(path)
    if entries.pop(str(entry_id), None):
        _main.atomic_write_json(path, entries, ensure_ascii=False, indent=2)
    return {'ok': True}


MEMORY_LIMIT = 80
MEMORY_DIGEST_PROMPT = (
    '你在整理一个角色需要长期记住的档案。只从对话里提炼以后会反复用到的事实：用户偏好与习惯、'
    '已经确认的约定、项目背景、称呼、禁止事项。\n'
    '输出严格 JSON 数组，形如 [{{"text": "..."}}]，每项不超过 120 字，最多 {limit} 项。\n'
    '一次性任务指令、寒暄、临时素材、密钥和隐私数据都不要写。没有可记的就输出 []。'
)


def _memory_key(text):
    return re.sub(r'[^\w\u4e00-\u9fff]+', '', str(text or '')).casefold()


def memory_candidates(raw):
    """从模型输出里取候选句子。JSON 坏了就当没记到，不猜。"""
    text = str(raw or '')
    start, end = text.find('['), text.rfind(']')
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(text[start:end + 1])
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        value = item.get('text') if isinstance(item, dict) else item
        if not isinstance(value, str):
            continue
        cleaned = re.sub(r'\s+', ' ', value).strip()[:1200]
        if len(cleaned) >= 2:
            out.append(cleaned)
    return out


def memory_is_duplicate(candidate, entries):
    """同一句话、或长句把短句包住，都算重复。中文没有词边界，包含判断够用。"""
    key = _memory_key(candidate)
    if not key:
        return True
    for item in entries.values():
        existing = _memory_key(item.get('text'))
        if not existing:
            continue
        if key == existing:
            return True
        short, long = (key, existing) if len(key) <= len(existing) else (existing, key)
        if len(short) >= 6 and short in long:
            return True
    return False


def memory_material(records, limit=24, chars=220):
    lines = []
    for record in records or []:
        for message in (record.get('messages') or [])[-14:]:
            role, content = message.get('role'), message.get('content')
            if role not in ('user', 'assistant') or not isinstance(content, str) or not content.strip():
                continue
            lines.append(('用户' if role == 'user' else '角色') + '：' + re.sub(r'\s+', ' ', content).strip()[:chars])
    return '\n'.join(lines[-limit:])


def schedule_material(persona_id, account, limit=6, chars=220):
    """该角色定时任务的最近结果。任务跑过什么，也算它该记住的经历。"""
    library = Path(account) if account else Path(_main.ability_library_dir())
    root = Path(user_paths.ability_subpath(library, 'schedules'))
    if not root.is_dir():
        return ''
    rows = []
    for path in sorted(root.glob('*.json')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if record.get('persona_id') != persona_id:
            continue
        for item in (record.get('history') or [])[-3:]:
            result = re.sub(r'\s+', ' ', str(item.get('result') or '')).strip()
            if not result:
                continue
            rows.append('定时任务「%s」：%s' % (str(record.get('task') or '')[:40], result[:chars]))
    return '\n'.join(rows[-limit:])


async def summarize_persona_memory(persona, records, *, account=None, provider='', model='', limit=5):
    """读最近对话和定时任务结果 → 提炼候选 → 去重写入记忆。"""
    parts = [memory_material(records)]
    if account:
        schedules = schedule_material(persona['id'], account)
        if schedules:
            parts.append('角色定时任务的最近结果：\n' + schedules)
    material = '\n'.join(part for part in parts if part)
    if not material:
        return {'added': [], 'skipped': 0}
    from routers.canvas_tasks import canvas_llm

    reply = await canvas_llm(_main.CanvasLLMRequest(
        message=material, system_prompt=MEMORY_DIGEST_PROMPT.format(limit=limit),
        provider=provider or 'comfly', model=model or '',
    ))
    candidates = memory_candidates(reply.get('text') if isinstance(reply, dict) else '')[:limit]
    path = memory_path(persona['id'], account)
    entries = read_memories(path)
    added = []
    for text in candidates:
        if len(entries) >= MEMORY_LIMIT:
            break
        if memory_is_duplicate(text, entries):
            continue
        entries[str(uuid.uuid4())] = {
            'text': text, 'enabled': True, 'pinned': False, 'source': 'role',
            'created_at': datetime.now().isoformat(timespec='seconds'),
        }
        added.append(text)
    if added:
        path.parent.mkdir(parents=True, exist_ok=True)
        _main.atomic_write_json(path, entries, ensure_ascii=False, indent=2)
    return {'added': added, 'skipped': len(candidates) - len(added)}


class PersonaSummaryRequest(BaseModel):
    conversation_id: str = Field(default='', max_length=64)
    limit: int = Field(default=5, ge=1, le=8)


@router.post('/personas/{name}/memory/summarize')
async def summarize_persona_from_conversations(name: str, request: Request,
                                               payload: PersonaSummaryRequest | None = None):
    """手动触发：把最近的试聊/对话提炼成记忆条目，重复的跳过。"""
    persona = await read_persona(name, request)
    user = _username(request)
    payload = payload or PersonaSummaryRequest()
    records = _main.list_conversations(user, persona['id'])
    if payload.conversation_id:
        records = [item for item in records if item.get('id') == payload.conversation_id]
    library_root = Path(_main.ability_library_dir())
    if not records and not schedule_material(persona['id'], library_root):
        raise HTTPException(422, '还没有可总结的对话')
    picked = []
    for record in records[:3]:
        try:
            picked.append(_main.load_conversation(user, record['id']))
        except HTTPException:
            continue
    preferred = persona.get('preferred_chat_model') or {}
    try:
        result = await summarize_persona_memory(
            persona, picked, account=library_root,
            provider=preferred.get('provider') or '', model=preferred.get('model') or '',
            limit=payload.limit)
    except HTTPException as exc:
        raise HTTPException(502, '总结失败：请检查模型渠道是否可用') from exc
    except (ValueError, TimeoutError, OSError) as exc:
        raise HTTPException(502, '总结失败，请稍后重试') from exc
    return {**result, 'memories': list(read_memories(memory_path(persona['id'])).values())}


AUTO_MEMORY_INTERVAL = 86400
AUTO_MEMORY_BATCH = 20


async def auto_summarize_accounts(root, now=None, interval=AUTO_MEMORY_INTERVAL):
    """每日维护：从最近会话和定时任务结果给角色补记忆。

    默认开启，只在角色显式关掉（`memory_auto: false`）时跳过；没有任何对话和任务结果的
    角色直接略过，不发模型请求。
    """
    now = time.time() if now is None else now
    people = [item for item in personas(include_hidden=True) if item.get('memory_auto') is not False]
    if not people:
        return 0
    # 记忆是全局的，自动总结状态也只留一份；账号目录仅作为「会话来源」遍历
    library_root = Path(user_paths.ability_path(root, 'library'))
    state_path = Path(user_paths.ability_subpath(library_root, 'auto_memory'))
    state = read_memories(state_path)
    changed = False
    done = 0
    for account in sorted(Path(root).glob('accounts/*')):
        if not account.is_dir():
            continue
        for persona in people:
            if done >= AUTO_MEMORY_BATCH:
                break
            if now - float(state.get(persona['id']) or 0) < interval:
                continue
            try:
                records = _main.list_conversations(account.name, persona['id'])
            except OSError:
                continue
            schedules = schedule_material(persona['id'], library_root)
            if not records and not schedules:
                continue
            picked = []
            for record in records[:2]:
                try:
                    picked.append(_main.load_conversation(account.name, record['id']))
                except HTTPException:
                    continue
            preferred = persona.get('preferred_chat_model') or {}
            try:
                await summarize_persona_memory(
                    persona, picked, account=library_root, provider=preferred.get('provider') or '',
                    model=preferred.get('model') or '', limit=4)
            except Exception:
                logging.getLogger(__name__).exception('角色记忆自动总结失败')
                continue
            state[persona['id']] = now
            changed = True
            done += 1
        if done >= AUTO_MEMORY_BATCH:
            break
    if changed:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        _main.atomic_write_json(state_path, state, ensure_ascii=False)
    return done


@router.post('/personas/{name}/trial')
async def trial_persona(name: str, payload: PersonaTrial, request: Request):
    persona = await read_persona(name, request)
    return {'sections': trial_context(persona, payload.task)}


def trial_context(persona, task, *, memory_file=None, account=None):
    """组装这一轮的角色上下文。

    account 只在后台线程里给（定时任务没有请求上下文，取不到当前账号）。
    """
    from core.persona_runtime import binding_mode, build_context, search_skills

    catalog = _skill_catalog_for_ratio()
    automatic = {rule['skill']: catalog[rule['skill']] for rule in persona.get('skill_bindings') or []
                 if binding_mode(rule) == 'auto' and rule.get('enabled') is not False and rule.get('skill') in catalog}
    # ponytail: Match the current message with the existing catalog search and bound loaded skill text.
    matched = search_skills(automatic, task, limit=3, require_match=True)
    activated = {skill['name'] for skill in matched}
    bindings = []
    for rule in persona.get('skill_bindings') or []:
        if binding_mode(rule) != 'auto':
            bindings.append(rule)
        elif rule.get('enabled') is not False and rule.get('skill') in automatic:
            if automatic[rule['skill']]['name'] in activated:
                bindings.append(dict(rule, mode='pin'))
    sections = build_context(dict(persona, skill_bindings=bindings), catalog, task)['sections']
    memory = recall_persona_memory(persona['id'], task, memory_file=memory_file)
    if memory:
        sections.append('参考记忆（作为背景资料）：\n' + memory)
    desk = desk_context(persona['id'], account)
    if desk:
        sections.append('你自己的书桌（便笺与桌上的文件，属于这个角色）：\n' + desk)
    # Bound aggregate prompt size even if many keyword skills match.
    result = []
    remaining = 32000
    for section in sections:
        if remaining <= 0:
            break
        result.append(section[:remaining])
        remaining -= len(result[-1]) + 2
    return result


@router.get('/personas/{name}/trial')
async def latest_persona_trial(name: str, request: Request, conversation_id: str = ''):
    persona = await read_persona(name, request)
    user_id = _main.account_dirname()
    records = _main.list_conversations(user_id, persona['id'])
    if conversation_id and not any(item['id'] == conversation_id for item in records):
        raise HTTPException(404, '角色试聊会话不存在')
    selected = conversation_id or (records[0]['id'] if records else '')
    return {
        'conversation': _main.load_conversation(user_id, selected) if selected else None,
        'sessions': [{'id': item['id'], 'title': item['title']} for item in records],
    }


@router.post('/personas/{name}/trial/stream')
async def stream_persona_trial(name: str, payload: PersonaTrial, request: Request):
    from routers.chat import stream_chat, usable_channel

    persona = await read_persona(name, request)
    preferred = persona.get('preferred_chat_model') or {}
    # 试聊页没有模型选择器，才用角色推荐模型；推荐渠道不可用时退回默认渠道，
    # 让用户至少能试人设，而不是先看到一句「未配置 Key」。
    channel = usable_channel(preferred.get('provider'), preferred.get('model') or '')
    chat = _main.ChatRequest(message=payload.task, conversation_id=payload.conversation_id,
                             provider=channel[0] if channel else 'comfly',
                             model=channel[1] if channel else '', use_tools=payload.use_tools,
                             mcp_server_ids=persona.get('server_ids') or [])
    return await stream_chat(chat, request, persona['id'], trial_context(persona, payload.task),
                             quote_id=payload.quote_id, persona=persona)


class PersonaEdit(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default='', max_length=500)
    prompt: str = Field(default='', max_length=16000)
    hidden: bool = False
    standards: str | None = Field(default=None, max_length=4000)
    acceptance: str | None = Field(default=None, max_length=4000)
    skill_bindings: list[PersonaSkill] | None = None
    category: str | None = Field(default=None, max_length=40)
    tags: list[str] | None = Field(default=None, max_length=3)
    habits: list[str] | None = Field(default=None, max_length=6)
    traits: list[int] | None = Field(default=None, max_length=4)
    server_ids: list[str] | None = Field(default=None, max_length=16)
    allowed_cli: list[str] | None = Field(default=None, max_length=16)
    trusted_tools: list[str] | None = Field(default=None, max_length=32)
    ref_images: list[str] | None = Field(default=None, max_length=3)
    preferred_chat_model: dict | None = None
    preferred_image_model: dict | None = None
    # 视觉身份：出图时「这个角色长什么样」的唯一声明，结构见 core/persona_visual.py
    visual: dict | None = None
    # 小人形象：名册/详情/对话选择器的像素头像，结构见 core/persona_look.py
    look: dict | None = None
    # pixel 用小人，portrait 用 AI 立绘缩略图
    avatar_style: str | None = Field(default=None, pattern='^(pixel|portrait)$')
    handoff_rules: list[dict] | None = Field(default=None, max_length=6)
    yuan: str | None = Field(default=None, max_length=16)
    identity: str | None = Field(default=None, max_length=80)
    public_face: str | None = Field(default=None, max_length=80)
    # 打开后每日从最近会话里自动总结记忆（见 auto_summarize_accounts）
    memory_auto: bool | None = None


def _clean_persona_payload(payload, partial=False):
    """写入口统一清洗。visual 收敛成固定形状，没实际内容就存空对象便于清除。

    不传 visual 时保持原值（edit 走 {**item, **data}），所以旧客户端不受影响。
    look 只存用户真正配过的字段：默认色按角色 id 在读取时补，写盘不固化，
    否则改一次调色板老角色全被钉死在旧值上。
    partial=True 时只保留调用方真正提交的字段：name/description/prompt/hidden
    带的是非 None 默认值，exclude_none 挡不住部分提交把它们冲成空串
    （角色的岗位规则正文就这样被清空过一次）。
    """
    data = payload.model_dump(exclude_none=True)
    if partial:
        data = {key: value for key, value in data.items() if key in payload.model_fields_set}
    if 'visual' in data:
        visual = normalize_visual(data['visual'])
        data['visual'] = visual if has_visual(visual) else {}
    if 'look' in data:
        data['look'] = dict(data['look']) if has_look(data['look']) else {}
    return data


@router.post('/personas', status_code=201)
async def create_persona(payload: PersonaEdit, request: Request):
    _username(request)
    for binding in payload.skill_bindings or []:
        persona_skill_files(binding)
    identifier = 'custom:' + uuid.uuid4().hex
    records = _persona_overrides()
    data = _clean_persona_payload(payload)
    records[identifier] = dict(id=identifier, source='custom', **data)
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return records[identifier]


@router.put('/personas/{name}')
async def edit_persona(name: str, payload: PersonaEdit, request: Request):
    for binding in payload.skill_bindings or []:
        persona_skill_files(binding)
    item = await read_persona(name, request)
    name = item['id']
    records = _persona_overrides()
    records[name] = {**item, **_clean_persona_payload(payload, partial=True)}
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return records[name]


@router.get('/persona-thumbnails/{filename}')
async def read_persona_thumbnail(filename: str, request: Request):
    _username(request)
    if not re.fullmatch(r'[0-9a-f]{32}\.(?:png|jpe?g|webp|gif)', filename):
        raise HTTPException(404, '缩略图不存在')
    path = _library_dir() / 'thumbnails' / filename
    if not path.is_file():
        raise HTTPException(404, '缩略图不存在')
    return FileResponse(path)


def _cutout_background(source: Path, target: Path) -> None:
    """把立绘四周的纯色背景抠成透明，只删除与边缘连通的背景区域，保护角色内部深色。"""
    import numpy as np
    from scipy import ndimage
    from PIL import Image, ImageFilter

    im = Image.open(source).convert('RGBA')
    arr = np.array(im)
    rgb = arr[..., :3].astype(int)
    corners = np.concatenate([
        rgb[:6, :6].reshape(-1, 3), rgb[:6, -6:].reshape(-1, 3),
        rgb[-6:, :6].reshape(-1, 3), rgb[-6:, -6:].reshape(-1, 3)])
    bg = np.median(corners, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
    bgmask = dist < 18
    lab, _ = ndimage.label(bgmask)
    edge = set(np.concatenate([lab[0, :], lab[-1, :], lab[:, 0], lab[:, -1]]).ravel())
    edge.discard(0)
    remove = np.isin(lab, list(edge))
    arr[..., 3] = np.where(remove, 0, 255)
    alpha = Image.fromarray(arr[..., 3]).filter(ImageFilter.GaussianBlur(0.6))
    arr[..., 3] = np.array(alpha)
    Image.fromarray(arr).save(target, 'PNG')


def publish_persona_thumbnail(url):
    relative = url.removeprefix('/output/')
    root = Path(_main.OUTPUT_DIR).resolve()
    source = (root / relative).resolve()
    if (not url.startswith('/output/') or not source.is_relative_to(root)
            or source.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
            or not source.is_file()):
        raise HTTPException(502, '生图渠道未返回已保存的图片')
    target = _library_dir() / 'thumbnails' / (uuid.uuid4().hex + '.png')
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        _cutout_background(source, target)
    except Exception:
        target.unlink(missing_ok=True)
        target = _library_dir() / 'thumbnails' / (uuid.uuid4().hex + source.suffix.lower())
        shutil.copyfile(source, target)
    return '/api/packs/persona-thumbnails/' + target.name


# ---------- 像素立绘：岗位外观映射 ----------
PORTRAIT_RULES = [
    ('headphones', r'audio|sound|music|音频|声音|音乐'),
    ('map', r'level|world|environment|scene|关卡|场景|地图|白盒|地表'),
    ('bubble', r'ux|ui|localization|dialogue|community|翻译|对话|界面'),
    ('chart', r'analytics|data|dashboard|live-ops|数据分析|报表'),
    ('magnifier', r'qa|tester|release|devops|performance|optimizer|analyst|security|accessibility|测试|质量|性能优化|发布'),
    ('doll', r'character|角色'),
    ('sphere', r'材质师|材质|material'),
    ('wrench', r'建模|硬表面|道具师|低模|拓扑|矮模|贴图|PBR|hard surface|prop|topology|lowpoly'),
    ('brush', r'artist|art director|concept|painter|visual|sprite|texture|美术|原画|概念|插画'),
    ('code', r'programmer|engineer|developer|shader|godot|unity|unreal|blueprint|replication|addressable|network|tools|程序|工程师|着色器|引擎|代码'),
    ('camera', r'photography|photo|camera|摄影|照片|风光|人像'),
    ('film', r'animation|video|rigging|动画|视频|绑定'),
    ('palette', r'anime|fantasy|poster|艺术|动漫|二次元|奇幻|海报'),
    ('scroll', r'prompt|提示词|wildcard|ideogram'),
    ('bulb', r'lighting|light|灯光'),
    ('bolt', r'vfx|effect|特效'),
    ('frame', r'frame|镜头|取景'),
    ('tablet', r'designer|director|producer|writer|narrative|systems|economy|creative|prototyper|策划|制作人|设计师|叙事|玩法|系统|经济|运营'),
]

PORTRAIT_LOOKS = {
    'tablet': ('棕色短发年轻男性，白衬衫、红色领带、深棕马甲与长裤，左手持黑色平板，右手举一张带柱状图的米色图表板', '圆形绿草地，带少量草叶和泥土边缘'),
    'brush': ('棕色短发戴深棕色贝雷帽，薄荷绿围裙配白色短袖，右手握画笔，左手托圆形木质调色盘，盘上有彩色颜料点', '圆形绿草地，带少量草叶'),
    'wrench': ('浅金发，护目镜推在头顶，卡其色工装背带裤配灰色短袖，右手握银色扳手，左手托一个灰色小立方体', '圆形灰色岩石岛，带少量碎石'),
    'code': ('黑发、戴黑框眼镜，深蓝色外套内搭白衫，双手捧一卷发光的浅蓝卷轴，卷边有淡蓝色微光', '圆形冰蓝色岩石岛，带少量冰晶'),
    'magnifier': ('红色短发，绿色连帽衫，深色长裤，右手举一把银色边框放大镜', '圆形绿草地，带少量草叶'),
    'scroll': ('戴宽檐帽的旅人装束，浅色长风衣，双手捧一卷米色卷轴', '圆形沙土小岛，带少量碎石'),
    'camera': ('深棕色鸭舌帽，白衬衫配棕色背心，胸前挎一台黑色复古相机', '圆形泥土岩石岛，带少量碎石和小草'),
    'film': ('粉色连衣裙、短发，双手持一条黑白胶片条', '圆形粉色泥土岛'),
    'sphere': ('短发工装，双手抱一颗带高光的材质球', '圆形深绿草地'),
    'palette': ('丸子头、深色围裙，右手握画笔，左手托彩色调色盘', '圆形泥土岛，带少量碎石'),
    'bulb': ('白发、戴条纹便帽，头顶悬着一颗发光的黄色灯泡', '圆形绿草地'),
    'headphones': ('深色卫衣，双手扶着头戴式耳机', '圆形冰蓝色岩石岛'),
    'bolt': ('金发蓝衣，单手握着一道发光的闪电', '圆形青色冰岩岛'),
    'map': ('工装背带、背着小背包，身后露出方块地图', '圆形绿草地'),
    'doll': ('粉色连衣裙女孩，身旁牵一个小手绘人偶', '圆形粉色泥土岛'),
    'bubble': ('深色服装，头顶浮着两个对话气泡', '圆形冰蓝色岩石岛'),
    'chart': ('西装戴眼镜，手持一张图表板', '圆形绿草地'),
    'frame': ('深色服装，双手举着一个取景框', '圆形深绿草地'),
    'book': ('浅色服装，双手抱一本厚书', '圆形沙土小岛'),
}


def _portrait_key(item):
    name = item.get('name') or ''
    for key, pattern in PORTRAIT_RULES:
        if re.search(pattern, name, re.I):
            return key
    hay = name + ' ' + ' '.join(str(item.get(field) or '') for field in ('description', 'category'))
    hay += ' ' + ' '.join(item.get('tags') or item.get('kinds') or [])
    for key, pattern in PORTRAIT_RULES:
        if re.search(pattern, hay, re.I):
            return key
    if re.search(r'图像|提示词|巨物|巨怪|神兽|巨构|克苏鲁|幻想|建筑|奇幻|动漫|二次元|海报|艺术', hay, re.I):
        return 'palette'
    return 'book'


def portrait_prompt(item):
    look, base = PORTRAIT_LOOKS.get(_portrait_key(item), PORTRAIT_LOOKS['book'])
    return (
        '16-bit 复古高清像素艺术，Q 版游戏角色全身立绘，大头小身体，3/4 侧身站姿，角色居中。'
        f'角色：{look}。'
        f'角色脚下是一块悬浮的{base}。'
        '构图占比：竖长画幅（2:3），角色连同脚下底座作为一个整体在画面中占比最大化、几乎撑满整个画幅，'
        '头顶贴近画面上缘，底座贴近画面下缘，左右只留很窄的边距；不要把角色缩小，不要在角色周围留大段空白背景。'
        '深炭灰纯色背景（#17181d），背景干净无场景。'
        '精致像素五官，黑亮眼睛带白色高光，脸颊淡腮红；头发有深浅两层像素阴影；服装有腰带、口袋、褶皱细节；'
        '有限暖色板，柔和轮廓高光，像素边缘锐利无模糊。'
        '画面中不出现任何文字、字母、数字、符号、logo 或其他人物。'
    )


async def generate_persona_portrait(item, provider_id, model, username=None):
    prompt = portrait_prompt(item)
    provider = _main._resolve_image_provider(provider_id)
    result = await _main.build_online_image_result(
        _main.OnlineImageRequest(prompt=prompt, size='1024x1536', feature='persona-portrait',
                                 provider_id=provider_id, model=model, protocol=provider['protocol']),
        username=username,
    )
    images = result.get('images') or []
    if not images:
        raise HTTPException(502, '生图渠道未返回已保存的图片')
    thumbnail = publish_persona_thumbnail(images[0])
    records = _persona_overrides()
    identifier = item['id']
    records[identifier] = {**records.get(identifier, item), 'thumbnail': thumbnail}
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return {'thumbnail': thumbnail}


class PersonaImage(BaseModel):
    provider_id: str = Field(min_length=1, max_length=100)
    model: str = Field(min_length=1, max_length=250)


@router.post('/personas/{name}/thumbnail')
async def generate_persona_thumbnail(name: str, payload: PersonaImage, request: Request):
    username = _username(request)
    item = await read_persona(name, request)
    return await generate_persona_portrait(item, payload.provider_id, payload.model, username)
