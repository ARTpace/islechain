"""角色视觉身份的编译接口与参考图存取。

前端与其它工具只认这一份编译结果，不各自拼 prompt / 负面词 / LoRA，
否则换个工具就换一种画法，角色长相守不住。
"""

import io
import re
import uuid

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

import main as _main
from core.persona_visual import context_lines, has_visual, is_active, normalize_visual

router = APIRouter(prefix='/api/packs', tags=['packs'])

MAX_REFS = 3
REF_DIR = 'refs'
_REF_FILE = re.compile(r'^[0-9a-f]{32}\.png$')


def _refs_dir():
    from routers.ability_packs import _library_dir
    return _library_dir() / REF_DIR


def _clean_ref_bytes(raw):
    """把上传图收敛成 768 以内的 PNG，别把 4K 原图塞进角色档案。"""
    from PIL import Image

    with Image.open(io.BytesIO(raw), formats=['PNG', 'JPEG', 'WEBP']) as image:
        if image.width * image.height > 40_000_000:
            raise ValueError('参考图尺寸过大')
        image.thumbnail((768, 768))
        output = io.BytesIO()
        image.convert('RGBA').save(output, format='PNG')
        return output.getvalue()


@router.get('/personas/{name}/visual')
async def read_persona_visual(name: str, request: Request, with_refs: bool = False):
    from routers.ability_packs import read_persona
    from routers.persona_system import _ref_media

    item = await read_persona(name, request)
    visual = normalize_visual(item.get('visual'))
    refs = []
    if with_refs:
        # 参考图按需给：3 张原图转 data URL 有体积，纯文本对话不该付这个代价
        from routers.ability_packs import _library_dir
        refs = [{'url': url, 'name': f'角色参考{index + 1}'}
                for index, url in enumerate(_ref_media(_library_dir(), item.get('ref_images') or []))]
    return {
        'persona_id': item['id'],
        'name': item.get('name') or '',
        'visual': visual,
        'configured': has_visual(visual),
        'active': is_active(visual),
        'refs': refs,
        'ref_count': len([item for item in item.get('ref_images') or [] if isinstance(item, str)]),
        'model': item.get('preferred_image_model') or None,
        # 这里给的是「点名要这个角色时会注入什么」的预览，不受 wants_character 限制
        'context': context_lines(visual, requested=True),
    }


@router.get('/persona-refs/{filename}')
async def read_persona_ref(filename: str, request: Request):
    from routers.ability_packs import _library_dir, _username

    _username(request)
    if not _REF_FILE.match(filename):
        raise HTTPException(404, '参考图不存在')
    path = _library_dir() / REF_DIR / filename
    if not path.is_file():
        raise HTTPException(404, '参考图不存在')
    return FileResponse(path)


@router.post('/personas/{name}/refs')
async def upload_persona_refs(name: str, request: Request, files: list[UploadFile] = File(...)):
    from routers.ability_packs import (
        _persona_file, _persona_overrides, _username, read_persona,
    )

    _username(request)
    item = await read_persona(name, request)
    current = [value for value in item.get('ref_images') or [] if isinstance(value, str)]
    if len(current) + len(files) > MAX_REFS:
        raise HTTPException(422, f'参考图最多 {MAX_REFS} 张')
    folder = _refs_dir()
    folder.mkdir(parents=True, exist_ok=True)
    written, added = [], []
    try:
        for upload in files:
            raw = await upload.read()
            if len(raw) > 8 * 1024 * 1024:
                raise HTTPException(413, '参考图超过 8 MB')
            try:
                png = _clean_ref_bytes(raw)
            except (ValueError, OSError) as exc:
                raise HTTPException(422, '参考图不是可用的图片') from exc
            filename = uuid.uuid4().hex + '.png'
            (folder / filename).write_bytes(png)
            written.append(folder / filename)
            added.append(f'{REF_DIR}/{filename}')
    except Exception:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    refs = current + added
    records = _persona_overrides()
    records[item['id']] = {**item, 'ref_images': refs}
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return {'ref_images': refs}


@router.delete('/personas/{name}/refs/{index}')
async def delete_persona_ref(name: str, index: int, request: Request):
    from routers.ability_packs import (
        _persona_file, _persona_overrides, _username, read_persona,
    )

    _username(request)
    item = await read_persona(name, request)
    refs = [value for value in item.get('ref_images') or [] if isinstance(value, str)]
    if not 0 <= index < len(refs):
        raise HTTPException(404, '参考图不存在')
    removed = refs.pop(index)
    # 只删自己目录里、文件名合规的图；手写进档案的外部路径原样保留
    prefix = REF_DIR + '/'
    if removed.startswith(prefix) and _REF_FILE.match(removed[len(prefix):]):
        (_refs_dir() / removed[len(prefix):]).unlink(missing_ok=True)
    records = _persona_overrides()
    records[item['id']] = {**item, 'ref_images': refs}
    _main.atomic_write_json(_persona_file(), records, ensure_ascii=False, indent=2)
    return {'ref_images': refs}
