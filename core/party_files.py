"""Local file organization with an explicit, persisted preview."""

import codecs
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from pathlib import Path
from threading import Lock
from uuid import uuid4

from core.user_paths import user_data_dir


GROUPS = {
    '图片': {'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp', '.svg', '.heic'},
    '文档': {'.txt', '.pdf', '.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.md', '.csv'},
    '安装包': {'.exe', '.msi', '.msix', '.dmg', '.pkg', '.deb'},
    '压缩包': {'.zip', '.rar', '.7z', '.tar', '.gz', '.bz2'},
    '音视频': {'.mp4', '.mov', '.mkv', '.webm', '.mp3', '.wav', '.flac'},
}

TEXT_EXTENSIONS = frozenset({'.txt', '.md', '.csv', '.json'})
MAX_FILE_INPUTS = 8
MAX_FILE_CHARS = 4000
MAX_REPORT_CHARS = 12000
_SENSITIVE_NAME = re.compile(r'credentials?|secrets?|password|api[_-]?(?:keys?|providers)|tokens?|private[_-]?key', re.I)
_PRIVATE_DATA_DIRS = frozenset({'accounts', 'agent-runs', 'conversations', 'logs', 'backups'})
_PRIVATE_DATA_FILES = frozenset({'users.json', 'global_config.json', 'auto-memory.json'})
_WINDOWS_DEVICE = re.compile(r'^(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)', re.I)
_FILE_MUTATION_LOCK = Lock()


def _linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _fingerprint(info):
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _identity(info):
    return [info.st_dev, info.st_ino]


