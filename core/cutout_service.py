"""Cutout for both the HTTP route and the agent: submit, run, query, approve.

The cloud backend uploads the source image, so it never runs without a grant
issued server-side and bound to this job, source hash and parameters. A model
saying "confirmed" is not an authorization.
"""
from __future__ import annotations

import io
import json
import re
import secrets
import time
from pathlib import Path

from core import agent_jobs, cutout_engine, cutout_onnx, cutout_remote

GRANT_TTL = 300
REF_PREFIXES = ('artifact:', 'attach:', 'output:')


class CutoutError(RuntimeError):
    code = 'cutout_failed'


class RefError(CutoutError):
    code = 'bad_ref'


class ApprovalRequired(CutoutError):
    code = 'needs_approval'


def account_name(owner: str) -> str:
    return agent_jobs.account_name(owner)


def cutout_dir(owner: str) -> Path:
    from core.user_paths import user_data_dir
    path = Path(user_data_dir()) / 'output' / account_name(owner) / '抠图'
    path.mkdir(parents=True, exist_ok=True)
    return path


def _params_digest(params: dict) -> str:
    keys = ('model', 'target', 'background', 'backend')
    return agent_jobs.params_hash({key: params.get(key) for key in keys})


def resolve_ref(ref: str, owner: str) -> bytes:
    """Only three reference forms are accepted; network URLs are refused."""
    text = str(ref or '').strip()
    if not text.startswith(REF_PREFIXES):
        raise RefError('图片引用需为 artifact:<id>、attach:<id> 或 output:<相对路径>，不接受链接')
    prefix, value = text.split(':', 1)
    value = value.strip()
    if not value:
        raise RefError('图片引用为空')
    if prefix == 'output':
        # 允许相对账号目录（output:抠图/x.png），也接受完整相对路径（output:<账号>/抠图/x.png）。
        relative = value.lstrip('/')
        if not relative.startswith(account_name(owner) + '/'):
            relative = f'{account_name(owner)}/{relative}'
        path = agent_jobs.artifact_path(owner, '/output/' + relative)
        if path is None:
            raise RefError('output 引用的文件不存在或不属于当前账号')
        return path.read_bytes()
    if prefix == 'artifact':
        record = agent_jobs.read(owner, value)
        if record is None:
            raise RefError('找不到该产物对应的任务')
        for item in reversed(record.get('artifacts') or []):
            path = agent_jobs.artifact_path(owner, item.get('url', ''))
            if path is not None:
                return path.read_bytes()
        raise RefError('该任务还没有可用的产物')
    # attach:<id>: 会话附件目录尚未统一，先明确拒绝，避免误读其他账号文件。
    raise RefError('暂不支持直接引用会话附件，请先把图片保存到素材库或产物区')


def _save_png(owner: str, job_id: str, attempt: str, png: bytes) -> str:
    """Write into the registry layout (output/<account>/image/<feature>/<date>).

    A bare `output/<account>/抠图/` folder gets relocated by the media migration on a
    later boot, which would leave the URL stored in the job record pointing at
    nothing.
    """
    from core import media_paths
    directory, prefix = media_paths.resolve_media_dir(
        owner=account_name(owner), feature='抠图', kind='image', ext='.png')
    filename = f'{job_id[:16]}_{attempt[:8]}.png'
    (Path(directory) / filename).write_bytes(png)
    return f'{prefix}/{filename}'


def _order() -> list[str]:
    """Respect the user's backend order, minus ComfyUI (wired in the route until P2)."""
    order = [name for name in cutout_engine.settings().get('order') or [] if name in ('onnx', 'remote')]
    return order or ['onnx', 'remote']


def _normalized_ref(ref: str, owner: str) -> str:
    """Store one canonical form so a resume recomputes the same job id."""
    text = str(ref or '').strip()
    prefix, _, value = text.partition(':')
    if prefix != 'output':
        return text
    relative = value.strip().lstrip('/')
    if not relative.startswith(account_name(owner) + '/'):
        relative = f'{account_name(owner)}/{relative}'
    return 'output:' + relative


def submit(ref: str, params: dict | None = None, owner: str = '', retry: bool = False) -> dict:
    """Create or reuse the job record. Backend work happens in `run`."""
    params = dict(params or {})
    data = resolve_ref(ref, owner)
    return _open_job(data, params, owner, retry, _normalized_ref(ref, owner))


def submit_data(data: bytes, params: dict | None = None, owner: str = '', retry: bool = False,
                ref: str = '') -> dict:
    """Same job machinery for callers that already hold the bytes (the upload route)."""
    return _open_job(data, dict(params or {}), owner, retry, ref)


