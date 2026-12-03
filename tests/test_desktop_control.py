"""桌面控制的参数校验与截图落盘：不真的动鼠标键盘，全部用桩。"""

import json

import pytest

from core import desktop_control as dc


@pytest.fixture()
def armed(monkeypatch):
    monkeypatch.setattr(dc, '_require_full_access', lambda: None)
    monkeypatch.setattr(dc, 'require_available', lambda: None)
    monkeypatch.setattr(dc, '_screen_box', lambda: (0, 0, 1920, 1080))
    dc.reset_run('test-run')
    return dc


def test_available_reports_reason():
    ok, reason = dc.available()
    assert isinstance(ok, bool)
    if not ok:
        assert reason


def test_guard_point_rejects_outside(armed):
    assert dc._guard_point(10, 20) == (10, 20)
    with pytest.raises(dc.DesktopError):
        dc._guard_point(1920, 20)
    with pytest.raises(dc.DesktopError):
        dc._guard_point(-1, 20)
    with pytest.raises(dc.DesktopError):
        dc._guard_point('abc', 20)


def test_click_rejects_bad_button(armed, monkeypatch):
    monkeypatch.setattr(dc, '_send_mouse', lambda *a, **k: None)
    monkeypatch.setattr(dc, 'user32', type('U', (), {'SetCursorPos': staticmethod(lambda x, y: 1)})())
    monkeypatch.setattr('time.sleep', lambda *_: None)
    with pytest.raises(dc.DesktopError):
        dc.click(10, 10, button='thumb')
    with pytest.raises(dc.DesktopError):
        dc.click(9999, 10)


def test_press_rejects_unknown_key(armed, monkeypatch):
    monkeypatch.setattr(dc, '_send_key', lambda vk, up=False: None)
    with pytest.raises(dc.DesktopError):
        dc.press('ctrl+不存在的键')
    with pytest.raises(dc.DesktopError):
        dc.press('ctrl+alt+shift+win+s')   # 5 段
    assert dc.press('Ctrl+S')['pressed'] == 'ctrl+s'
    assert dc.press('enter')['pressed'] == 'enter'
    assert dc.press('f5')['pressed'] == 'f5'


def test_type_text_limits(armed, monkeypatch):
    monkeypatch.setattr(dc, '_send_unicode', lambda chunk: None)
    monkeypatch.setattr(dc, '_send_key', lambda vk, up=False: None)
    with pytest.raises(dc.DesktopError):
        dc.type_text('')
    with pytest.raises(dc.DesktopError):
        dc.type_text('x' * (dc.MAX_TEXT + 1))
    assert dc.type_text('你好\n第二行', enter=True)['typed'] == 6


def test_scroll_range(armed, monkeypatch):
    monkeypatch.setattr(dc, '_send_mouse', lambda *a, **k: None)
    with pytest.raises(dc.DesktopError):
        dc.scroll(0)
    with pytest.raises(dc.DesktopError):
        dc.scroll(dc.MAX_SCROLL + 1)
    assert dc.scroll(-3)['scrolled'] == -3


def test_action_quota(armed, monkeypatch):
    monkeypatch.setattr(dc, '_send_key', lambda vk, up=False: None)
    for _ in range(dc.MAX_ACTIONS):
        dc.press('tab')
    with pytest.raises(dc.DesktopError):
        dc.press('tab')


def test_screenshot_writes_png(armed, monkeypatch, tmp_path):
    folder = tmp_path / 'desktop'
    monkeypatch.setattr(dc, '_shots_root', lambda library_root=None: folder)
    monkeypatch.setattr(dc, '_library_dir', lambda: tmp_path)

    class FakeImage:
        def save(self, path, fmt=None, optimize=False):
            from pathlib import Path
            Path(path).write_bytes(b'\x89PNG\r\n\x1a\n')

    import PIL.ImageGrab as grab
    monkeypatch.setattr(grab, 'grab', lambda all_screens=False: FakeImage())

    shot = dc.screenshot()
    assert shot['path'].startswith('desktop/')
    assert (tmp_path / shot['path']).is_file()
    assert shot['screen']['width'] == 1920
    targets = []
    for _ in range(dc.MAX_SHOTS - 1):
        targets.append(dc.screenshot()['path'])
    with pytest.raises(dc.DesktopError):
        dc.screenshot()


def test_resolve_shot_rejects_escape(tmp_path, monkeypatch):
    monkeypatch.setattr(dc, '_shots_root', lambda library_root=None: tmp_path / 'desktop')
    (tmp_path / 'desktop' / 'run').mkdir(parents=True)
    (tmp_path / 'desktop' / 'run' / 'shot-01.png').write_bytes(b'x')
    assert dc.resolve_shot('desktop/run/shot-01.png') == (tmp_path / 'desktop' / 'run' / 'shot-01.png')
    with pytest.raises(dc.DesktopError):
        dc.resolve_shot('../../secret.png')
    with pytest.raises(dc.DesktopError):
        dc.resolve_shot('run/notes.txt')


def test_call_unknown_action(armed):
    with pytest.raises(dc.DesktopError):
        dc.call('desktop_teleport', {})


def test_tools_schema_shape():
    rows = list(dc.tools())
    names = [spec['function']['name'] for spec, _ in rows]
    assert names == ['desktop_screenshot', 'desktop_windows', 'desktop_activate', 'desktop_click',
                     'desktop_type', 'desktop_key', 'desktop_scroll']
    for spec, descriptor in rows:
        json.dumps(spec)
        assert descriptor.name == spec['function']['name']
        assert spec['function']['parameters']['type'] == 'object'
        assert descriptor.source == 'builtin'
