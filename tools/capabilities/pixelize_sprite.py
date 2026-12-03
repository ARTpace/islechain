"""pixelize_sprite capability: image → pixel-art SVG (plus an 8× preview PNG).

Reuses the same helpers as `tools/pixelize.py` (edge flood-fill, median-cut
quantize, row-merged <rect> output) but runs in-process so both the page and the
agent get identical output. Purely local: nothing leaves the machine.
"""
from __future__ import annotations

import asyncio
import io
import re
from pathlib import Path

from core import agent_jobs, capability_jobs, cutout_service
from core.agent_contracts import RiskLevel, SideEffect

DEFAULT_GRID = '48x56'
GRID_RE = re.compile(r'^\s*(\d{1,3})\s*[x×]\s*(\d{1,3})\s*$')

MANIFEST = {
    'name': 'pixelize_sprite',
    'label': '像素化',
    'one_liner': '图片转像素风 SVG 精灵',
    'description': '把立绘/插画转成像素风：自动去纯色底、裁到内容边界、按网格降采样、限色量化，输出 SVG（可带 8 倍预览 PNG）。全程本地计算，不联网、不计费。',
    'parameters': {
        'type': 'object',
        'properties': {
            'ref': {'type': 'string', 'maxLength': 512,
                    'description': '图片引用：artifact:<任务id>、attach:<附件id> 或 output:<相对路径>；不接受 http 链接'},
            'grid': {'type': 'string', 'default': DEFAULT_GRID, 'maxLength': 16,
                     'description': '像素网格，形如 48x56、64x64；单边 8–128'},
            'colors': {'type': 'integer', 'minimum': 2, 'maximum': 32, 'default': 18,
                       'description': '调色板颜色数，越少越像老游戏'},
            'preview': {'type': 'boolean', 'default': True, 'description': '是否额外输出 8 倍预览 PNG'},
        },
        'required': ['ref'],
        'additionalProperties': False,
    },
    'risk': RiskLevel.MUTATING,
    'side_effect': SideEffect.REVERSIBLE,
    'may_upload_offsite': False,
    'cost_note': '本地计算，不联网、不计费',
    'needs_image': True,
    'timeout_ms': 180000,
    'idempotency': 'by_source_hash',
}


def pixel_dir(owner: str) -> tuple[Path, str]:
    """Canonical media dir (output/<account>/image/<feature>/<date>), not a bare folder.

    Saving outside the registry layout gets relocated by the media migration later,
    which leaves the URL in the job record pointing at a file that no longer exists.
    """
    from core import media_paths
    directory, prefix = media_paths.resolve_media_dir(
        owner=agent_jobs.account_name(owner), feature='像素化', kind='image', ext='.svg')
    return Path(directory), prefix


def _grid(value: str) -> tuple[int, int]:
    match = GRID_RE.match(str(value or DEFAULT_GRID))
    if not match:
        raise cutout_service.CutoutError('grid 形如 48x56，单边 8–128')
    gw, gh = int(match.group(1)), int(match.group(2))
    if not (8 <= gw <= 128 and 8 <= gh <= 128):
        raise cutout_service.CutoutError('grid 单边需在 8–128 之间')
    return gw, gh


