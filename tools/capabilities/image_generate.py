"""image_generate capability: text-to-image on the user's configured platform.

`main.build_online_image_result` already resolves provider, model, protocol,
usage accounting and saves into `output/<account>/...`, so this is an adapter:
job record, progress, and a readable failure. It never invents a provider — with
no platform configured the call fails instead of silently picking one.
"""
from __future__ import annotations

import asyncio

from core import agent_jobs, capability_jobs
from core.agent_contracts import RiskLevel, SideEffect

POLL_SECONDS = 1.5
MAX_WAIT_SECONDS = 1200

MANIFEST = {
    'name': 'image_generate',
    'label': '文生图',
    'one_liner': '文生图（用你配置的生图平台）',
    'description': '按提示词生成图片，走你在设置里配置的生图平台与模型，产物落进产物区并按账号隔离。提示词会发送到该平台，计费由平台决定。暂不支持参考图。',
    'parameters': {
        'type': 'object',
        'properties': {
            'prompt': {'type': 'string', 'minLength': 1, 'maxLength': 4000, 'description': '画面描述'},
            'size': {'type': 'string', 'maxLength': 16, 'default': '1024x1024',
                     'description': '分辨率，形如 1024x1024；平台不支持会报错'},
            'model': {'type': 'string', 'maxLength': 120, 'description': '留空用该平台的默认生图模型'},
            'provider_id': {'type': 'string', 'maxLength': 60, 'description': '留空用默认平台'},
            'feature': {'type': 'string', 'maxLength': 40, 'default': 'zimage',
                        'description': '产物归类子目录，默认 zimage（文生图画廊）'},
        },
        'required': ['prompt'],
        'additionalProperties': False,
    },
    'risk': RiskLevel.EXTERNAL_PAID,
    'side_effect': SideEffect.REVERSIBLE,
    'may_upload_offsite': True,
    'cost_note': '按你所配置平台的单价计费，每次生成都会消耗额度',
    'needs_image': False,
    'timeout_ms': 600000,
    'idempotency': 'by_prompt_hash',
}


def _params(arguments: dict) -> dict:
    prompt = str(arguments.get('prompt') or '').strip()
    if not prompt:
        raise ValueError('缺少 prompt：请描述要生成什么')
    return {'prompt': prompt,
            'size': str(arguments.get('size') or '1024x1024'),
            'model': str(arguments.get('model') or ''),
            'provider_id': str(arguments.get('provider_id') or ''),
            'feature': str(arguments.get('feature') or 'zimage')}


async def _render(params: dict, owner: str) -> list[dict]:
    import main
    payload = main.OnlineImageRequest(prompt=params['prompt'], size=params['size'],
                                      model=params['model'], provider_id=params['provider_id'],
                                      feature=params['feature'])
    result = await main.build_online_image_result(payload, username=owner or None)
    urls = [url for url in (result.get('images') or []) if url]
    if not urls:
        raise RuntimeError('平台没有返回图片')
    return [{'url': url, 'kind': 'image/png', 'meta': {'model': result.get('model'),
                                                      'provider': result.get('provider_id')}}
            for url in urls]


def _detail(exc: Exception) -> str:
    detail = getattr(exc, 'detail', None)
    return str(detail or exc) or exc.__class__.__name__


async def execute(arguments: dict, context) -> dict:
    try:
        params = _params(arguments)
    except ValueError as exc:
        return {'error': str(exc), 'code': 'bad_prompt'}

    record, created = await asyncio.to_thread(capability_jobs.submit, context.owner, MANIFEST['name'],
                                              params['prompt'], params, '', bool(arguments.get('retry')))
    if record.get('status') == 'done' and not created:
        return agent_jobs.public(record)
    job_id, attempt = record['id'], record['attempt']

    task = asyncio.create_task(_render(params, context.owner))
    loop = asyncio.get_running_loop()
    deadline = loop.time() + min(MANIFEST['timeout_ms'] / 1000, MAX_WAIT_SECONDS)
    while True:
        done, _ = await asyncio.wait({task}, timeout=POLL_SECONDS)
        if done:
            break
        if loop.time() > deadline:
            task.add_done_callback(lambda finished: asyncio.ensure_future(_settle(finished, context.owner, job_id, attempt)))
            return {'status': 'still_running', 'job_id': job_id,
                    'hint': '图片还在生成，用 job_status 查进度，不要重复提交'}
        await context.progress('生图进行中…')

    try:
        artifacts = task.result()
    except Exception as exc:
        capability_jobs.fail(context.owner, job_id, attempt, f'生图失败：{_detail(exc)}', 'image_generate_failed')
        return {'error': f'生图失败：{_detail(exc)}', 'code': 'image_generate_failed', 'job_id': job_id}

    record = capability_jobs.finish(context.owner, job_id, attempt, artifacts,
                                    label='图片已生成', backend=params['provider_id'] or 'default',
                                    engine=params['model'] or 'default')
    return agent_jobs.public(record)


async def _settle(task, owner: str, job_id: str, attempt: str) -> None:
    """A timed-out call keeps running; write its outcome so job_status sees it."""
    try:
        artifacts = task.result()
        capability_jobs.finish(owner, job_id, attempt, artifacts, label='图片已生成')
    except Exception as exc:
        capability_jobs.fail(owner, job_id, attempt, f'生图失败：{_detail(exc)}', 'image_generate_failed')
