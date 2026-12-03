"""Fixed, approval-gated tasks for explicitly selected files."""

import asyncio
import csv
from functools import lru_cache
from io import StringIO
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

from core.agent_contracts import RiskLevel, SideEffect, ToolDescriptor
from core.agent_files import file_selection_revision
from core.party_files import read_report_inputs


_VALIDATE_JSON = '''
import json
import sys

try:
    json.loads(sys.stdin.buffer.read())
except (ValueError, RecursionError):
    sys.exit(1)
'''

_JSON_SANDBOX_FILES = ('python.exe', 'python313.dll', 'python313.zip', 'python313._pth',
                       'vcruntime140.dll', 'vcruntime140_1.dll')


def _run_json_sandbox(package, content):
    helper = package / 'agent-json-sandbox.exe'
    with TemporaryDirectory(prefix='islechain-validate-json-') as directory:
        cwd = Path(directory)
        for name in _JSON_SANDBOX_FILES:
            copyfile(package / name, cwd / name)
        (cwd / 'input.json').write_bytes(content)
        native_env = {name: value for name, value in os.environ.items() if name.casefold() in {
            'systemroot', 'systemdrive', 'windir', 'temp', 'tmp', 'userprofile', 'localappdata', 'appdata',
        }}
        result = subprocess.run([str(helper)], cwd=cwd, env=native_env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=6, check=False,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode not in (0, 23):
        raise OSError('AppContainer JSON validator did not return a known status')
    return result.returncode == 0


@lru_cache(maxsize=1)
def _json_sandbox_package():
    if sys.platform != 'win32':
        return None
    package = Path(sys.executable).resolve().parent.parent / 'agent-json-sandbox'
    if not (package / 'agent-json-sandbox.exe').is_file():
        return None
    # Fail the gate if either the valid or invalid shape cannot be checked locally.
    try:
        if _run_json_sandbox(package, b'{"ready":true}') and not _run_json_sandbox(package, b'{'):
            return package
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def selected_task_tools(selection):
    """Offer fixed validation tasks for the matching files in this selection."""
    snapshot = selection['snapshot']
    templates = {'.json': ('validate_json', _validate_json), '.csv': ('validate_csv', _validate_csv)}
    files = {}
    task_names = set()
    for item in snapshot['files']:
        name = item['name']
        template = templates.get(Path(name).suffix.lower())
        if template:
            files[name] = (item, template)
            task_names.add(template[0])
    if not files:
        return

    async def run_task(arguments):
        row, (task, validate) = files[arguments['name']]
        if arguments['task'] != task:
            return {'error': '校验模板与选定文件格式不匹配'}
        return await asyncio.to_thread(_validate_selected_file, selection['root'], {**snapshot, 'files': [row]}, validate)

    schema = {'type': 'object', 'properties': {
        'task': {'type': 'string', 'enum': sorted(task_names)},
        'name': {'type': 'string', 'enum': list(files)},
    }, 'required': ['task', 'name'], 'additionalProperties': False}
    spec = {'type': 'function', 'function': {'name': 'run_task', 'parameters': schema,
            'description': '审批后校验本次选定的文件。validate_json 检查 JSON 语法，'
            'validate_csv 检查逗号分隔格式及各行列数。'}}
    yield spec, ToolDescriptor(name='run_task', source='builtin', schema=schema, handler=run_task,
                               risk=RiskLevel.DANGEROUS, side_effect=SideEffect.NONE, timeout_ms=10_000,
                               revision=file_selection_revision(selection))


def _validate_selected_file(root, snapshot, validate):
    try:
        record, = read_report_inputs(root, snapshot)
    except ValueError as exc:
        return {'error': str(exc)}
    except OSError:
        return {'error': '无法读取所选文件，请重新选择'}
    if record['truncated']:
        return {'error': '文件超过读取上限，请缩小后再校验'}
    return validate(record)


def _validate_json(record):
    content = record['text'].encode('utf-8')
    try:
        if package := _json_sandbox_package():
            valid = _run_json_sandbox(package, content)
            return {'untrusted': True, 'name': record['name'], 'valid': valid}
        env = {name: os.environ[name] for name in ('SystemRoot', 'WINDIR') if name in os.environ}
        with TemporaryDirectory(prefix='islechain-validate-json-') as cwd:
            result = subprocess.run([sys.executable, '-I', '-S', '-c', _VALIDATE_JSON],
                cwd=cwd, env=env, input=content,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'error': '无法校验所选 JSON 文件'}
    if result.returncode not in (0, 1):
        return {'error': 'JSON 校验进程未正常结束'}
    return {'untrusted': True, 'name': record['name'], 'valid': result.returncode == 0}


def _validate_csv(record):
    result = {'untrusted': True, 'name': record['name']}
    reader = csv.reader(StringIO(record['text'], newline=''), strict=True)
    rows = columns = 0
    try:
        for row in reader:
            if not row:
                continue
            if rows == 0:
                columns = len(row)
            elif len(row) != columns:
                return {**result, 'valid': False, 'line': reader.line_num, 'reason': '各行的列数不一致'}
            rows += 1
    except csv.Error:
        return {**result, 'valid': False, 'line': reader.line_num, 'reason': 'CSV 格式无效'}
    if not rows:
        return {**result, 'valid': False, 'reason': 'CSV 没有数据行'}
    return {**result, 'valid': True, 'rows': rows, 'columns': columns}
