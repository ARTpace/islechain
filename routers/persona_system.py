"""角色配技能、小队、成长和角色卡。搜索网站失败时不影响本地结果。"""

import asyncio
import json
import io
from hashlib import sha256
import os
import subprocess
import tempfile
import urllib.parse
import urllib.request
import uuid
from pathlib import Path, PureWindowsPath
import zipfile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

import main as _main
from core import persona_growth, persona_party
from core.persona_card_png import blank_png, embed, extract
from core.persona_runtime import search_skills as find_skills
from core.persona_runtime import suggest_skills, write_package
from routers.ability_packs import (
    _library_dir, _persona_file, _persona_overrides, _username, resolve_skill, skill_catalog,
)

router = APIRouter(prefix='/api/packs', tags=['packs'])
_background_party_runs = set()


class SuggestSkills(BaseModel):
    duty: str = Field(default='', max_length=2000)
    category: str = Field(default='', max_length=40)
    packs: list[str] = Field(default_factory=list, max_length=16)
    level: int = 1


class RemoteInstall(BaseModel):
    repo: str = Field(min_length=3, max_length=120)
    skill: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{0,63}$')


class SkillDraft(BaseModel):
    name: str = Field(pattern=r'^[a-z0-9][a-z0-9-]{0,63}$')
    description: str = Field(default='', max_length=240)
    body: str = Field(default='', max_length=16000)


class HabitEdit(BaseModel):
    habit: str = Field(min_length=1, max_length=80)
    remove: bool = False


class DistillRequest(BaseModel):
    text: str = Field(default='', max_length=8000)
    images: int = Field(default=0, ge=0, le=3)


class PartyEdit(BaseModel):
    id: str = Field(default='', max_length=64)
    name: str = Field(min_length=1, max_length=40)
    captain: str = Field(default='', max_length=100)
    members: list[str] = Field(default_factory=list, max_length=6)
    handoff: str = 'captain'


class PartySuggest(BaseModel):
    need: str = Field(default='', max_length=2000)
    packs: list[str] = Field(default_factory=list, max_length=16)


class PartyQuickRun(BaseModel):
    need: str = Field(min_length=1, max_length=2000)
    continue_previous: bool = False
    previous_id: str = Field(default='', pattern=r'^(?:[a-f0-9]{32})?$')
    member_id: str = Field(default='', max_length=100)
    discussion: bool = False


class PartyRun(PartyQuickRun):
    project_id: str = Field(default='', pattern=r'^[A-Za-z0-9_-]{0,80}$')
    session_id: str = Field(default='', pattern=r'^[A-Za-z0-9_-]{0,80}$')
    agent: str = Field(default='codex', pattern=r'^(codex|claude|opencode)$')


class Feedback(BaseModel):
    persona_id: str = Field(min_length=1, max_length=100)
    kind: str = Field(pattern=r'^(accept|verify|correct)$')
    skill: str = ''
    note: str = ''
    signature: str = ''
    tool: str = ''
    readonly: bool = False


class ProposalPatch(BaseModel):
    patch: str = Field(default='', max_length=4000)


def _catalog():
    return skill_catalog()[0]


def _remote_search(query):
    if len(query.strip()) < 2:
        return []
    url = 'https://skills.sh/api/search?' + urllib.parse.urlencode({'q': query[:180], 'limit': 8})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'islechain'}), timeout=8) as response:
            payload = json.loads(response.read().decode('utf-8'))
    except (OSError, ValueError, json.JSONDecodeError):
        return []
    rows = payload.get('skills') or payload.get('data') or []
    return rows if isinstance(rows, list) else []


def _github_files(repo, skill):
    if repo.count('/') != 1:
        raise HTTPException(400, '仓库无效')
    for folder in (f'skills/{skill}', skill):
        url = f'https://api.github.com/repos/{repo}/contents/{folder}'
        request = urllib.request.Request(url, headers={'User-Agent': 'islechain', 'Accept': 'application/vnd.github+json'})
        try:
            with urllib.request.urlopen(request, timeout=12) as response:
                listing = json.loads(response.read().decode('utf-8'))
        except OSError:
            continue
        if not isinstance(listing, list):
            continue
        files = []
        for item in listing:
            if item.get('type') != 'file' or not item.get('download_url'):
                continue
            name = item['name']
            with urllib.request.urlopen(urllib.request.Request(item['download_url'], headers={'User-Agent': 'islechain'}), timeout=12) as response:
                files.append((name, response.read()))
        if any(name == 'SKILL.md' for name, _blob in files):
            return files
    raise HTTPException(404, '仓库里没有这个技能')