def _open_job(data: bytes, params: dict, owner: str, retry: bool, ref: str) -> dict:
    digest = agent_jobs.source_hash(data)
    params_digest = _params_digest(params)
    job_id = agent_jobs.new_id(owner, digest, params_digest)
    with agent_jobs.job_lock(owner, job_id):
        record = agent_jobs.read(owner, job_id)
        if record is not None:
            record = agent_jobs.expire(record)
            status = record.get('status')
            if status in agent_jobs.TERMINAL and not retry:
                return {**record, '_data': data}
            if status in agent_jobs.ACTIVE and not retry:
                return {**record, '_data': data}
        record = {
            'id': job_id,
            'owner': owner,
            'capability': 'image_cutout',
            'status': 'submitting',
            'backend': '',
            'engine': params.get('model') or '',
            'attempt': agent_jobs.new_attempt(),
            'progress': {'stage': 'submitting', 'label': '已排队，准备抠图'},
            'artifacts': [],
            'error': '',
            'created_at': time.time(),
            'source_digest': digest,
            'params_digest': params_digest,
            # Kept so an approved job can be resumed later without the caller re-sending text:
            # ref is owner-relative, params are the same keys that feed params_digest.
            'ref': ref,
            'params': {key: params.get(key) for key in ('model', 'target', 'background', 'backend') if params.get(key)},
        }
        agent_jobs.write(owner, job_id, record)
        return {**record, '_data': data}


def run(record: dict, params: dict | None = None, owner: str = '', runner=None) -> dict:
    """Execute one job synchronously and persist the outcome."""
    params = dict(params or {})
    job_id = record['id']
    data = record.get('_data')
    if data is None:
        existing = agent_jobs.read(owner, job_id) or record
        for item in reversed(existing.get('artifacts') or []):
            path = agent_jobs.artifact_path(owner, item.get('url', ''))
            if path is not None:
                data = path.read_bytes()
                break
    if data is None:
        raise CutoutError('找不到可用于抠图的源图')

    attempt = record['attempt']
    local_error = ''
    if runner is not None:
        png, backend, engine = runner(data, params)
        return _finish(owner, job_id, attempt, png, backend, engine, params.get('background') or '')

    for backend in _order():
        if backend == 'onnx':
            try:
                png, engine = cutout_onnx.run(data, '' if (params.get('model') or 'auto') == 'auto' else params['model'])
                return _finish(owner, job_id, attempt, png, 'onnx', engine, params.get('background') or '')
            except cutout_onnx.ModelMissing as exc:
                local_error = str(exc)
            except Exception as exc:  # a broken local model must not block the next backend
                local_error = f'本地模型失败：{exc}'
            continue
        if backend == 'remote':
            spec = cutout_remote.resolve(cutout_engine.settings().get('remote'))
            if spec is None:
                raise CutoutError((local_error + '；' if local_error else '') + '本地后端不可用，云端抠图也未配置 API Key')
            if not _grant_valid(owner, job_id, record['source_digest'], record['params_digest']):
                agent_jobs.update(owner, job_id, status='needs_approval',
                                  error=(local_error + '；' if local_error else '') + '本机后端不可用，需要授权后才能上传云端',
                                  approval={'reason': 'cloud_upload', 'provider': spec.get('label') or spec.get('provider'),
                                            'cost_hint': '约 ¥0.002/张，会上传原图'})
                raise ApprovalRequired('本机后端不可用，是否把这张图上传到云端抠图（会上传原图）')
            png, label = cutout_remote.run(data, cutout_engine.settings().get('remote'))
            return _finish(owner, job_id, attempt, png, 'remote', label, params.get('background') or '')
    raise CutoutError(local_error or '没有可用的抠图后端')


def _apply_background(png: bytes, background: str) -> bytes:
    """Composite the cutout onto a solid color; 'transparent' keeps the alpha."""
    name = str(background or '').strip().lower()
    if not name or name in ('transparent', 'alpha', 'none'):
        return png
    color = {'white': '#ffffff', 'black': '#000000', 'red': '#d92b2b', 'blue': '#2f6fed'}.get(name, name)
    if not re.fullmatch(r'#[0-9a-f]{6}', color):
        raise CutoutError('background 只支持 transparent/white/black 或 #RRGGBB')
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        canvas = Image.new('RGBA', image.size, color)
        canvas.alpha_composite(image.convert('RGBA'))
        buffer = io.BytesIO()
        canvas.convert('RGB').save(buffer, 'PNG', optimize=True)
    return buffer.getvalue()


