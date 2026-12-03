"""交互式浏览器：Playwright 驱动的受控窗口，供 Agent 打开页面、读取、点击、填表、截图。

设计取舍：对齐 openhanako 的「受控窗口 + 人工接管」语义，但没有引入额外 MCP 服务，
直接用项目已依赖的 playwright（requirements.txt 里已有）。所有调用串行，一个进程只维持一个会话，
闲置 15 分钟自动关掉，避免留下后台 Chromium。
"""

import asyncio
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import quote

MAX_TEXT = 8000
MAX_ELEMENTS = 60
MAX_SHOTS = 40
IDLE_SECONDS = 900
NAV_TIMEOUT_MS = 20_000
ACTION_TIMEOUT_MS = 10_000
VIEWPORT = {'width': 1280, 'height': 860}
BASE_URL = 'http://127.0.0.1:7000'

# 页面出现这些字样时，认为需要用户亲自接管（登录、验证码、二次验证）。
_TAKEOVER_HINTS = ('登录', '登入', '请先登录', '验证码', '二次验证', '双重验证',
                   'log in', 'sign in', 'login', 'captcha', 'verify your', 'two-factor', '2fa', 'one-time code')

_ELEMENT_JS = """() => {
  document.querySelectorAll('[data-isle-idx]').forEach(el => el.removeAttribute('data-isle-idx'));
  const nodes = document.querySelectorAll('a[href], button, input, textarea, select, summary, [role="button"], [role="link"], [contenteditable="true"]');
  const out = [];
  let index = 0;
  for (const el of nodes) {
    if (out.length >= 60) break;
    const rect = el.getBoundingClientRect();
    if (rect.width < 2 || rect.height < 2) continue;
    const style = window.getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0) continue;
    if (el.disabled) continue;
    const label = (el.innerText || el.value || el.getAttribute('aria-label')
      || el.getAttribute('placeholder') || el.getAttribute('title') || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
    const item = {idx: index, tag: el.tagName.toLowerCase()};
    if (label) item.label = label;
    if (el.id) item.id = el.id;
    const name = el.getAttribute('name'); if (name) item.name = name;
    const type = el.getAttribute('type'); if (type) item.type = type;
    const role = el.getAttribute('role'); if (role) item.role = role;
    el.setAttribute('data-isle-idx', String(index));
    out.push(item);
    index += 1;
  }
  return out;
}"""

_TEXT_JS = "() => { const t = document.body ? (document.body.innerText || '') : ''; return t.replace(/\\n{3,}/g, '\\n\\n').trim(); }"


class BrowserError(ValueError):
    """可展示给用户的浏览器错误。"""


class _Session:
    __slots__ = ('playwright', 'browser', 'context', 'page', 'run_id', 'shots', 'touched', 'loop')

    def __init__(self, playwright, browser, context, page):
        self.playwright = playwright
        self.browser = browser
        self.context = context
        self.page = page
        self.run_id = uuid.uuid4().hex[:8]
        self.shots = 0
        self.touched = time.monotonic()
        self.loop = asyncio.get_running_loop()


_session = None            # type: _Session | None
_locks = {}                # 每个事件循环一把锁，测试和服务器各用各的


def _lock():
    loop = asyncio.get_running_loop()
    key = id(loop)
    lock = _locks.get(key)
    if lock is None:
        lock = _locks[key] = asyncio.Lock()
    return lock


def require_full_access():
    """浏览器操作只在完全访问档位出现，跟 openhanako 的权限分级一致。"""
    from routers.ability_packs import access_level
    if access_level() != 'full':
        raise BrowserError('浏览器操作只在「完全访问」档位可用；先在全局规则里开启完全访问')


def shots_root(library_root=None):
    if library_root:
        return Path(library_root) / 'browser'
    from routers.ability_packs import _library_dir
    return Path(_library_dir()) / 'browser'


def _library_dir():
    from routers.ability_packs import _library_dir as library
    return Path(library())