@router.post('/personas/suggest-skills')
async def suggest(payload: SuggestSkills, request: Request):
    _username(request)
    remote = _remote_search(' '.join([payload.duty, payload.category, *payload.packs]))
    return suggest_skills(_catalog(), payload.duty, payload.category, payload.packs, level=payload.level, remote=remote)


@router.post('/skills/install-remote')
async def install_remote(payload: RemoteInstall, request: Request):
    _username(request)
    root = _library_dir() / 'skills'
    root.mkdir(parents=True, exist_ok=True)
    try:
        write_package(root, payload.skill, _github_files(payload.repo, payload.skill))
    except FileExistsError as exc:
        raise HTTPException(409, '同名技能已安装') from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {'name': payload.skill}


@router.post('/skills/create', status_code=201)
async def create_skill(payload: SkillDraft, request: Request):
    _username(request)
    body = payload.body or payload.description or payload.name
    text = f'---\nname: {payload.name}\ndescription: "{payload.description}"\nmode: auto\n---\n\n{body}\n'
    try:
        write_package(_library_dir() / 'skills', payload.name, [('SKILL.md', text.encode('utf-8'))])
    except FileExistsError as exc:
        raise HTTPException(409, '同名技能已安装') from exc
    return {'name': payload.name}


@router.get('/skills/{name}/versions')
async def versions(name: str, request: Request):
    _username(request)
    return {'versions': persona_growth.list_versions(resolve_skill(name))}


@router.post('/skills/{name}/rollback')
async def rollback(name: str, version: str, request: Request):
    _username(request)
    try:
        persona_growth.rollback_skill(resolve_skill(name), version)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(400, '无法回滚该版本') from exc
    return {'name': name, 'version': version}


@router.post('/personas/{name}/habits')
async def habits(name: str, payload: HabitEdit, request: Request):
    from routers.ability_packs import read_persona
    item = await read_persona(name, request)
    values = [habit for habit in item.get('habits') or [] if habit != payload.habit]
    if not payload.remove:
        values = (values + [payload.habit])[:6]
    records = _persona_overrides()
    records[item['id']] = {**item, 'habits': values}
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return {'habits': values}


CARD_VERSION = 3

# 角色卡携带的字段：一份清单同时给导出与导入用，避免两边漏字段。
# 装备（server_ids / allowed_cli）与模型偏好指向本机资源，跨机器缺失时不影响导入，
# 只是对应项显示为未安装/不可用。
CARD_FIELDS = (
    'name', 'description', 'prompt', 'category', 'tags', 'standards', 'acceptance',
    'traits', 'habits', 'skill_bindings', 'identity', 'public_face', 'yuan', 'handoff_rules',
    'server_ids', 'allowed_cli', 'trusted_tools',
    'preferred_chat_model', 'preferred_image_model',
    # 小人形象与头像来源也要随卡走，否则导入后头像退回随机配色
    'look', 'avatar_style',
)


def _card_refs(item):
    """参考图随卡走：缩到 384 再进 PNG，三张合计仍远低于 8 MB 上限。"""
    import base64

    from PIL import Image

    root = _library_dir().resolve()
    refs = []
    for ref in (item.get('ref_images') or [])[:3]:
        if not isinstance(ref, str) or '..' in ref:
            continue
        path = (root / ref).resolve()
        if not path.is_file() or not path.is_relative_to(root):
            continue
        try:
            with Image.open(path) as image:
                image.thumbnail((384, 384))
                buffer = io.BytesIO()
                image.convert('RGB').save(buffer, format='PNG', optimize=True)
        except OSError:
            continue
        refs.append({'name': path.stem[:32],
                     'data': 'data:image/png;base64,' + base64.b64encode(buffer.getvalue()).decode('ascii')})
    return refs


