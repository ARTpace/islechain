"""终端命令与联网访问：只在「完全访问」档位下开放，且每次调用都要用户批准。

工作目录模式（默认）完全不碰这两类能力；档位存在全局 workspace.json 的 access 字段，
和 openhanako 的「完全访问」开关同义。
"""

from __future__ import annotations

import os
import subprocess
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

MAX_OUTPUT = 6000
MAX_BODY = 300_000
DEFAULT_TIMEOUT = 60
MAX_TIMEOUT = 180
FETCH_TIMEOUT = 20


def _require_full_access():
    from routers.ability_packs import access_level

    if access_level() != 'full':
        raise ValueError('当前是工作目录模式；终端与联网需要先在「全局规则」里开启完全访问')


def run_shell(command, cwd='', timeout=DEFAULT_TIMEOUT):
    """执行一条命令，返回退出码和截断后的输出。cwd 为空时用工作目录。"""
    _require_full_access()
    text = str(command or '').strip()
    if not text:
        raise ValueError('命令为空')
    if len(text) > 4000:
        raise ValueError('命令过长')
    try:
        timeout = max(1, min(MAX_TIMEOUT, int(timeout)))
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    workdir = _working_dir(cwd)
    if os.name == 'nt':
        argv = ['powershell', '-NoProfile', '-NonInteractive', '-Command',
                "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + text]
    else:
        argv = ['/bin/sh', '-lc', text]
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    try:
        done = subprocess.run(argv, cwd=str(workdir), capture_output=True, text=True,
                              encoding='utf-8', errors='replace', timeout=timeout, env=env,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('命令超时（%d 秒），已终止' % timeout) from exc
    except (OSError, ValueError) as exc:
        raise ValueError('命令无法执行：%s' % exc) from exc
    stdout = _clip(done.stdout or '')
    stderr = _clip(done.stderr or '')
    return {'cwd': str(workdir), 'exit_code': done.returncode,
            'stdout': stdout, 'stderr': stderr, 'truncated': len(done.stdout or '') > MAX_OUTPUT}


def fetch_url(url, max_chars=8000):
    """抓一个网页/接口，返回文本；只允许 http(s)，不回二进制。"""
    _require_full_access()
    target = str(url or '').strip()
    parts = urlsplit(target)
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        raise ValueError('只支持 http / https 地址')
    if parts.username or parts.password:
        raise ValueError('地址里不要带账号密码')
    request = Request(target, headers={'User-Agent': 'islechain/1.0 (+local)'})
    try:
        with urlopen(request, timeout=FETCH_TIMEOUT) as response:
            raw = response.read(MAX_BODY + 1)
            content_type = response.headers.get_content_type()
            charset = response.headers.get_content_charset() or 'utf-8'
            status = response.status
    except (OSError, ValueError) as exc:
        raise ValueError('抓取失败：%s' % exc) from exc
    if len(raw) > MAX_BODY:
        raw = raw[:MAX_BODY]
    if content_type.startswith('image/') or content_type.startswith('audio/'):
        raise ValueError('这是 %s，不是文本内容' % content_type)
    try:
        text = raw.decode(charset, errors='replace')
    except LookupError:
        text = raw.decode('utf-8', errors='replace')
    try:
        limit = max(500, min(20000, int(max_chars)))
    except (TypeError, ValueError):
        limit = 8000
    return {'url': target, 'status': status, 'content_type': content_type,
            'text': text[:limit], 'truncated': len(text) > limit}


def _working_dir(cwd):
    from routers.ability_packs import access_level
    from core.workspace_files import workspace_root

    if cwd:
        from pathlib import Path

        path = Path(str(cwd)).expanduser()
        if access_level() != 'full':
            raise ValueError('工作目录模式下不能指定命令目录')
        if not path.is_dir():
            raise ValueError('目录不存在：%s' % cwd)
        return path.resolve()
    try:
        return workspace_root()
    except ValueError:
        return os.path.expanduser('~')


def _clip(text):
    value = str(text or '')
    if len(value) <= MAX_OUTPUT:
        return value
    return value[:MAX_OUTPUT] + '\n…（已截断 %d 字符）' % (len(value) - MAX_OUTPUT)