def _headless():
    return os.environ.get('ISLECHAIN_BROWSER_HEADLESS', '0').strip() == '1'


def _short(exc):
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else ''
    return text[:200] or exc.__class__.__name__


def _guard_address(url):
    text = str(url or '').strip()
    if not text:
        raise BrowserError('需要要打开的网址')
    if len(text) > 2048:
        raise BrowserError('网址过长')
    if not re.match(r'^https?://', text, re.I):
        raise BrowserError('只支持 http/https 网址')
    from urllib.parse import urlsplit
    parts = urlsplit(text)
    if not parts.hostname:
        raise BrowserError('网址缺少主机名')
    if parts.username or parts.password:
        raise BrowserError('不处理带账号密码的网址')
    return text


def _selector(value):
    text = str(value or '').strip()
    if not text:
        raise BrowserError('需要选择器，或快照里给出的 @序号')
    if len(text) > 500:
        raise BrowserError('选择器过长')
    if re.fullmatch(r'@\d{1,3}', text):
        return '[data-isle-idx="%s"]' % text[1:]
    return text


async def _ensure_page():
    global _session
    from playwright.async_api import async_playwright

    now = time.monotonic()
    if _session is not None and _session.loop is not asyncio.get_running_loop():
        # playwright 的会话绑定在原事件循环上；换了循环只能直接丢弃（测试里 asyncio.run 会走到这里）
        global_drop()
    if _session is not None:
        page, browser = _session.page, _session.browser
        alive = page is not None and not page.is_closed() and browser is not None and browser.is_connected()
        if not alive:
            await _drop()
        elif now - _session.touched > IDLE_SECONDS:
            await _drop()

    if _session is None:
        playwright = await async_playwright().start()
        try:
            browser = await playwright.chromium.launch(headless=_headless())
            context = await browser.new_context(viewport=VIEWPORT, locale='zh-CN')
            page = await context.new_page()
            page.set_default_timeout(ACTION_TIMEOUT_MS)
        except Exception as exc:  # 启动失败不能让会话残留在半开状态
            await playwright.stop()
            raise BrowserError('浏览器启动失败：%s' % _short(exc)) from exc
        _session = _Session(playwright, browser, context, page)
    _session.touched = time.monotonic()
    return _session.page


def global_drop():
    """丢掉会话引用但不再 await 关闭：原事件循环已经不存在，强行关闭只会抛异常。"""
    global _session
    _session = None


async def _drop():
    global _session
    session, _session = _session, None
    if session is None:
        return
    for close in (session.context.close, session.browser.close, session.playwright.stop):
        try:
            await close()
        except Exception:
            continue


async def _active_page():
    loop = asyncio.get_running_loop()
    if _session is None or _session.loop is not loop or _session.page is None or _session.page.is_closed():
        raise BrowserError('还没有打开页面，先用 browser_open 打开一个网址')
    _session.touched = time.monotonic()
    return _session.page


async def _settle(page):
    try:
        await page.wait_for_load_state('domcontentloaded')
    except Exception:
        pass
    await page.wait_for_timeout(200)


async def _page_state(page):
    try:
        title = await page.title()
    except Exception:
        title = ''
    try:
        text = (await page.evaluate(_TEXT_JS)) or ''
    except Exception:
        text = ''
    lowered = (title + '\n' + text[:4000]).casefold()
    needs_user = any(hint.casefold() in lowered for hint in _TAKEOVER_HINTS)
    return {
        'untrusted': True,
        'url': page.url,
        'title': title[:200],
        'needs_user': needs_user,
        'hint': '页面出现登录或验证提示，需要你先在受控窗口里处理，处理完再让我继续' if needs_user else '',
    }


async def open_page(url):
    require_full_access()
    address = _guard_address(url)
    async with _lock():
        page = await _ensure_page()
        try:
            await page.goto(address, wait_until='domcontentloaded', timeout=NAV_TIMEOUT_MS)
        except Exception as exc:
            raise BrowserError('打开页面失败：%s' % _short(exc)) from exc
        await _settle(page)
        return await _page_state(page)