@router.get('/personas/{name}/export.png')
async def export_png(name: str, request: Request, include_memory: bool = False):
    from core.persona_facts import read_persona_facts
    from routers.ability_packs import memory_path, read_persona
    from PIL import Image

    from core.persona_visual import has_visual, normalize_visual

    item = await read_persona(name, request)
    payload = {key: item[key] for key in CARD_FIELDS if key in item}
    payload['card_version'] = CARD_VERSION
    visual = normalize_visual(item.get('visual'))
    if has_visual(visual):
        payload['visual'] = visual
    card_refs = _card_refs(item)
    if card_refs:
        payload['visual_refs'] = card_refs
    if include_memory:
        payload['memory'] = list(read_persona_facts(memory_path(item['id'])).values())
    portrait = blank_png()
    thumbnail = item.get('thumbnail') or ''
    if thumbnail.startswith('/api/packs/persona-thumbnails/'):
        path = _library_dir() / 'thumbnails' / Path(thumbnail).name
        if path.is_file():
            with Image.open(path) as image:
                image.thumbnail((768, 768))
                output = io.BytesIO()
                image.convert('RGBA').save(output, format='PNG')
                portrait = output.getvalue()
                payload['has_portrait'] = True
    png = embed(portrait, payload)
    return Response(png, media_type='image/png', headers={'Content-Disposition': 'attachment; filename="persona.png"'})


@router.get('/skills/{name}/export.zip')
async def export_skill_zip(name: str, request: Request):
    from core.persona_runtime import collect_remote_package

    _username(request)
    package = resolve_skill(name)
    if not (package / 'SKILL.md').is_file():
        raise HTTPException(404, '技能不存在')
    files = []
    total = 0
    for path in sorted(package.rglob('*')):
        relative = path.relative_to(package)
        if any(part.startswith('.') for part in relative.parts) or path.is_symlink() or not path.is_file():
            continue
        total += path.stat().st_size
        if total > 64 * 1024 * 1024:
            raise HTTPException(413, '技能文件夹超过 64 MB')
        files.append((relative.as_posix(), path.read_bytes()))
    try:
        cleaned = collect_remote_package(files)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as bundle:
        for path, content in cleaned.items():
            bundle.writestr(path, content)
    return Response(output.getvalue(), media_type='application/zip')


@router.post('/skills/{name}/import.zip')
async def import_skill_zip(name: str, request: Request):
    _username(request)
    size_limit = 64 * 1024 * 1024
    raw = io.BytesIO()
    async for chunk in request.stream():
        if raw.tell() + len(chunk) > size_limit:
            raise HTTPException(413, '技能包超过 64 MB')
        raw.write(chunk)
    try:
        with zipfile.ZipFile(raw) as bundle:
            files = [item for item in bundle.infolist() if not item.is_dir()]
            if len(files) > 1024 or sum(item.file_size for item in files) > size_limit:
                raise ValueError('解压后的技能包过大')
            if len({item.filename.casefold() for item in files}) != len(files):
                raise ValueError('技能包有重复文件')
            if any(part.endswith((' ', '.')) or PureWindowsPath(part).is_reserved()
                   for item in files for part in item.filename.split('/')):
                raise ValueError('技能包包含不支持的文件路径')
            root = _library_dir() / 'skills'
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=root) as staging:
                package = write_package(staging, name, [(item.filename, bundle.read(item)) for item in files])
                target = root / name
                if target.exists():
                    raise FileExistsError(name)
                package.rename(target)
    except FileExistsError as exc:
        raise HTTPException(409, '同名技能已安装') from exc
    except (zipfile.BadZipFile, ValueError, RuntimeError, NotImplementedError, OSError) as exc:
        raise HTTPException(422, str(exc) or '技能包无效') from exc
    return {'name': name}


def _decode_card_ref(entry):
    """卡片里的参考图（base64）还原成 PNG 字节，坏图直接跳过而不是整卡失败。"""
    import base64
    import binascii

    from PIL import Image

    if not isinstance(entry, str) or len(entry) > 4 * 1024 * 1024:
        return None
    if entry.startswith('data:image/png;base64,'):
        entry = entry[len('data:image/png;base64,'):]
    try:
        raw = base64.b64decode(entry, validate=True)
    except (binascii.Error, ValueError):
        return None
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.width > 768 or image.height > 768:
                image.thumbnail((768, 768))
            buffer = io.BytesIO()
            image.convert('RGB').save(buffer, format='PNG', optimize=True)
            return buffer.getvalue()
    except (OSError, Image.DecompressionBombError):
        return None