def _render(data: bytes, grid: tuple[int, int], colors: int, preview: bool) -> dict:
    """Same steps as tools/pixelize.py main(), minus the CLI."""
    from PIL import Image

    from tools import pixelize

    gw, gh = grid
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert('RGBA')
    image = pixelize.strip_background(image)
    box = image.getbbox()
    if box is None:
        raise cutout_service.CutoutError('图片是空的，没有可像素化的内容')
    content = image.crop(box)
    scale = min((gw - 4) / content.width, (gh - 4) / content.height)
    nw, nh = max(1, round(content.width * scale)), max(1, round(content.height * scale))
    canvas = Image.new('RGBA', (gw, gh), (0, 0, 0, 0))
    canvas.paste(content.resize((nw, nh), Image.LANCZOS), ((gw - nw) // 2, (gh - nh) // 2))
    pixels = pixelize.quantize(canvas, int(colors))
    svg, hexes = pixelize.to_svg(pixels)

    preview_png = b''
    if preview:
        big = pixels.resize((gw * 8, gh * 8), Image.NEAREST)
        flat = Image.new('RGBA', big.size, (26, 27, 32, 255))
        flat.alpha_composite(big)
        buffer = io.BytesIO()
        flat.convert('RGB').save(buffer, 'PNG', optimize=True)
        preview_png = buffer.getvalue()
    return {'svg': svg.encode('utf-8'), 'preview': preview_png,
            'palette': hexes, 'grid': f'{gw}x{gh}'}


def _save(owner: str, job_id: str, attempt: str, rendered: dict) -> list[dict]:
    directory, prefix = pixel_dir(owner)
    stem = f'{job_id[:16]}_{attempt[:8]}'
    artifacts = []
    (directory / f'{stem}.svg').write_bytes(rendered['svg'])
    artifacts.append({'url': f'{prefix}/{stem}.svg', 'kind': 'image/svg+xml',
                      'meta': {'grid': rendered['grid'], 'colors': len(rendered['palette'])}})
    if rendered['preview']:
        (directory / f'{stem}.png').write_bytes(rendered['preview'])
        artifacts.append({'url': f'{prefix}/{stem}.png', 'kind': 'image/png',
                          'meta': {'preview': True, 'scale': 8}})
    return artifacts


def _params(arguments: dict) -> tuple[str, dict]:
    ref = str(arguments.get('ref') or '').strip()
    if not ref:
        raise cutout_service.RefError('缺少 ref：请传图片引用')
    grid = _grid(arguments.get('grid') or DEFAULT_GRID)
    colors = arguments.get('colors')
    colors = 18 if colors is None else int(colors)
    if not 2 <= colors <= 32:
        raise cutout_service.CutoutError('colors 需在 2–32 之间')
    preview = bool(arguments.get('preview', True))
    return ref, {'grid': f'{grid[0]}x{grid[1]}', 'colors': colors, 'preview': preview}


def execute_sync(ref: str, params: dict, owner: str, retry: bool = False) -> dict:
    data = cutout_service.resolve_ref(ref, owner)
    record, created = capability_jobs.submit(owner, MANIFEST['name'],
                                             f'{agent_jobs.source_hash(data)}|{ref}', params,
                                             ref=cutout_service._normalized_ref(ref, owner), retry=retry)
    job_id, attempt = record['id'], record['attempt']
    if record.get('status') == 'done' and not created:
        return agent_jobs.public(record)
    try:
        rendered = _render(data, _grid(params['grid']), params['colors'], params['preview'])
        record = capability_jobs.finish(owner, job_id, attempt, _save(owner, job_id, attempt, rendered),
                                        label='像素化完成', backend='local',
                                        engine=f"builtin/{params['grid']}/{params['colors']}色")
    except cutout_service.CutoutError as exc:
        capability_jobs.fail(owner, job_id, attempt, str(exc), exc.code)
        raise
    except Exception as exc:
        capability_jobs.fail(owner, job_id, attempt, f'像素化失败：{exc}', 'pixelize_failed')
        raise cutout_service.CutoutError(f'像素化失败：{exc}') from exc
    return agent_jobs.public(record)


async def execute(arguments: dict, context) -> dict:
    try:
        ref, params = _params(arguments)
        await context.progress('像素化处理中…')
        result = await asyncio.to_thread(execute_sync, ref, params, context.owner,
                                         bool(arguments.get('retry')))
    except cutout_service.CutoutError as exc:
        return {'error': str(exc), 'code': exc.code}
    except Exception as exc:
        return {'error': f'像素化失败：{exc}', 'code': 'pixelize_failed'}
    return result


__all__ = ['MANIFEST', 'execute', 'execute_sync', 'pixel_dir']