async def snapshot(max_chars=MAX_TEXT):
    require_full_access()
    limit = max(500, min(int(max_chars or MAX_TEXT), 20_000))
    async with _lock():
        page = await _active_page()
        try:
            text = (await page.evaluate(_TEXT_JS)) or ''
            elements = await page.evaluate(_ELEMENT_JS)
        except Exception as exc:
            raise BrowserError('读取页面失败：%s' % _short(exc)) from exc
        state = await _page_state(page)
        state.update({
            'text': text[:limit],
            'truncated': len(text) > limit,
            'elements': elements[:MAX_ELEMENTS],
            'elements_truncated': len(elements) > MAX_ELEMENTS,
        })
        return state


async def click(selector):
    require_full_access()
    target = _selector(selector)
    async with _lock():
        page = await _active_page()
        try:
            await page.click(target, timeout=ACTION_TIMEOUT_MS)
        except Exception as exc:
            raise BrowserError('点击失败（元素不存在或被遮挡）：%s' % _short(exc)) from exc
        await _settle(page)
        return await _page_state(page)


async def type_text(selector, text, enter=False):
    require_full_access()
    target = _selector(selector)
    value = str(text or '')
    if len(value) > 4000:
        raise BrowserError('输入内容最多 4000 字')
    async with _lock():
        page = await _active_page()
        try:
            await page.fill(target, value, timeout=ACTION_TIMEOUT_MS)
            if enter:
                await page.press(target, 'Enter')
        except Exception as exc:
            raise BrowserError('输入失败（元素不存在或不可编辑）：%s' % _short(exc)) from exc
        await _settle(page)
        return await _page_state(page)


async def screenshot():
    require_full_access()
    async with _lock():
        page = await _active_page()
        session = _session
        if session is None:
            raise BrowserError('还没有打开页面')
        if session.shots >= MAX_SHOTS:
            raise BrowserError('本次会话截图已达 %d 张上限' % MAX_SHOTS)
        session.shots += 1
        folder = shots_root() / session.run_id
        try:
            folder.mkdir(parents=True, exist_ok=True)
            name = 'shot-%02d.png' % session.shots
            target = folder / name
            await page.screenshot(path=str(target), full_page=False)
        except Exception as exc:  # 统一转成可展示错误
            raise BrowserError('截图失败：%s' % _short(exc)) from exc
        relative = target.relative_to(_library_dir()).as_posix()
        return {
            'untrusted': True,
            'url': page.url,
            'shot': name,
            'path': relative,
            'bytes': target.stat().st_size,
            'link': '%s/static/app/workspace-preview.html?browser=%s' % (BASE_URL, quote(relative)),
        }


async def call(name, arguments):
    """按工具名分发；找不到就报错，避免静默成功。"""
    arguments = arguments or {}
    if name == 'browser_open':
        return await open_page(arguments.get('url') or '')
    if name == 'browser_snapshot':
        return await snapshot(arguments.get('max_chars') or MAX_TEXT)
    if name == 'browser_click':
        return await click(arguments.get('selector') or '')
    if name == 'browser_type':
        return await type_text(arguments.get('selector') or '', arguments.get('text') or '',
                               bool(arguments.get('enter')))
    if name == 'browser_screenshot':
        return await screenshot()
    raise BrowserError('未知的浏览器工具：%s' % name)


def resolve_shot(relative, library_root=None):
    """解析截图相对路径（browser/<run>/shot-01.png），只允许截图目录内。"""
    text = str(relative or '').strip().replace('\\', '/')
    if text.startswith('browser/'):
        text = text[len('browser/'):]
    root = shots_root(library_root).resolve()
    target = (root / text).resolve()
    if target != root and root not in target.parents:
        raise BrowserError('截图路径越界')
    if target.suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
        raise BrowserError('只支持图片')
    return target


async def shutdown():
    """进程退出或测试收尾时调用。"""
    async with _lock():
        await _drop()