@router.post('/personas/import-card')
async def import_card(request: Request, create: bool = False):
    _username(request)
    try:
        png = bytearray()
        async for chunk in request.stream():
            if len(png) + len(chunk) > 8 * 1024 * 1024:
                raise HTTPException(413, '角色卡超过 8 MB')
            png.extend(chunk)
        data = extract(bytes(png))
        if not isinstance(data, dict):
            raise ValueError('角色卡数据无效')
    except ValueError as exc:
        raise HTTPException(400, '这张图片里没有角色卡') from exc
    if not create:
        return {'persona': data}

    from PIL import Image
    from pydantic import ValidationError
    from core.persona_facts import edit_persona_facts, facts_path
    from routers.ability_packs import PersonaEdit, PersonaMemory, memory_path, persona_skill_files

    from core.persona_memory_index import memory_metadata
    from core.persona_visual import has_visual, normalize_visual

    fields = CARD_FIELDS
    visual = normalize_visual(data.get('visual')) if data.get('visual') else {}
    incoming = {key: data[key] for key in fields if key in data}
    if has_visual(visual):
        incoming['visual'] = visual
    try:
        profile = PersonaEdit.model_validate(incoming)
        memories = [{**PersonaMemory.model_validate(item).model_dump(), **(memory_metadata(item) or {})}
                    for item in data.get('memory', [])]
        for binding in profile.skill_bindings or []:
            persona_skill_files(binding)
        portrait = None
        if data.get('has_portrait'):
            with Image.open(io.BytesIO(png), formats=['PNG']) as image:
                if image.width > 768 or image.height > 768:
                    raise ValueError('角色卡头像尺寸超限')
                portrait = io.BytesIO()
                image.convert('RGBA').save(portrait, format='PNG')
        # 参考图是视觉身份的一部分，坏图只丢那一张，不让整张卡导入失败
        card_refs = [_decode_card_ref(entry.get('data')) for entry in (data.get('visual_refs') or [])[:3]
                     if isinstance(entry, dict)]
        card_refs = [blob for blob in card_refs if blob]
    except (ValidationError, ValueError, TypeError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, '角色卡资料或头像无效') from exc

    identifier = 'custom:' + uuid.uuid4().hex
    item = dict(id=identifier, source='custom', **profile.model_dump(exclude_none=True))
    created_paths = []
    try:
        if card_refs:
            refs = []
            for blob in card_refs:
                filename = uuid.uuid4().hex + '.png'
                target = _library_dir() / 'refs' / filename
                target.parent.mkdir(parents=True, exist_ok=True)
                created_paths.append(target)
                target.write_bytes(blob)
                refs.append('refs/' + filename)
            item['ref_images'] = refs
        if portrait:
            filename = uuid.uuid4().hex + '.png'
            target = _library_dir() / 'thumbnails' / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            created_paths.append(target)
            target.write_bytes(portrait.getvalue())
            item['thumbnail'] = '/api/packs/persona-thumbnails/' + filename
        if memories:
            path = memory_path(identifier)
            created_paths.append(facts_path(path))
            with edit_persona_facts(path) as entries:
                for memory in memories:
                    entry_id = str(uuid.uuid4())
                    entries[entry_id] = {**memory, 'id': entry_id}
        records = _persona_overrides()
        records[identifier] = item
        _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    except OSError:
        for path in created_paths:
            path.unlink(missing_ok=True)
        raise
    return {'persona': item}


@router.post('/personas/distill')
async def distill(payload: DistillRequest, request: Request):
    _username(request)
    lines = [line.strip() for line in payload.text.splitlines() if line.strip()]
    return {
        'name': (lines[0] if lines else '新角色')[:40],
        'prompt': payload.text[:1600],
        'habits': lines[1:4],
        'traits': [50, 50, 50, 50],
        'ref_images': [] if payload.images == 0 else [f'参考图{index + 1}' for index in range(payload.images)],
        'skill_bindings': [],
    }


def _parties():
    path = _library_dir() / 'parties.json'
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding='utf-8'))
    return data if isinstance(data, list) else data.get('parties', [])


def _write_parties(rows):
    _main.atomic_write_json(_library_dir() / 'parties.json', rows, ensure_ascii=False, indent=2)


