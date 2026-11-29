"""把角色草稿写进 PNG 的 tEXt，并去掉密钥和绝对路径。"""

import json
import struct
import zlib

from core.persona_runtime import strip_handoff

KEYWORD = 'islechain_persona_v1'
_PNG = b'\x89PNG\r\n\x1a\n'


def embed(png, payload):
    if not png.startswith(_PNG):
        raise ValueError('不是 PNG')
    payload = strip_handoff(payload)
    chunk = _text_chunk(json.dumps(payload, ensure_ascii=False))
    end = png.rfind(b'IEND')
    if end < 4:
        raise ValueError('PNG 缺少 IEND')
    start = end - 4
    return png[:start] + chunk + png[start:]


def extract(png):
    if not png.startswith(_PNG):
        raise ValueError('不是 PNG')
    pos = 8
    while pos + 8 <= len(png):
        length = struct.unpack('>I', png[pos:pos + 4])[0]
        kind = png[pos + 4:pos + 8]
        data = png[pos + 8:pos + 8 + length]
        pos += 12 + length
        if kind == b'tEXt' and data.startswith(KEYWORD.encode('latin1') + b'\x00'):
            return json.loads(data.split(b'\x00', 1)[1].decode('utf-8'))
        if kind == b'IEND':
            break
    raise ValueError('没有角色卡数据')


def _text_chunk(text):
    data = KEYWORD.encode('latin1') + b'\x00' + text.encode('utf-8')
    crc = zlib.crc32(b'tEXt' + data) & 0xffffffff
    return struct.pack('>I', len(data)) + b'tEXt' + data + struct.pack('>I', crc)


def blank_png():
    """1×1 透明 PNG，供导出和测试。"""
    raw = b'\x00\x00\x00\x00\x00'
    compressed = zlib.compress(raw)
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    ihdr = struct.pack('>IIBBBBB', 1, 1, 8, 6, 0, 0, 0)
    return _PNG + chunk(b'IHDR', ihdr) + chunk(b'IDAT', compressed) + chunk(b'IEND', b'')
