"""image_cutout capability: thin adapter over core.cutout_service.

No business logic here — only argument mapping, waiting, and progress. Backend
choice, approval gates and job persistence all live in the service.
"""
from __future__ import annotations

import asyncio

from core import cutout_service
from core.agent_contracts import RiskLevel, SideEffect

POLL_SECONDS = 1.5

MANIFEST = {
    'name': 'image_cutout',
    'label': '抠图',
    'one_liner': '去背景，输出透明 PNG',
    'description': '对指定图片做背景移除，输出透明 PNG。本地后端不可用时可能改用云端，那种情况需要用户单独授权。',
    'parameters': {
        'type': 'object',
        'properties': {
            'ref': {'type': 'string', 'maxLength': 512,
                    'description': '图片引用，三种之一：artifact:<任务id>、attach:<附件id>、output:<相对路径>；不接受 http 链接'},
            'model': {'type': 'string', 'enum': ['auto', 'birefnet-general-lite', 'isnet-general-use', 'birefnet-general', 'u2net']},
            'target': {'type': 'string', 'maxLength': 200, 'description': 'SAM3 类模型要保留的主体，其他模型忽略'},
            'background': {'type': 'string', 'maxLength': 9, 'default': 'transparent',
                           'description': '输出底色：transparent（默认透明）、white、black 或 #RRGGBB'},
            'retry': {'type': 'boolean', 'default': False, 'description': '同一张图失败后重跑时置 true'},
        },
        'required': ['ref'],
        'additionalProperties': False,
    },
    'risk': RiskLevel.MUTATING,
    'side_effect': SideEffect.REVERSIBLE,
    'may_upload_offsite': True,
    'cost_note': '仅云端后端计费，约 ¥0.002/张，需用户授权',
    'needs_image': True,
    'timeout_ms': 600000,
    'idempotency': 'by_source_hash',
}
NEEDS_APPROVAL_HINT = ('需要用户本人在授权页点击确认（会上传原图到云端）。'
                       '不要替用户声称已同意；用户完成授权后用 job_status 查结果')


def _view(record: dict) -> dict:
    from core import agent_jobs
    view = agent_jobs.public(record)
    if record.get('error') and record.get('status') == 'error':
        view['hint'] = '可换模型或置 retry=true 重跑'
    return view


async def execute(arguments: dict, context) -> dict:
    ref = str(arguments.get('ref') or '').strip()
    if not ref:
        return {'error': '缺少 ref：请传图片引用', 'code': 'bad_ref'}
    params = {'model': arguments.get('model') or 'auto', 'target': arguments.get('target') or '',
              'background': arguments.get('background') or 'transparent'}
    retry = bool(arguments.get('retry'))
    try:
        record = await asyncio.to_thread(cutout_service.submit, ref, params, context.owner, retry)
    except cutout_service.CutoutError as exc:
        return {'error': str(exc), 'code': exc.code}

    state = record.get('status')
    if state == 'done':
        return _view(record)

    loop = asyncio.get_running_loop()
    budget = min(MANIFEST['timeout_ms'] / 1000, 1200)
    deadline = loop.time() + budget
    job_id = record['id']
    task = asyncio.create_task(asyncio.to_thread(cutout_service.run, record, params, context.owner))
    while True:
        done, _ = await asyncio.wait({task}, timeout=POLL_SECONDS)
        if done:
            break
        if loop.time() > deadline:
            return {'status': 'still_running', 'job_id': job_id,
                    'hint': '用 job_status 续查进度，不要重复提交'}
        await context.progress('抠图进行中…')

    try:
        result = task.result()
    except cutout_service.ApprovalRequired as exc:
        return {'status': 'needs_approval', 'job_id': job_id, 'error': str(exc),
                'approve_url': f'/static/cutout-approve.html?job={job_id}',
                'hint': NEEDS_APPROVAL_HINT}
    except cutout_service.CutoutError as exc:
        return {'error': str(exc), 'code': exc.code, 'job_id': job_id}
    except Exception as exc:  # a broken backend must surface as a readable error
        return {'error': f'抠图失败：{exc}', 'code': 'cutout_failed', 'job_id': job_id}
    return _view(result)