def _existing(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def folder(value):
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise ValueError('请输入本机文件夹的绝对路径')
    if '..' in path.parts:
        raise ValueError('请选择明确的本机文件夹路径')
    if path.anchor.startswith(('\\\\', '//')):
        raise ValueError('请选择本机磁盘上的文件夹')
    for part in (*reversed(path.parents), path):
        info = part.lstat()
        if _linked(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError('所选路径必须是普通本机文件夹')
    if path == Path(path.anchor):
        raise ValueError('请选择要整理的子文件夹')
    return path


def scan(value):
    root = folder(value)
    _check_selected_scope(root, ())
    files = []
    with os.scandir(root) as entries:
        for entry in entries:
            # DirEntry.stat leaves st_ino and st_dev unset on Windows.
            try:
                info = Path(entry.path).lstat()
            except FileNotFoundError:
                continue
            if _linked(info) or not stat.S_ISREG(info.st_mode):
                continue
            suffix = Path(entry.name).suffix.lower()
            group = next((name for name, extensions in GROUPS.items() if suffix in extensions), '')
            if group:
                files.append({'name': entry.name, 'group': group, 'identity': _fingerprint(info)})
            if len(files) > 200:
                raise ValueError('本次可整理文件超过 200 个，请选择范围更小的目录')
    return {'root_identity': _identity(root.stat()), 'files': sorted(files, key=lambda item: item['name'].casefold())}


def _root(value, snapshot):
    root = folder(value)
    if _identity(root.stat()) != snapshot['root_identity']:
        raise ValueError('文件夹已变更，请重新扫描')
    return root


def _input_name(name):
    if (not name or name.startswith('.') or name.endswith((' ', '.')) or len(name) > 200
            or any(char in '<>:"/\\|?*' or ord(char) < 32 for char in name)
            or _SENSITIVE_NAME.search(name) or _WINDOWS_DEVICE.match(name)):
        raise ValueError('请选择不含账号凭据的普通文件名')
    return name


def _check_selected_scope(root, names):
    data = Path(user_data_dir()).resolve()
    legacy = Path(__file__).resolve().parents[1] / 'data'
    root = root.resolve()
    for base in (data, legacy):
        if root.is_relative_to(base):
            parts = root.relative_to(base).parts
            if ((parts and parts[0].casefold() in _PRIVATE_DATA_DIRS)
                    or any(name.casefold() in _PRIVATE_DATA_FILES for name in names)):
                raise ValueError('选定文件位于应用私有数据中，请选择项目资料')


def authorize_inputs(value, names):
    from core.document_extract import DOCUMENT_EXTENSIONS

    root = folder(value)
    if any(part.startswith('.') or _SENSITIVE_NAME.search(part) for part in root.parts[1:]):
        raise ValueError('请使用单独的资料文件夹')
    names = [_input_name(name) for name in names]
    _check_selected_scope(root, names)
    if not 1 <= len(names) <= MAX_FILE_INPUTS or len({name.casefold() for name in names}) != len(names):
        raise ValueError(f'请选择 1 至 {MAX_FILE_INPUTS} 个不同的文件')
    snapshot = {'root_identity': _identity(root.stat()), 'files': []}
    with _pinned_root(root, snapshot) as (root, directory_fd):
        for name in names:
            if Path(name).suffix.lower() not in TEXT_EXTENSIONS | DOCUMENT_EXTENSIONS:
                raise ValueError(f'不支持的文件格式：{name}')
            info = (root / name).lstat() if directory_fd is None else os.stat(
                name, dir_fd=directory_fd, follow_symlinks=False,
            )
            if _linked(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError(f'请选择原始普通文件：{name}')
            snapshot['files'].append({'name': name, 'identity': _fingerprint(info)})
    return {'root': str(root), 'mode': 'report', 'snapshot': snapshot}


@contextmanager
def _windows_handle(path, *, directory):
    import ctypes as c
    from ctypes import wintypes as w

    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
    kernel.CreateFileW.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.GetFileInformationByHandleEx.argtypes = [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]
    # OPEN_REPARSE_POINT ensures the opened object itself can be checked. Deny
    # delete sharing so authorized ancestors cannot be swapped while in use.
    flags = 0x00200000 | (0x02000000 if directory else 0)
    handle = kernel.CreateFileW(str(path), 0 if directory else 0x80000000, 3 if directory else 1,
                                None, 3, flags, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        attributes = (w.DWORD * 2)()
        if not kernel.GetFileInformationByHandleEx(handle, 9, attributes, c.sizeof(attributes)):
            raise c.WinError(c.get_last_error())
        if attributes[0] & stat.FILE_ATTRIBUTE_REPARSE_POINT or bool(attributes[0] & 0x10) != directory:
            raise ValueError('所选路径类型已变化')
        yield handle
    finally:
        kernel.CloseHandle(handle)


@contextmanager
def _pinned_root(value, snapshot):
    root = _root(value, snapshot)
    with ExitStack() as stack:
        if os.name == 'nt':
            for path in (*reversed(root.parents), root):
                stack.enter_context(_windows_handle(path, directory=True))
            _root(root, snapshot)
            yield root, None
        else:
            fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            stack.callback(os.close, fd)
            if _identity(os.fstat(fd)) != snapshot['root_identity']:
                raise ValueError('文件夹已变更，请重新选择')
            yield root, fd


@contextmanager
def _report_source(root, directory_fd, name):
    if directory_fd is None:
        # Open a checked Windows handle first and retain its no-delete/no-write
        # share lease while reading via Python's buffered stream.
        with _windows_handle(root / name, directory=False), (root / name).open('rb') as stream:
            yield stream, (root / name).lstat()
    else:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(name, flags, dir_fd=directory_fd), 'rb') as stream:
            yield stream, os.fstat(stream.fileno())


def read_report_inputs(value, snapshot):
    from core.document_extract import DOCUMENT_EXTENSIONS, MAX_DOCUMENT_BYTES, extract_document

    inputs = []
    with _pinned_root(value, snapshot) as (root, directory_fd):
        _check_selected_scope(root, [item['name'] for item in snapshot['files']])
        for item in snapshot['files']:
            name = _input_name(item['name'])
            suffix = Path(name).suffix.lower()
            if suffix not in TEXT_EXTENSIONS | DOCUMENT_EXTENSIONS:
                raise ValueError(f'不支持的文件格式：{name}')
            with _report_source(root, directory_fd, name) as (stream, info):
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or _fingerprint(info) != item['identity']):
                    raise ValueError(f'资料文件已变化，请重新派工：{name}')
                document = suffix in DOCUMENT_EXTENSIONS
                limit = MAX_DOCUMENT_BYTES if document else MAX_FILE_CHARS * 4
                data = stream.read(limit + 1)
                latest = os.fstat(stream.fileno()) if directory_fd is not None else (root / name).lstat()
                if _fingerprint(latest) != item['identity']:
                    raise ValueError(f'资料文件已变化，请重新派工：{name}')
            if document:
                result = extract_document(data, suffix, max_chars=MAX_FILE_CHARS)
            else:
                try:
                    text = codecs.getincrementaldecoder('utf-8-sig')().decode(data, final=len(data) <= limit)
                except UnicodeDecodeError as exc:
                    raise ValueError(f'仅支持 UTF-8 文本：{name}') from exc
                result = {'text': text[:MAX_FILE_CHARS], 'truncated': len(data) > limit or len(text) > MAX_FILE_CHARS}
            inputs.append({'name': name, 'text': result['text'], 'truncated': result['truncated']})
    return inputs


def read_desk_input(value):
    """Read the fixed jian.md inbox without following directory or file links."""
    root = folder(value)
    snapshot = {'root_identity': _identity(root.stat())}
    with _pinned_root(root, snapshot) as (root, directory_fd):
        with _report_source(root, directory_fd, 'jian.md') as (stream, info):
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16003:
                return ''
            data = stream.read(16004)
    if len(data) != info.st_size:
        return ''
    text = data.decode('utf-8-sig').strip()
    return text if len(text) <= MAX_FILE_CHARS else ''


def write_report(value, snapshot, name, text):
    if not re.fullmatch(r'islechain-result-[a-f0-9]{32}\.md', name) or not 1 <= len(text) <= MAX_REPORT_CHARS:
        raise ValueError('输出文件名或内容无效')
    data = text.encode('utf-8')
    with _pinned_root(value, snapshot) as (root, directory_fd):
        _check_selected_scope(root, [item['name'] for item in snapshot['files']])
        temp = f'.islechain-report-{uuid4().hex}.tmp'
        filename = root / temp if directory_fd is None else temp
        descriptor = os.open(filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0),
                             0o600, dir_fd=directory_fd)
        try:
            with os.fdopen(descriptor, 'wb') as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
                temp_identity = _fingerprint(os.fstat(output.fileno()))
            try:
                with _report_source(root, directory_fd, temp) as (output, info):
                    if _fingerprint(info) != temp_identity:
                        raise ValueError('临时报告文件已变化')
                    if directory_fd is None:
                        os.link(root / temp, root / name)
                    else:
                        os.link(temp, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd, follow_symlinks=False)
            except FileExistsError:
                with _report_source(root, directory_fd, name) as (output, info):
                    if not stat.S_ISREG(info.st_mode) or output.read(len(data) + 1) != data:
                        raise ValueError(f'目标文件已存在：{name}') from None
        finally:
            try:
                os.unlink(filename, dir_fd=directory_fd)
            except FileNotFoundError:
                pass
    return root / name


def _destination(root, item):
    group = item['group']
    name = item['name']
    if group not in GROUPS or Path(name).name != name or name in ('.', '..'):
        raise ValueError('整理方案包含无效路径')
    directory = root / group
    info = _existing(directory)
    if info and (_linked(info) or not stat.S_ISDIR(info.st_mode)):
        raise ValueError(f'分类目录不可用：{group}')
    return directory / name


def plan(value, snapshot):
    root = _root(value, snapshot)
    _check_selected_scope(root, [item['name'] for item in snapshot['files']])
    moves, conflicts = [], []
    for item in snapshot['files']:
        destination = _destination(root, item)
        (conflicts if _existing(destination) else moves).append(item)
    return moves, conflicts


def receipt(root, moves, conflicts=()):
    root = Path(root)
    return [
        {'name': item['name'], 'source': str(root / item['name']),
         'destination': str(root / item['group'] / item['name']),
         'status': status, 'detail': detail}
        for items, status, detail in ((moves, 'pending', ''), (conflicts, 'skipped', '目标已有同名文件'))
        for item in items
    ]


def apply(value, snapshot, moves, report=None, stop=None):
    with _FILE_MUTATION_LOCK, _pinned_root(value, snapshot) as (root, directory_fd):
        _check_selected_scope(root, [item['name'] for item in moves])
        return _apply_moves(root, directory_fd, moves, report, stop)


def _replace_windows_file(source, target):
    import ctypes as c
    from ctypes import wintypes as w

    replace = c.WinDLL('kernel32', use_last_error=True).ReplaceFileW
    replace.argtypes = [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.DWORD, c.c_void_p, c.c_void_p]
    replace.restype = w.BOOL
    if not replace(str(target), str(source), None, 0, None, None):
        raise c.WinError(c.get_last_error())


def edit_selected_text(value, snapshot, item, before, after):
    """Replace an exact excerpt once, retaining the original encoding and file permissions."""
    name = _input_name(item['name'])
    if Path(name).suffix.lower() not in TEXT_EXTENSIONS or not before or before == after:
        raise ValueError('只支持替换所选普通文本文件中的明确片段')
    with _FILE_MUTATION_LOCK, _pinned_root(value, snapshot) as (root, directory_fd):
        _check_selected_scope(root, [name])
        with _report_source(root, directory_fd, name) as (stream, info):
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or _fingerprint(info) != item['identity']:
                raise ValueError('资料文件已变化，请重新选择')
            data = stream.read(MAX_REPORT_CHARS * 4 + 1)
        text = data.decode('utf-8-sig')
        position = text.find(before)
        if len(data) > MAX_REPORT_CHARS * 4 or position < 0 or text.find(before, position + 1) >= 0:
            raise ValueError('原文须在读入范围内完整匹配一次')
        updated = text.replace(before, after, 1)
        if len(updated) > MAX_REPORT_CHARS:
            raise ValueError('修改后的文件超过长度限制')
        encoding = 'utf-8-sig' if data.startswith(codecs.BOM_UTF8) else 'utf-8'
        temporary_name = f'.islechain-edit-{uuid4().hex}.tmp'
        temporary = root / temporary_name if directory_fd is None else temporary_name
        descriptor = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_BINARY', 0),
                             0o600, dir_fd=directory_fd)
        try:
            with os.fdopen(descriptor, 'wb') as stream:
                if directory_fd is not None:
                    os.fchown(stream.fileno(), info.st_uid, info.st_gid)
                    os.fchmod(stream.fileno(), stat.S_IMODE(info.st_mode) & 0o777)
                stream.write(updated.encode(encoding))
                stream.flush()
                os.fsync(stream.fileno())
            with _report_source(root, directory_fd, name) as (_, current):
                if _fingerprint(current) != item['identity']:
                    raise ValueError('资料文件已变化，请重新选择')
            if directory_fd is None:
                _replace_windows_file(temporary, root / name)
            else:
                os.replace(temporary, name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
        finally:
            try:
                os.unlink(temporary, dir_fd=directory_fd)
            except FileNotFoundError:
                pass


def _apply_moves(root, directory_fd, moves, report, stop):
    rows = {row['name']: row for row in (receipt(root, moves) if report is None else report)}
    remaining = []
    for item in moves:
        row = rows[item['name']]
        if row['status'] == 'moved':
            continue
        source = root / item['name']
        identity = item['identity']
        try:
            destination = _destination(root, item)
            previous, current = _existing(source), _existing(destination)
            if current and not previous and not _linked(current) and _fingerprint(current) == identity:
                row.update(status='moved', detail='')
                continue  # A previous attempt completed this rename before saving the receipt.
            # On POSIX, a crash between link and unlink leaves two names for the same file.
            linked = (os.name != 'nt' and previous and current and not _linked(previous) and not _linked(current)
                      and _fingerprint(previous) == _fingerprint(current) == identity
                      and os.path.samefile(source, destination))
            if (not previous or _linked(previous) or not stat.S_ISREG(previous.st_mode)
                    or _fingerprint(previous) != identity or (current and not linked)):
                raise ValueError(f'文件已变更或目标已存在：{item["name"]}')
            row.update(status='pending', detail='')
            remaining.append((item, source, destination, linked))
        except (OSError, ValueError) as exc:
            row.update(status='failed', detail=str(exc))
            raise
    for item, source, destination, linked in remaining:
        if stop and stop.is_set():
            break
        row = rows[item['name']]
        try:
            _destination(root, item)
            destination.parent.mkdir(exist_ok=True)
            with ExitStack() as stack:
                if directory_fd is None:
                    stack.enter_context(_windows_handle(destination.parent, directory=True))
                    previous = source.lstat()
                else:
                    target_fd = os.open(item['group'], os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                                        dir_fd=directory_fd)
                    stack.callback(os.close, target_fd)
                    previous = os.stat(item['name'], dir_fd=directory_fd, follow_symlinks=False)
                if _linked(previous) or _fingerprint(previous) != item['identity']:
                    raise ValueError(f'文件已变更：{source.name}')
                if directory_fd is None:
                    os.rename(source, destination)  # Windows rename fails if the destination exists.
                else:
                    if linked:
                        current = os.stat(item['name'], dir_fd=target_fd, follow_symlinks=False)
                        if _linked(current) or _fingerprint(current) != item['identity']:
                            raise ValueError(f'分类目标已变更：{destination.name}')
                    else:
                        os.link(item['name'], item['name'], src_dir_fd=directory_fd, dst_dir_fd=target_fd,
                                follow_symlinks=False)
                    os.unlink(item['name'], dir_fd=directory_fd)
            row.update(status='moved', detail='')
        except (OSError, ValueError) as exc:
            row.update(status='failed', detail=str(exc))
            raise
    return sum(row['status'] == 'moved' for row in rows.values())
