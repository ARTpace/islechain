"""系统级桌面控制：截屏、列窗口、切窗口、鼠标键盘。

只服务用户自己的这台 Windows 机器，只在「完全访问」档位下可用：
截屏进 ability-library/desktop/<run>/，点击和按键全部经过坐标、长度、按键白名单校验，
单轮还有动作上限，避免模型空转把桌面点乱。
"""

from __future__ import annotations

import ctypes
import platform
import sys
import time
from pathlib import Path
from urllib.parse import quote

BASE_URL = 'http://127.0.0.1:7000'

MAX_TEXT = 2000
MAX_SHOTS = 30
MAX_ACTIONS = 80
MAX_WINDOWS = 40
MAX_SCROLL = 20

_IS_WINDOWS = sys.platform.startswith('win')

if _IS_WINDOWS:  # pragma: no cover - 平台分支，测试里用桩替换
    from ctypes import wintypes

    user32 = ctypes.WinDLL('user32', use_last_error=True)

    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800

    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002
    KEYEVENTF_UNICODE = 0x0004

    SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
    SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [('dx', wintypes.LONG), ('dy', wintypes.LONG), ('mouseData', wintypes.DWORD),
                    ('dwFlags', wintypes.DWORD), ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [('wVk', wintypes.WORD), ('wScan', wintypes.WORD), ('dwFlags', wintypes.DWORD),
                    ('time', wintypes.DWORD), ('dwExtraInfo', ctypes.c_size_t)]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [('uMsg', wintypes.DWORD), ('wParamL', wintypes.WORD), ('wParamH', wintypes.WORD)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [('mi', _MOUSEINPUT), ('ki', _KEYBDINPUT), ('hi', _HARDWAREINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [('type', wintypes.DWORD), ('u', _INPUTUNION)]
else:  # pragma: no cover
    user32 = None


class DesktopError(RuntimeError):
    """桌面控制失败：参数越界、权限不足、环境不支持。"""


_STATE = {'run': '', 'actions': 0, 'shots': 0}


def available():
    """返回 (是否可用, 原因)。测试环境或非 Windows 直接说清楚，别假装成功。"""
    if not _IS_WINDOWS:
        return False, '桌面控制只支持 Windows 本机'
    try:
        from PIL import ImageGrab  # noqa: F401
    except Exception:
        return False, '缺少 Pillow，装一下 pillow 才能截屏'
    return True, ''


def require_available():
    ok, reason = available()
    if not ok:
        raise DesktopError(reason)


def _require_full_access():
    from routers.ability_packs import access_level
    if access_level() != 'full':
        raise DesktopError('桌面控制只在「完全访问」档位可用；先在全局规则里开启完全访问')


def reset_run(run_id):
    """每轮开始重置计数与截图目录，避免上一轮额度挤占这一轮。"""
    _STATE['run'] = str(run_id or '')
    _STATE['actions'] = 0
    _STATE['shots'] = 0


def _shots_root(library_root=None):
    if library_root:
        return Path(library_root) / 'desktop'
    from routers.ability_packs import _library_dir
    return Path(_library_dir()) / 'desktop'


def _library_dir():
    from routers.ability_packs import _library_dir as library
    return Path(library())


def _spend_action():
    if _STATE['actions'] >= MAX_ACTIONS:
        raise DesktopError('本轮桌面操作已达 %d 次上限；需要继续就再发一条消息' % MAX_ACTIONS)
    _STATE['actions'] += 1
    return _STATE['actions']


def _screen_box():
    if not _IS_WINDOWS:
        raise DesktopError('桌面控制只支持 Windows 本机')
    left = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    top = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    width = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    height = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if width <= 0 or height <= 0:
        raise DesktopError('读不到屏幕尺寸')
    return left, top, width, height


def _guard_point(x, y):
    try:
        px, py = int(x), int(y)
    except (TypeError, ValueError) as exc:
        raise DesktopError('坐标必须是整数') from exc
    left, top, width, height = _screen_box()
    if not (left <= px < left + width and top <= py < top + height):
        raise DesktopError('坐标 (%d, %d) 不在屏幕范围 %d×%d 内' % (px, py, width, height))
    return px, py


# ---- 输入原语（测试里替换这三个函数，就不会真的动鼠标键盘） ----

def _send_unicode(chunk):
    if not _IS_WINDOWS:
        raise DesktopError('桌面控制只支持 Windows 本机')
    units = []
    for ch in chunk:
        code = ord(ch)
        if code > 0xFFFF:
            code -= 0x10000
            units.extend([0xD800 + (code >> 10), 0xDC00 + (code & 0x3FF)])
        else:
            units.append(code)
    size = ctypes.sizeof(_INPUT)
    for unit in units:
        for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP):
            item = _INPUT(type=INPUT_KEYBOARD)
            item.u.ki = _KEYBDINPUT(wVk=0, wScan=unit, dwFlags=flags, time=0, dwExtraInfo=0)
            user32.SendInput(1, ctypes.byref(item), size)


def _send_key(vk, up=False):
    if not _IS_WINDOWS:
        raise DesktopError('桌面控制只支持 Windows 本机')
    item = _INPUT(type=INPUT_KEYBOARD)
    item.u.ki = _KEYBDINPUT(wVk=vk, wScan=0, dwFlags=KEYEVENTF_KEYUP if up else 0, time=0, dwExtraInfo=0)
    user32.SendInput(1, ctypes.byref(item), ctypes.sizeof(_INPUT))


def _send_mouse(flags, dx=0, dy=0, data=0):
    if not _IS_WINDOWS:
        raise DesktopError('桌面控制只支持 Windows 本机')
    user32.mouse_event(flags, int(dx), int(dy), int(data), 0)


# ---- 对外动作 ----

def screenshot():
    _require_full_access()
    require_available()
    if _STATE['shots'] >= MAX_SHOTS:
        raise DesktopError('本轮截图已达 %d 张上限' % MAX_SHOTS)
    folder = _shots_root() / (_STATE['run'] or 'adhoc')
    _STATE['shots'] += 1
    name = 'shot-%02d.png' % _STATE['shots']
    target = folder / name
    try:
        folder.mkdir(parents=True, exist_ok=True)
        from PIL import ImageGrab
        image = ImageGrab.grab(all_screens=True)
        image.save(target, 'PNG', optimize=True)
    except DesktopError:
        raise
    except Exception as exc:
        raise DesktopError('截屏失败：%s' % (str(exc).splitlines()[0][:200] or exc.__class__.__name__)) from exc
    relative = target.relative_to(_library_dir()).as_posix()
    left, top, width, height = _screen_box()
    return {'untrusted': True, 'path': relative, 'shot': name, 'bytes': target.stat().st_size,
            'screen': {'x': left, 'y': top, 'width': width, 'height': height},
            'link': '%s/static/app/workspace-preview.html?browser=%s' % (BASE_URL, quote(relative))}


def windows():
    _require_full_access()
    require_available()
    rows = []

    def handle(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buffer, length + 1)
        title = (buffer.value or '').strip()
        if not title:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        if rect.right - rect.left <= 0 or rect.bottom - rect.top <= 0:
            return True
        rows.append({'handle': int(hwnd), 'title': title[:120],
                     'rect': [rect.left, rect.top, rect.right, rect.bottom],
                     'active': int(user32.GetForegroundWindow()) == int(hwnd)})
        return len(rows) < MAX_WINDOWS

    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(handle)
    user32.EnumWindows(callback, 0)
    return {'windows': rows, 'count': len(rows), 'truncated': len(rows) >= MAX_WINDOWS}


def _match_window(title, handle=None):
    rows = windows()['windows']
    if handle not in (None, ''):
        try:
            wanted = int(handle)
        except (TypeError, ValueError) as exc:
            raise DesktopError('窗口句柄必须是数字') from exc
        for row in rows:
            if row['handle'] == wanted:
                return row
        raise DesktopError('找不到句柄 %d 的窗口；先跑 desktop_windows 看看' % wanted)
    text = str(title or '').strip()
    if not text:
        raise DesktopError('需要窗口标题片段或句柄')
    lowered = text.lower()
    hits = [row for row in rows if lowered in row['title'].lower()]
    if not hits:
        raise DesktopError('没有标题包含「%s」的窗口；先跑 desktop_windows 看看' % text[:40])
    active = [row for row in hits if row['active']]
    return (active or hits)[0]


def activate(title='', handle=None):
    _require_full_access()
    require_available()
    row = _match_window(title, handle)
    _spend_action()
    hwnd = row['handle']
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.2)
    return {'activated': row['title'], 'handle': hwnd}


def click(x, y, button='left', double=False):
    _require_full_access()
    require_available()
    px, py = _guard_point(x, y)
    kind = str(button or 'left').lower()
    if kind not in ('left', 'right', 'middle'):
        raise DesktopError('button 只能是 left/right/middle')
    _spend_action()
    user32.SetCursorPos(px, py)
    time.sleep(0.05)
    down, up = {'left': (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
                'right': (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
                'middle': (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP)}[kind]
    for _ in range(2 if double else 1):
        _send_mouse(down)
        _send_mouse(up)
        time.sleep(0.04)
    return {'clicked': [px, py], 'button': kind, 'double': bool(double)}


NAMED_KEYS = {
    'enter': 0x0D, 'return': 0x0D, 'tab': 0x09, 'esc': 0x1B, 'escape': 0x1B,
    'space': 0x20, 'backspace': 0x08, 'delete': 0x2E, 'insert': 0x2D,
    'up': 0x26, 'down': 0x28, 'left': 0x25, 'right': 0x27,
    'home': 0x24, 'end': 0x23, 'pageup': 0x21, 'pagedown': 0x22,
}
MODIFIERS = {'ctrl': 0x11, 'control': 0x11, 'alt': 0x12, 'shift': 0x10, 'win': 0x5B, 'cmd': 0x5B}
for _index in range(1, 13):
    NAMED_KEYS['f%d' % _index] = 0x6F + _index


def _key_code(token):
    text = str(token or '').strip().lower()
    if not text:
        raise DesktopError('按键为空')
    if text in NAMED_KEYS:
        return NAMED_KEYS[text]
    if text in MODIFIERS:
        return MODIFIERS[text]
    if len(text) == 1 and (text.isalnum() or text in '`-=[]\\;,./\''):
        return ord(text.upper())
    raise DesktopError('不认识的按键「%s」；支持字母数字、enter/tab/esc/方向键/f1-f12 和 ctrl/alt/shift/win 组合' % text[:20])


def press(keys):
    _require_full_access()
    require_available()
    parts = [item for item in str(keys or '').replace(' ', '').split('+') if item]
    if not parts or len(parts) > 4:
        raise DesktopError('按键组合要写成 ctrl+s 这种形式，最多 4 个键')
    codes = [_key_code(item) for item in parts]
    _spend_action()
    for code in codes:
        _send_key(code)
    for code in reversed(codes):
        _send_key(code, up=True)
    return {'pressed': '+'.join(parts).lower()}


def type_text(text, enter=False):
    _require_full_access()
    require_available()
    value = str(text or '')
    if not value:
        raise DesktopError('要输入的文字为空')
    if len(value) > MAX_TEXT:
        raise DesktopError('一次最多输入 %d 个字' % MAX_TEXT)
    _spend_action()
    buffer = []
    for ch in value:
        if ch == '\r':
            continue
        if ch == '\n':
            if buffer:
                _send_unicode(''.join(buffer))
                buffer = []
            _send_key(0x0D)
            _send_key(0x0D, up=True)
            time.sleep(0.02)
            continue
        buffer.append(ch)
    if buffer:
        _send_unicode(''.join(buffer))
    if enter:
        _send_key(0x0D)
        _send_key(0x0D, up=True)
    return {'typed': len(value), 'enter': bool(enter)}


def scroll(amount, x=None, y=None):
    _require_full_access()
    require_available()
    try:
        ticks = int(amount)
    except (TypeError, ValueError) as exc:
        raise DesktopError('滚动量必须是整数') from exc
    if ticks == 0 or abs(ticks) > MAX_SCROLL:
        raise DesktopError('滚动量取 -%d 到 %d，正数向上' % (MAX_SCROLL, MAX_SCROLL))
    _spend_action()
    if x is not None and y is not None:
        px, py = _guard_point(x, y)
        user32.SetCursorPos(px, py)
        time.sleep(0.05)
    _send_mouse(MOUSEEVENTF_WHEEL, 0, 0, ticks * 120)
    return {'scrolled': ticks}


def resolve_shot(relative, library_root=None):
    """解析截图相对路径（desktop/<run>/shot-01.png），只允许桌面截图目录内。"""
    text = str(relative or '').strip().replace('\\', '/')
    if text.startswith('desktop/'):
        text = text[len('desktop/'):]
    root = _shots_root(library_root).resolve()
    target = (root / text).resolve()
    if target != root and root not in target.parents:
        raise DesktopError('截图路径越界')
    if target.suffix.lower() not in {'.png', '.jpg', '.jpeg'}:
        raise DesktopError('只支持图片')
    return target


def call(name, arguments):
    args = arguments or {}
    table = {
        'desktop_screenshot': lambda: screenshot(),
        'desktop_windows': lambda: windows(),
        'desktop_activate': lambda: activate(args.get('title') or '', args.get('handle')),
        'desktop_click': lambda: click(args.get('x'), args.get('y'), args.get('button') or 'left',
                                       bool(args.get('double'))),
        'desktop_type': lambda: type_text(args.get('text'), bool(args.get('enter'))),
        'desktop_key': lambda: press(args.get('keys')),
        'desktop_scroll': lambda: scroll(args.get('amount'), args.get('x'), args.get('y')),
    }
    handler = table.get(name)
    if handler is None:
        raise DesktopError('不支持的桌面动作：%s' % name)
    try:
        return handler()
    except DesktopError:
        raise
    except Exception as exc:  # Windows API 抛的 ctypes 异常统一收口
        raise DesktopError('%s 失败：%s' % (name, str(exc).splitlines()[0][:200])) from exc


def platform_hint():
    return '%s %s' % (platform.system(), platform.release())


# ---- 给工具循环用的 spec / descriptor ----

_SPECS = [
    ('desktop_screenshot',
     '截取当前整块桌面（含所有显示器），返回截图路径和屏幕坐标范围。坐标一律用这个范围里的绝对像素，'
     '动手前先截图看清界面，不要凭空猜坐标。',
     {'type': 'object', 'properties': {}, 'additionalProperties': False}, False),
    ('desktop_windows',
     '列出当前可见的顶层窗口（标题、句柄、矩形、是否在前台）。要操作某个应用之前先列一遍拿到准确标题。',
     {'type': 'object', 'properties': {}, 'additionalProperties': False}, False),
    ('desktop_activate',
     '把某个窗口切到前台。传标题片段或句柄；标题重复时优先已经在台前的那个。',
     {'type': 'object', 'properties': {
         'title': {'type': 'string', 'maxLength': 120, 'description': '窗口标题里的一段文字'},
         'handle': {'type': 'integer', 'description': '窗口句柄，和 title 二选一'}},
      'additionalProperties': False}, True),
    ('desktop_click',
     '在屏幕绝对坐标上点击。坐标必须是截图返回的屏幕范围之内的像素，越界会被拒绝。',
     {'type': 'object', 'properties': {
         'x': {'type': 'integer'}, 'y': {'type': 'integer'},
         'button': {'type': 'string', 'enum': ['left', 'right', 'middle']},
         'double': {'type': 'boolean', 'description': '双击，默认 false'}},
      'required': ['x', 'y'], 'additionalProperties': False}, True),
    ('desktop_type',
     '往当前焦点里输入文字（支持中文）。输入前先 desktop_activate 目标窗口并在输入框上点一下。'
     '不要用来输入密码或密钥。',
     {'type': 'object', 'properties': {
         'text': {'type': 'string', 'minLength': 1, 'maxLength': MAX_TEXT},
         'enter': {'type': 'boolean', 'description': '输完是否按回车'}},
      'required': ['text'], 'additionalProperties': False}, True),
    ('desktop_key',
     '按一个组合键，例如 enter、tab、esc、ctrl+s、ctrl+shift+s、alt+f4。',
     {'type': 'object', 'properties': {'keys': {'type': 'string', 'maxLength': 60}},
      'required': ['keys'], 'additionalProperties': False}, True),
    ('desktop_scroll',
     '滚动鼠标滚轮，正数向上、负数向下。可给 x/y 先把指针移过去。',
     {'type': 'object', 'properties': {
         'amount': {'type': 'integer', 'minimum': -MAX_SCROLL, 'maximum': MAX_SCROLL},
         'x': {'type': 'integer'}, 'y': {'type': 'integer'}},
      'required': ['amount'], 'additionalProperties': False}, True),
]


def tool_keys():
    return {item[0] for item in _SPECS}


async def _handler(name, arguments):
    import asyncio
    try:
        return await asyncio.to_thread(call, name, arguments)
    except DesktopError as exc:
        return {'error': str(exc)}


def tools():
    """产出 (spec, descriptor)：只有桌面控制开关打开时才由 run_model 挂上。"""
    from core.agent_contracts import RiskLevel, SideEffect, ToolDescriptor, ToolMode

    for name, description, schema, mutating in _SPECS:
        spec = {'type': 'function', 'function': {'name': name, 'description': description,
                                                 'parameters': schema}}

        async def handler(arguments, _name=name):
            return await _handler(_name, arguments)

        yield spec, ToolDescriptor(name=name, source='builtin', schema=schema, handler=handler,
                                   risk=RiskLevel.MUTATING if mutating else RiskLevel.READONLY,
                                   side_effect=SideEffect.REVERSIBLE if mutating else SideEffect.NONE,
                                   modes=frozenset({ToolMode.EXECUTE}), timeout_ms=30_000)