@router.get('/parties')
async def list_parties(request: Request):
    _username(request)
    return {'parties': _parties()}


@router.post('/parties', status_code=201)
async def create_party(payload: PartyEdit, request: Request):
    _username(request)
    rows = _parties()
    item = payload.model_dump()
    item['id'] = item['id'] or 'party_' + payload.name
    rows = [row for row in rows if row.get('id') != item['id']] + [item]
    _write_parties(rows)
    return item


@router.put('/parties/{party_id}')
async def update_party(party_id: str, payload: PartyEdit, request: Request):
    _username(request)
    rows = _parties()
    item = payload.model_dump()
    item['id'] = party_id
    if not any(row.get('id') == party_id for row in rows):
        raise HTTPException(404, '小队不存在')
    _write_parties([item if row.get('id') == party_id else row for row in rows])
    return item


@router.delete('/parties/{party_id}')
async def delete_party(party_id: str, request: Request):
    _username(request)
    _write_parties([row for row in _parties() if row.get('id') != party_id])
    return {'id': party_id}


def party_run_path(party_id):
    return Path(_main.ability_path('party_runs')) / (sha256(party_id.encode()).hexdigest() + '.json')


@router.get('/parties/{party_id}/run')
async def latest_party_run(party_id: str, request: Request, run_id: str = ''):
    _username(request)
    path = party_run_path(party_id)
    folder = path.with_suffix('')
    runs = [json.loads(item.read_text(encoding='utf-8')) for item in folder.glob('*.json')]
    latest = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None
    if latest and not any(run['id'] == latest['id'] for run in runs):
        runs.append(latest)
    runs.sort(key=lambda run: run.get('created_at', 0), reverse=True)
    selected = next((run for run in runs if run['id'] == run_id), None) if run_id else latest
    if run_id and selected is None:
        raise HTTPException(404, '任务记录不存在')
    return {'run': selected, 'runs': [{key: run[key] for key in ('id', 'task', 'complete')} for run in runs]}


@router.post('/parties/{party_id}/run')
async def run_party(party_id: str, payload: PartyRun, request: Request):
    return await execute_party_run(party_id, payload, request)