def _finish(owner: str, job_id: str, attempt: str, png: bytes, backend: str, engine: str,
            background: str = '') -> dict:
    png = _apply_background(png, background)
    url = _save_png(owner, job_id, attempt, png)
    with agent_jobs.job_lock(owner, job_id):
        current = agent_jobs.read(owner, job_id) or {}
        if current.get('attempt') not in (None, attempt):
            # A newer attempt started while this one ran: keep the file, do not overwrite state.
            return agent_jobs.write(owner, job_id, {**current, 'status': current.get('status') or 'superseded'})
        record = agent_jobs.write(owner, job_id, {
            **current, 'id': job_id, 'owner': owner, 'attempt': attempt, 'status': 'done',
            'backend': backend, 'engine': engine, 'error': '',
            'artifacts': [{'url': url, 'kind': 'image/png',
                           'meta': {'backend': backend, 'engine': engine, 'background': background or 'transparent'}}],
            'progress': {'stage': 'done', 'label': '抠图完成', 'value': 100},
            'created_at': current.get('created_at') or time.time(),
        })
    record.pop('_data', None)
    return record


def execute(ref: str, params: dict | None = None, owner: str = '', retry: bool = False, runner=None) -> dict:
    record = submit(ref, params, owner, retry=retry)
    state = record.get('status')
    if state in ('done', 'cancelled') or (state == 'error' and not retry):
        record.pop('_data', None)
        return record
    return run(record, params, owner, runner=runner)


def resume(job_id: str, owner: str, retry: bool = True, runner=None) -> dict:
    """Continue a recorded job (e.g. right after the user granted cloud upload)."""
    record = status(job_id, owner)
    ref = record.get('ref')
    if not ref:
        raise CutoutError('任务缺少源图引用，无法继续')
    return execute(ref, record.get('params') or {}, owner, retry=retry, runner=runner)


def status(job_id: str, owner: str) -> dict:
    record = agent_jobs.read(owner, job_id)
    if record is None:
        raise CutoutError('任务不存在或不属于当前账号')
    record = agent_jobs.expire(record)
    agent_jobs.write(owner, job_id, record)
    return record


def cancel(job_id: str, owner: str) -> dict:
    record = status(job_id, owner)
    if record.get('status') in agent_jobs.TERMINAL:
        return record
    return agent_jobs.update(owner, job_id, status='cancelled', error='已取消（正在执行的后端可能仍会落一张产物）')


def artifacts(job_id: str, owner: str) -> list[dict]:
    return list(status(job_id, owner).get('artifacts') or [])


def grant_path(owner: str, job_id: str) -> Path:
    return agent_jobs.jobs_dir(owner) / (job_id + '.grant.json')


def request_grant(job_id: str, owner: str) -> dict:
    """Issue a one-time upload grant; the caller must be an authenticated user action."""
    record = status(job_id, owner)
    token = secrets.token_hex(16)
    grant = {'token': token, 'owner': owner, 'job_id': job_id,
             'source_digest': record.get('source_digest', ''), 'params_digest': record.get('params_digest', ''),
             'backend': 'remote', 'issued_at': time.time(), 'expires_at': time.time() + GRANT_TTL}
    path = grant_path(owner, job_id)
    path.write_text(json.dumps(grant, ensure_ascii=False), encoding='utf-8')
    return {'job_id': job_id, 'expires_in': GRANT_TTL, 'provider': cutout_remote.resolve(
        cutout_engine.settings().get('remote')) and (cutout_remote.resolve(
        cutout_engine.settings().get('remote')) or {}).get('label')}


def _grant_valid(owner: str, job_id: str, source_digest: str, params_digest: str) -> bool:
    path = grant_path(owner, job_id)
    try:
        grant = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    ok = (grant.get('owner') == owner and grant.get('job_id') == job_id
          and grant.get('source_digest') == source_digest and grant.get('params_digest') == params_digest
          and grant.get('backend') == 'remote' and float(grant.get('expires_at') or 0) > time.time())
    path.unlink(missing_ok=True)  # one-shot, valid or not
    return ok


def backends() -> list[dict]:
    items = []
    installed = [name for name, ready in cutout_onnx.installed().items() if ready]
    items.append({'id': 'onnx', 'ready': bool(installed), 'detail': f'已下载 {len(installed)} 个本地模型'})
    spec = cutout_remote.resolve(cutout_engine.settings().get('remote'))
    items.append({'id': 'remote', 'ready': bool(spec), 'detail': (spec or {}).get('label') or '未配置 API Key'})
    return items


def open_image(data: bytes):
    from PIL import Image
    return Image.open(io.BytesIO(data))