async def execute_party_run(party_id: str, payload: PartyQuickRun, request: Request, *, stream=False):
    from core import party_engine
    from routers.ability_packs import read_persona, trial_context
    from routers.canvas_tasks import canvas_llm

    _username(request)
    party = next((item for item in _parties() if item['id'] == party_id), None)
    if party is None:
        raise HTTPException(404, '小队不存在')
    task = payload.need.strip()
    if not task:
        raise HTTPException(422, '请输入小队任务')
    captain = party.get('captain')
    members = list(dict.fromkeys(party.get('members') or []))
    if captain:
        members = [member for member in members if member != captain] + [captain]
    if payload.member_id:
        if payload.member_id not in members:
            raise HTTPException(422, '该角色不在小队中')
        members = [payload.member_id]
    if not members:
        raise HTTPException(422, '小队没有成员')
    path = party_run_path(party_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    folder = path.with_suffix('')
    folder.mkdir(exist_ok=True)
    workspace = source_session = None
    if isinstance(payload, PartyRun) and (payload.project_id or payload.session_id):
        from importlib import import_module
        native_routes = import_module('routers.game_native_runtime')
        from core import game_native_runtime as native
        native_routes.local(request)
        workspace = native_routes.workspace_for(payload.project_id, '', True)
        native.require_enabled(workspace)
        source_session = native.read_session(workspace, payload.session_id)
        if source_session.get('archived'):
            raise HTTPException(409, '请先恢复此 Git 副本')
        if not captain or payload.discussion or payload.member_id:
            raise HTTPException(422, '并行开发需要设有队长的小队')
        if not source_session.get('repositoryPath'):
            native.check_session(workspace, source_session)
        if len(members) < 2:
            raise HTTPException(422, '小队需要至少一名开发成员和一名队长')

    previous = None
    if payload.continue_previous:
        previous_path = folder / (payload.previous_id + '.json') if payload.previous_id else path
        if previous_path.is_file():
            previous = json.loads(previous_path.read_text(encoding='utf-8'))
        elif payload.previous_id and path.is_file():
            latest = json.loads(path.read_text(encoding='utf-8'))
            if latest.get('id') == payload.previous_id:
                previous = latest
        if payload.previous_id and previous is None:
            raise HTTPException(404, '任务记录不存在')
    previous_text = ''
    if previous:
        excerpts = [f"{item['name']}：{item['text'][:600]}" for item in previous['results'] if item['status'] == 'done']
        previous_text = '\n\n上一轮任务与结果摘录：\n' + previous['task'][:800] + '\n' + '\n'.join(excerpts)

    async def events():
        results = []
        run_id = uuid.uuid4().hex
        if path.is_file():
            legacy = json.loads(path.read_text(encoding='utf-8'))
            legacy_id = legacy.get('id', '')
            if isinstance(legacy_id, str) and len(legacy_id) == 32 and all(c in '0123456789abcdef' for c in legacy_id):
                legacy_path = folder / (legacy_id + '.json')
                if not legacy_path.is_file():
                    _main.atomic_write_json(legacy_path, legacy, ensure_ascii=False)
        record = {'id': run_id, 'task': task, 'results': results, 'complete': False,
                  'discussion': payload.discussion, 'created_at': _main.now_ms()}
        archive = folder / (run_id + '.json')
        _main.atomic_write_json(archive, record, ensure_ascii=False)
        _main.atomic_write_json(path, record, ensure_ascii=False)
        if workspace:
            async def develop(member, assignment, started):
                session = run = None
                try:
                    role = roles[member]
                    prompt = assignment + '\n\n角色与技能：\n' + '\n\n'.join(trial_context(role, assignment))
                    with workspace.repository.locked():
                        session = native.create_session(
                            workspace, repository_path=source_session.get('repositoryPath'),
                            git_base=source_session.get('gitBase'),
                        )
                        run = native.native_runtime.start(
                            workspace, session, 'agent', uuid.uuid4().hex, prompt, agent=payload.agent,
                        )
                    worker = native.native_runtime.workers[native.worker_key(workspace, run)]
                    started.set_result({'id': member, 'name': role['name'], 'status': 'running',
                                        'sessionId': session['sessionId'], 'branch': (session.get('gitBranch') or session['sessionId'])})
                    try:
                        await asyncio.shield(worker)
                    except asyncio.CancelledError:
                        if not worker.cancelled():
                            raise
                    return {'id': member, 'name': role['name'],
                            'status': 'done' if run['status'] == 'succeeded' else 'error',
                            'text': run.get('answer') or run.get('message') or run['status'],
                            'sessionId': session['sessionId'], 'runId': run['runId'],
                            'branch': (session.get('gitBranch') or session['sessionId'])}
                except HTTPException as exc:
                    if not started.done():
                        started.set_result({'id': member, 'status': 'running'})
                    return {'id': member, 'name': member, 'status': 'error', 'text': str(exc.detail),
                            **({'sessionId': session['sessionId'], 'branch': (session.get('gitBranch') or session['sessionId'])} if session else {})}
                finally:
                    if not started.done():
                        started.set_result({'id': member, 'status': 'running'})

            developers = [member for member in members if member != captain]
            try:
                roles = {member: await read_persona(member, request) for member in members}
                lead = roles[captain]
                preferred = lead.get('preferred_chat_model') or {}
                assignments_reply = await canvas_llm(_main.CanvasLLMRequest(
                    message=task + previous_text + '\n\n按成员职责拆分可独立执行的代码任务。'
                    '只返回 JSON 对象，键是给定成员 ID，值是具体任务。'
                    '请避免让成员修改同一部分。成员：' + json.dumps({
                        member: {'name': roles[member]['name'], 'duty': roles[member].get('duty', '')}
                        for member in developers
                    }, ensure_ascii=False),
                    system_prompt='\n\n'.join(trial_context(lead, task)),
                    provider=preferred.get('provider') or 'comfly', model=preferred.get('model') or '',
                ))
                raw = assignments_reply['text'].strip()
                if raw.startswith('```') and raw.endswith('```'):
                    raw = raw.split('\n', 1)[-1][:-3].strip()
                assignments = json.loads(raw)
                if not isinstance(assignments, dict) or set(assignments) != set(developers) or any(
                    not isinstance(value, str) or not value.strip() or len(value) > 8000
                    for value in assignments.values()
                ):
                    raise ValueError('invalid assignments')
            except (HTTPException, ValueError, KeyError):
                results.append({'id': captain, 'name': captain, 'status': 'error',
                                'text': '队长未能生成有效分工，本轮未启动开发会话'})
                members_to_run = []
            else:
                started = [asyncio.get_running_loop().create_future() for member in developers]
                workers = asyncio.gather(*(develop(member, assignments[member], signal)
                                           for member, signal in zip(developers, started)))
                for signal in started:
                    yield await signal
                results.extend(await workers)
                for result in results:
                    yield result
                members_to_run = [captain]
            record['complete'] = not members_to_run
            _main.atomic_write_json(archive, record, ensure_ascii=False)
            if json.loads(path.read_text(encoding='utf-8')).get('id') == run_id:
                _main.atomic_write_json(path, record, ensure_ascii=False)
            if not members_to_run:
                yield results[-1]
        else:
            members_to_run = members
        for member in members_to_run:
            yield {"id": member, "status": "running"}
            try:
                role = await read_persona(member, request)
                preferred = role.get('preferred_chat_model') or {}
                prompt = task + previous_text
                if payload.discussion:
                    replies = [f"{item['name']}：{item['text'][:1200]}" for item in results if item['status'] == 'done']
                    prompt += '\n\n请以自己的角色参与讨论，回应相关观点。'
                    if replies:
                        prompt += '\n本轮其他角色的发言：\n' + '\n'.join(replies)
                elif member == captain and results:
                    drafts = [f"{item['name']} [{item['status']}] {item.get('branch', '')}：{item['text'][:1800]}" for item in results]
                    prompt += '\n\n汇总可用的成员结果，指出未完成事项：\n' + '\n'.join(drafts)
                reply = await party_engine.member_text_reply(
                    _main, prompt, '\n\n'.join(trial_context(role, task)), preferred)
                results.append({'id': member, 'name': role['name'], 'status': 'done', 'text': reply['text']})
            except HTTPException:
                results.append({'id': member, 'name': member, 'status': 'error', 'text': '角色或模型调用失败'})
            current = json.loads(path.read_text(encoding='utf-8'))
            record['complete'] = len(results) == len(members)
            _main.atomic_write_json(archive, record, ensure_ascii=False)
            if current.get('id') == run_id:
                _main.atomic_write_json(path, record, ensure_ascii=False)
            yield results[-1]

    if stream or 'text/event-stream' in request.headers.get('accept', ''):
        if workspace:
            queue = asyncio.Queue()

            async def run_in_background():
                try:
                    async for event in events():
                        queue.put_nowait(event)
                except Exception:
                    queue.put_nowait({'id': captain, 'status': 'error', 'text': '小队执行中断，请查看运行记录'})
                finally:
                    queue.put_nowait(None)

            task_handle = asyncio.create_task(run_in_background())
            _background_party_runs.add(task_handle)
            task_handle.add_done_callback(_background_party_runs.discard)

            async def stream_background():
                while (event := await queue.get()) is not None:
                    yield _main.sse_event(event)

            return StreamingResponse(stream_background(), media_type='text/event-stream')

        async def stream():
            async for event in events():
                yield _main.sse_event(event)
        return StreamingResponse(stream(), media_type='text/event-stream')

    return {'results': [event async for event in events() if event['status'] != 'running']}



@router.post('/parties/suggest')
async def suggest_party(payload: PartySuggest, request: Request):
    from routers.ability_packs import personas
    _username(request)
    people = []
    for item in personas():
        packs = set(item.get('server_ids') or []) | set(item.get('allowed_cli') or [])
        for rule in item.get('skill_bindings') or []:
            skill = _catalog().get(rule.get('skill'))
            if skill:
                packs |= set(skill.get('requires_packs') or [])
        people.append({**item, 'requires_packs': sorted(packs), 'duty': item.get('description') or ''})
    return persona_party.suggest_party(people, payload.need, payload.packs)


@router.post('/parties/plan')
async def plan_party(payload: PartySuggest, request: Request):
    from routers.ability_packs import personas
    _username(request)
    people = [{'persona_id': item['id']} for item in personas()]
    return persona_party.plan_steps(people, payload.need)


@router.post('/install/{pack_id}')
async def use_pack(pack_id: str, request: Request):
    from core.ability_packs import install_local
    _username(request)
    try:
        return install_local(pack_id)
    except FileNotFoundError as exc:
        raise HTTPException(404, '能力包不存在') from exc


@router.get('/personas/{name}/archive')
async def archive(name: str, request: Request):
    _username(request)
    return {
        'archive': persona_growth.read_lines(_library_dir(), 'archive', name),
        'incidents': persona_growth.read_lines(_library_dir(), 'incidents', name),
    }


@router.post('/growth/feedback')
async def growth_feedback(payload: Feedback, request: Request):
    _username(request)
    if payload.kind not in ('accept', 'verify', 'correct'):
        raise HTTPException(400, '无法记录')
    return persona_growth.feedback(
        _library_dir(), payload.persona_id, payload.kind, payload.skill, payload.note,
        payload.signature, payload.tool, payload.readonly)


@router.get('/growth/{persona_id}')
async def growth_read(persona_id: str, request: Request):
    _username(request)
    return persona_growth.load_growth(_library_dir(), persona_id)


@router.post('/growth/{persona_id}/proposals/{proposal_id}/eval')
async def growth_eval(persona_id: str, proposal_id: str, request: Request):
    _username(request)
    data = persona_growth.load_growth(_library_dir(), persona_id)
    proposal = next((item for item in data['proposals'] if item['id'] == proposal_id), None)
    if proposal is None:
        raise HTTPException(404, '提案不存在')
    return persona_growth.compare_eval(resolve_skill(proposal['skill']))


@router.post('/growth/{persona_id}/proposals/{proposal_id}/apply')
async def growth_apply(persona_id: str, proposal_id: str, payload: ProposalPatch, request: Request):
    from routers.ability_packs import _find_persona
    _username(request)
    data = persona_growth.load_growth(_library_dir(), persona_id)
    for item in data['proposals']:
        if item['id'] == proposal_id and payload.patch:
            item['patch'] = payload.patch
    persona_growth._save(_library_dir(), persona_id, data)
    persona = _find_persona(persona_id, include_hidden=True) or {'id': persona_id, 'habits': []}
    habits = list(persona.get('habits') or [])
    try:
        result = persona_growth.apply_proposal(_library_dir(), persona_id, proposal_id, _library_dir() / 'skills', habits)
    except KeyError as exc:
        raise HTTPException(404, '提案不存在') from exc
    except FileExistsError as exc:
        raise HTTPException(409, '同名技能已存在') from exc
    if result['kind'] == 'habit':
        records = _persona_overrides()
        records[persona['id']] = {**persona, 'habits': habits}
        _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    if result['kind'] == 'trust':
        trusted = list(persona.get('trusted_tools') or [])
        tool = result.get('trusted_tool')
        if tool and tool not in trusted:
            trusted.append(tool)
            records = _persona_overrides()
            records[persona['id']] = {**persona, 'trusted_tools': trusted}
            _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return result


@router.post('/growth/{persona_id}/proposals/{proposal_id}/dismiss')
async def growth_dismiss(persona_id: str, proposal_id: str, request: Request):
    _username(request)
    persona_growth.dismiss(_library_dir(), persona_id, proposal_id)
    return {'id': proposal_id}


def hanako_executable():
    return os.path.expandvars(r'%LOCALAPPDATA%\Programs\Hanako\HanaAgent.exe')


@router.post('/hanako/open')
async def open_hanako(request: Request):
    """打开本机已安装的 HanaAgent。角色记忆、心性、书桌、角色卡都在原程序里。"""
    _username(request)
    exe = hanako_executable()
    if not os.path.isfile(exe):
        raise HTTPException(404, '本机没有安装 HanaAgent')
    subprocess.Popen([exe])
    return {'ok': True}


def _ref_media(root, refs):
    import base64
    media = []
    root = Path(root).resolve()
    for ref in refs:
        if not isinstance(ref, str) or len(ref) > 240 or '..' in ref or ':' in ref or ref.startswith(('/', '\\')):
            continue
        path = (root / ref).resolve()
        if not path.is_file() or not path.is_relative_to(root) or path.suffix.lower() not in {'.png', '.jpg', '.jpeg', '.webp', '.gif'}:
            continue
        media.append('data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode('ascii'))
        if len(media) >= 3:
            break
    return media


def skill_search(query):
    return find_skills(_catalog(), query)
