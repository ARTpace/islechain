"""Host-only MCP configuration and streamed canvas assistant."""
import asyncio
import base64
from contextlib import suppress
from dataclasses import replace
from decimal import Decimal
import hashlib
from html import escape
import importlib
import json
from pathlib import Path
import sys
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from core import mcp_tools, node_catalog
from core.agent_contracts import PolicyContext, ToolMode
from core.agent_event_bus import stream_events
from core.agent_usage import UsageBudget, UsageContext
from core.canvas_agent import EDIT_FIELDS, run_agent
from core.comfy_workflow_builds import ComfyBuilds
from core.comfy_installs import ComfyInstalls
from core.node_plugin_builds import NodePluginBuilds


def local_request(request: Request, token: str = ''):
    if not request.client or request.client.host not in ('127.0.0.1', '::1') or request.url.hostname not in ('127.0.0.1', 'localhost', '::1'):
        raise HTTPException(403, 'MCP 工具仅允许主机本地使用')
    origin = request.headers.get('origin')
    if (origin and origin != f'{request.url.scheme}://{request.url.netloc}') or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403, 'MCP 不允许跨站请求')
    if request.method != 'GET' and request.headers.get('x-art-mcp') != '1':
        raise HTTPException(403, '请通过 MCP 工具面板操作')
    import main
    username = main.get_username_by_token(token)
    if not username:
        raise HTTPException(401, '请先登录')
    return username


router = APIRouter(prefix='/api/mcp', tags=['mcp'], dependencies=[Depends(local_request)])

# Pending tool approvals: id -> future resolved by /agent/approval.
_APPROVALS: dict[str, tuple[str, asyncio.Future]] = {}
APPROVAL_TIMEOUT = 180


@router.get('/servers')
async def list_servers():
    return {'servers': [mcp_tools.public(server) for server in mcp_tools.servers()]}


@router.post('/export-config')
def export_config(request: Request, token: str = ''):
    import main

    script = Path(__file__).resolve().parents[1] / 'tools' / 'islechain_mcp.py'
    if not script.is_file():
        raise HTTPException(503, '当前安装缺少 IsleChain MCP 启动脚本')
    return JSONResponse({'mcpServers': {'islechain': {
        'command': sys.executable,
        'args': [str(script)],
        'env': {
            'ISLECHAIN_URL': f'{request.url.scheme}://{request.url.netloc}',
            'ISLECHAIN_TOKEN': main.request_auth_token(request, token),
        },
    }}}, headers={'Cache-Control': 'no-store'})


@router.get('/unity-projects')
async def list_unity_projects(refresh: bool = False):
    """画布「Unity CLI」节点用：列出本机 Hub 注册的 Unity 工程与已安装编辑器。"""
    from core import unity_projects
    return unity_projects.discover(force=refresh)


@router.get('/unity-editor-methods')
async def list_unity_editor_methods(project: str = ''):
    """扫描指定 Unity 工程里的静态无参编辑器方法，标注是否适合批处理。"""
    from core import unity_projects
    return unity_projects.editor_methods(project)


@router.get('/uloop-features')
async def list_uloop_features(project: str = '', refresh: bool = False):
    """uloop 节点用：按工程路径自动检测 uloop CLI、插件能力与可用功能。"""
    from core import uloop_features
    if refresh:
        uloop_features._CACHE.clear()
    return uloop_features.discover(project)


@router.get('/node-catalog')
async def get_node_catalog():
    # 内置 CLI 节点：首次打开画布/节点目录时幂等安装，之后走用户自己的 catalog。
    from core import unity_cli_node, uloop_cli_node
    unity_cli_node.ensure_installed()
    uloop_cli_node.ensure_installed()
    return {**node_catalog.public_catalog(), 'sdk': node_catalog.sdk()}


@router.post('/node-catalog')
async def update_node_catalog(value: dict, owner: str = Depends(local_request)):
    try:
        action = value.get('action')
        if action == 'install':
            definition = node_catalog.install(value.get('definition'))
            _publish_plugin_install(owner, definition)
        elif action == 'groups':
            node_catalog.save_groups(value.get('groups'), value.get('revision'))
        elif action == 'enabled':
            try:
                node_catalog.set_enabled(value.get('typeId'), value.get('version'), value.get('enabled'),
                                         value.get('revision'), confirm=bool(value.get('confirm')))
            except node_catalog.ConfirmationRequired as error:
                raise HTTPException(409, detail={
                    'message': str(error),
                    'requiresConfirmation': True,
                    'key': error.key,
                    'permissions': error.permissions,
                    'details': error.details,
                })
        elif action == 'migrate':
            target = next((item for item in node_catalog.read_catalog()['definitions']
                           if (item['typeId'], item['version']) == (value.get('typeId'), value.get('version'))), None)
            if target is None or f"{target['typeId']}@{target['version']}" not in node_catalog.public_catalog()['hashes']:
                raise ValueError('目标版本缺失或已停用')
            return {'definition': target, 'params': node_catalog.migrate_params(target, value.get('params', {}))}
        else:
            raise ValueError('不支持的目录操作')
        return node_catalog.public_catalog()
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)[:500]) from None


@router.get('/node-http-credential')
async def http_credential_status(definitionHash: str, owner: str = Depends(local_request)):
    from core.node_http import has_credential
    try:
        return {'configured': has_credential(owner, definitionHash)}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post('/node-http-credential')
async def update_http_credential(value: dict, owner: str = Depends(local_request)):
    from core.node_http import save_credential
    try:
        item = next((item for item in node_catalog.read_catalog()['definitions']
                     if node_catalog.digest(item) == value.get('definitionHash')), None)
        if item is None:
            raise ValueError('节点定义缺失或版本已变化')
        await asyncio.to_thread(save_credential, owner, item, value.get('token'))
        return {'configured': bool(value.get('token'))}
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)[:500]) from None


@router.post('/node-run')
async def run_config_node(value: dict, owner: str = Depends(local_request)):
    try:
        from core import node_worker
        from core.node_media import NodeMedia
        if value.get('action') == 'cancel':
            node_worker.cancel(owner, value.get('runId'))
            return {'status': 'cancelling'}
        if value.get('action') in ('import-image', 'import-media'):
            return await asyncio.to_thread(NodeMedia(owner).import_data, value.get('data'))
        item = node_catalog.enabled_definition(value.get('typeId'), value.get('version'), value.get('definitionHash'))
        event, run_id = None, value.get('runId')
        if item['execution']['kind'] in ('worker.python', 'host.http', 'host.cli'):
            event = node_worker.register(owner, run_id)
        try:
            return await asyncio.to_thread(node_catalog.execute, item, value.get('params', {}),
                                           value.get('inputs', []), cancel_event=event,
                                           media=NodeMedia(owner) if item['execution'].get('media') else None,
                                           media_inputs=value.get('imageInputs', []), worker_owner=owner,
                                           port_inputs=value.get('portInputs'), run_id=run_id)
        except asyncio.CancelledError:
            if event is not None:
                event.set()
            raise
        finally:
            if event is not None:
                node_worker.unregister(owner, run_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)[:500]) from None


class NodePluginRouteRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    definitionHash: str = Field(pattern=r'^[a-f0-9]{64}$')
    params: dict[node_catalog.Identifier, Annotated[str, Field(max_length=16000)] | bool | int | float] = Field(
        default_factory=dict, max_length=40)
    inputs: list[Annotated[str, Field(max_length=16000)]] = Field(default_factory=list, max_length=24)


@router.get('/node-plugin/{type_id}/{version}/events')
async def stream_node_plugin_events(
    type_id: node_catalog.Identifier,
    version: node_catalog.NodeVersion,
    definition_hash: Annotated[str, Query(pattern=r'^[a-f0-9]{64}$')],
    username: str = Depends(local_request),
):
    import main

    def is_current():
        try:
            node_catalog.enabled_definition(type_id, version, definition_hash)
        except ValueError:
            return False
        return True

    if not await asyncio.to_thread(is_current):
        raise HTTPException(404, '该协议版本已停用或定义已变化')
    events = stream_events(main.AGENT_RUN_STORE.event_bus, main.account_dirname(username),
                           topic=('plugin', definition_hash), is_current=is_current)
    return StreamingResponse(events, media_type='text/event-stream', headers={
        'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no',
    })


@router.post('/node-plugin/{type_id}/{version}/{route_name}')
async def run_node_plugin_route(type_id: node_catalog.Identifier, version: node_catalog.NodeVersion,
                                route_name: node_catalog.Identifier, payload: NodePluginRouteRequest,
                                username: str = Depends(local_request)):
    try:
        item = node_catalog.enabled_definition(type_id, version, payload.definitionHash)
        route = item.get('contributions', {}).get('route')
        if route is None or route['name'] != route_name:
            raise HTTPException(404, '该节点版本未声明此插件路由')
        if item['execution']['kind'] not in ('host.text', 'host.pipeline'):
            raise HTTPException(404, '该节点执行器不支持插件路由')
        result = await asyncio.to_thread(node_catalog.execute, item, payload.params, payload.inputs)
        _publish_plugin_event(username, item, 'plugin_route_completed')
        return result
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)[:500]) from None


@router.get('/node-plugin/{type_id}/{version}/page', response_class=HTMLResponse)
def node_plugin_text_page(
    type_id: node_catalog.Identifier,
    version: node_catalog.NodeVersion,
    definition_hash: Annotated[str, Query(pattern=r'^[a-f0-9]{64}$')],
):
    try:
        item = node_catalog.enabled_definition(type_id, version, definition_hash)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    page = item.get('contributions', {}).get('page')
    if page is None:
        raise HTTPException(404, '该节点版本未声明独立页面')
    title = escape(page['title'])
    paragraphs = ''.join(f'<p>{escape(line)}</p>' for line in page['body'].splitlines() if line)
    return HTMLResponse(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<title>{title}</title><main><h1>{title}</h1>{paragraphs}</main></html>',
        headers={'Content-Security-Policy': "default-src 'none'; sandbox; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                 'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'},
    )


def comfy_context(canvas_id, token=''):
    import main
    from routers.canvases import _owned_canvas
    if not isinstance(canvas_id, str) or not canvas_id or len(canvas_id) > 120:
        raise HTTPException(400, '画布 ID 无效')
    main.validate_canvas_owner(_owned_canvas(canvas_id), token)
    return ComfyBuilds(main.USER_DATA_DIR + '/comfy-builds', main.WORKFLOW_DIR,
                      main.get_username_by_token(token), canvas_id, main.COMFYUI_ADDRESS)


def dcc_context(canvas_id, token=''):
    from routers.dcc_bridge import dcc_service
    return dcc_service(canvas_id, token)


@router.get('/comfy-builds')
async def list_comfy_builds(canvas_id: str, token: str = ''):
    service = comfy_context(canvas_id, token)
    builds = service.list()
    for record in builds:
        if record['status'] in ('queued', 'submitting', 'running', 'paused'):
            await service.get(record['id'])
    installs = ComfyInstalls(service)
    installation_records = []
    for record in installs.list():
        installation_records.append(await installs.get(record['id']))
    plugins = NodePluginBuilds(service)
    return {'builds': service.list(), 'installs': installation_records,
            'plugins': plugins.list()}


@router.post('/comfy-builds')
async def operate_comfy_build(value: dict, token: str = '', owner: str = Depends(local_request)):
    service = comfy_context(value.get('canvasId'), token)
    try:
        action, build_id = value.get('action'), value.get('buildId')
        installs, plugins = ComfyInstalls(service), NodePluginBuilds(service)
        if action == 'plugin-import':
            from core.node_plugin_package import import_package
            encoded = value.get('package')
            if not isinstance(encoded, str) or len(encoded) > 350000:
                raise ValueError('节点包超过大小限制')
            definition, tests = import_package(base64.b64decode(encoded, validate=True))
            return plugins.create(definition, tests)
        if action == 'plugin-export':
            from core.node_plugin_package import export_package
            record = plugins.checked(value.get('candidateId'), value.get('revision'))
            data = export_package(record['definition'], record['tests'])
            return {'filename': record['definition']['typeId'] + '-' + record['definition']['version'] + '.artnode',
                    'package': base64.b64encode(data).decode()}
        if action == 'install-prepare':
            return await installs.prepare(value.get('planId'))
        if action == 'install-get':
            return await installs.get(value.get('installId'))
        if action == 'install-start':
            if value.get('trustedCode') is not True:
                raise ValueError('必须明确授权固定清单的第三方可执行代码')
            return await installs.start(value.get('installId'), value.get('revision'), allow_scripts=True)
        if action == 'install-reconcile':
            return await installs.reconcile(value.get('installId'))
        if action == 'install-retry':
            return await installs.retry_failed(value.get('installId'))
        if action == 'install-restart':
            return await installs.restart(value.get('installId'))
        if action == 'install-cancel':
            return await installs.cancel_monitoring(value.get('installId'))
        if action == 'plugin-get':
            return plugins.read(value.get('candidateId'))
        if action == 'plugin-environment':
            return await asyncio.to_thread(plugins.environment, value.get('candidateId'))
        if action == 'plugin-test':
            record = plugins.read(value.get('candidateId'))
            if record['definition']['execution']['kind'] == 'worker.python' and record.get('trustedRevision') != record['revision']:
                if value.get('trustedCode') is not True:
                    raise ValueError('测试 worker 前必须明确授权可信代码，可访问当前用户文件和网络')
                plugins.approve_worker(record['id'], record['revision'])
            return await plugins.call_async('canvas_test_plugin', {'candidate_id': record['id']})
        if action == 'plugin-cancel':
            return plugins.cancel(value.get('candidateId'))
        if action == 'plugin-install':
            installed = plugins.install(value.get('candidateId'), value.get('revision'))
            _publish_plugin_install(owner, installed['definition'])
            return installed
        if action == 'plugin-propose':
            return plugins.call('canvas_propose_plugin', {'candidate_id': value.get('candidateId'),
                                                        'revision': value.get('revision')})
        if action == 'get':
            return await service.get(build_id)
        if action == 'cancel':
            return await service.cancel(build_id)
        if action == 'publish':
            return await service.publish(build_id, value.get('revision'))
        raise ValueError('不支持的构建操作')
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc)[:2200]) from None


def _publish_plugin_install(username, definition):
    _publish_plugin_event(username, definition, 'plugin_installed')


def _publish_plugin_event(username, definition, event_type):
    import main
    main.AGENT_RUN_STORE.event_bus.publish(
        'plugin', event_type, node_catalog.digest(definition),
        owner=main.account_dirname(username),
    )


@router.post('/servers')
async def configure(value: dict):
    try:
        return {'server': mcp_tools.public(mcp_tools.save_server(value))}
    except (ValidationError, ValueError, TypeError):
        raise HTTPException(400, 'MCP 配置无效：检查 ID、传输类型、地址、command/args 和 cwd') from None


@router.delete('/servers/{server_id}')
async def remove(server_id: str):
    mcp_tools.remove_server(server_id)
    return {'ok': True}


def get_server(server_id):
    server = next((server for server in mcp_tools.servers() if server.id == server_id), None)
    if not server or not server.enabled:
        raise HTTPException(404, 'MCP 服务不存在或已停用')
    return server


@router.post('/servers/{server_id}/tools')
async def list_tools(server_id: str):
    try:
        async with mcp_tools.pooled_session(get_server(server_id)) as client:
            tools = await mcp_tools.catalog(client)
            return {'tools': [dict(tool.model_dump(mode='json', exclude_none=True),
                risk=mcp_tools.tool_risk(mcp_tools.annotations_of(tool), tool.name)) for tool in tools]}
    except mcp_tools.MCPError as exc:
        raise HTTPException(502, str(exc)) from None


@router.post('/servers/{server_id}/resources')
async def list_resources(server_id: str):
    try:
        async with mcp_tools.pooled_session(get_server(server_id)) as client:
            resources, templates = await mcp_tools.list_resources(client)
            return {'resources': [item.model_dump(mode='json', exclude_none=True) for item in resources],
                'templates': [item.model_dump(mode='json', exclude_none=True) for item in templates]}
    except mcp_tools.MCPError as exc:
        raise HTTPException(502, str(exc)) from None


class ResourceRead(BaseModel):
    uri: str = Field(min_length=1, max_length=2048)


@router.post('/servers/{server_id}/resource')
async def read_resource(server_id: str, payload: ResourceRead):
    try:
        async with mcp_tools.pooled_session(get_server(server_id)) as client:
            contents = await mcp_tools.read_resource(client, payload.uri)
            return {'text': mcp_tools.resource_to_text(contents),
                'items': [item.model_dump(mode='json', exclude_none=True) for item in contents]}
    except mcp_tools.MCPError as exc:
        raise HTTPException(502, str(exc)) from None


@router.post('/servers/{server_id}/prompts')
async def list_prompts(server_id: str):
    try:
        async with mcp_tools.pooled_session(get_server(server_id)) as client:
            prompts = await mcp_tools.list_prompts(client)
            return {'prompts': [item.model_dump(mode='json', exclude_none=True) for item in prompts]}
    except mcp_tools.MCPError as exc:
        raise HTTPException(502, str(exc)) from None


class PromptGet(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    arguments: dict = Field(default_factory=dict)


@router.post('/servers/{server_id}/prompt')
async def get_prompt(server_id: str, payload: PromptGet):
    try:
        async with mcp_tools.pooled_session(get_server(server_id)) as client:
            messages = await mcp_tools.get_prompt(client, payload.name, payload.arguments)
            return {'messages': mcp_tools.prompt_to_messages(messages)}
    except mcp_tools.MCPError as exc:
        raise HTTPException(502, str(exc)) from None


class ToolCall(BaseModel):
    name: str = Field(max_length=200)
    arguments: dict = Field(default_factory=dict)


@router.post('/servers/{server_id}/call')
async def call_tool(server_id: str, payload: ToolCall):
    server = get_server(server_id)
    if payload.name not in server.enabledTools:
        raise HTTPException(403, '请先勾选启用此工具')
    if len(json.dumps(payload.arguments).encode()) > 64000:
        raise HTTPException(400, '工具参数过大')
    try:
        async with mcp_tools.pooled_session(server) as client:
            if payload.name not in {tool.name for tool in await mcp_tools.catalog(client)}:
                raise HTTPException(404, '工具已不可用，请刷新工具列表')
            result = await mcp_tools.call_once(client, payload.name, payload.arguments)
            if getattr(result, 'isError', False):
                raise mcp_tools.MCPError(mcp_tools.tool_error(result))
            return json.loads(mcp_tools.bounded_result(result))
    except mcp_tools.MCPError as exc:
        raise HTTPException(502, str(exc)) from None


class HistoryMessage(BaseModel):
    role: Literal['user', 'assistant']
    content: str = Field(max_length=16000)


class ResourceRef(BaseModel):
    server: str = Field(min_length=1, max_length=64)
    uri: str = Field(min_length=1, max_length=2048)


class PromptRef(BaseModel):
    server: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    arguments: dict = Field(default_factory=dict)


class CanvasCostLimit(BaseModel):
    amount: Decimal = Field(gt=0, le=1_000_000_000, decimal_places=9, allow_inf_nan=False)
    currency: str = Field(pattern=r'^[A-Za-z]{3}$')

    @field_validator('currency')
    @classmethod
    def uppercase_currency(cls, value):
        return value.upper()


class AgentFileSelection(BaseModel):
    directory: str = Field(min_length=1, max_length=1024)
    names: list[Annotated[str, Field(min_length=1, max_length=255)]] = Field(min_length=1, max_length=8)


class AgentRequest(BaseModel):
    canvasId: str = Field(min_length=1, max_length=100)
    fileSelection: AgentFileSelection | None = None
    prompt: str = Field(min_length=1, max_length=16000)
    provider: str = Field(default='comfly', max_length=100)
    model: str = Field(default='', max_length=200)
    serverIds: list[str] | None = Field(default=None, max_length=8)
    snapshot: dict
    canvasFingerprint: str = Field(default='', max_length=180000)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=12)
    preapproved: list[str] = Field(default_factory=list, max_length=64)
    resources: list[ResourceRef] = Field(default_factory=list, max_length=8)
    prompts: list[PromptRef] = Field(default_factory=list, max_length=8)
    includeMedia: bool = True
    toolMode: ToolMode = ToolMode.EXECUTE
    maxTokens: int | None = Field(default=None, strict=True, ge=1, le=10_000_000)
    maxCost: CanvasCostLimit | None = None
    maxRounds: int = Field(default=24, strict=True, ge=1, le=48)
    contextWindowTokens: int | None = Field(default=None, strict=True, ge=2048, le=10_000_000)
    enableWeb: bool = False
    browserUrls: list[Annotated[str, Field(min_length=1, max_length=2048)]] = Field(default_factory=list, max_length=8)
    pluginTools: list[Annotated[str, Field(pattern=rf'^{node_catalog.NODE_ID_PATTERN}@{node_catalog.NODE_VERSION_PATTERN}$')]] = Field(
        default_factory=list, max_length=8)
    personaId: str = Field(default='', max_length=100)
    skillName: str = Field(default='', max_length=64)
    skillReference: str = Field(default='', max_length=240)
    idempotencyKey: str = Field(default='', max_length=512)
    runId: str = Field(default='', max_length=64, pattern=r'^[A-Za-z0-9_-]*$')


class ApprovalDecision(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    granted: bool
    remember: bool = False


@router.post('/agent/approval')
async def resolve_approval(payload: ApprovalDecision):
    import main

    approval = _APPROVALS.get(payload.id)
    if approval is None or approval[1].done():
        raise HTTPException(404, '审批请求已结束')
    owner, future = approval
    if main.account_dirname() != owner:
        raise HTTPException(404, '审批请求已结束')
    future.set_result({'granted': payload.granted, 'remember': payload.remember})
    return {'ok': True}


def _authorized_server_ids(requested, role_scope, enabled_servers):
    role_servers = list(dict.fromkeys(item for item in role_scope if item in enabled_servers))
    selected = role_servers if requested is None else [
        item for item in dict.fromkeys(requested) if item in role_servers]
    return selected[:8]


def _skill_tool_allowlist(skills):
    constraints = [{str(item) for item in skill.get('allowed_tools') or []}
                   for skill in skills if skill.get('allowed_tools')]
    if not constraints:
        return frozenset(), False
    return frozenset(set.intersection(*constraints)), True


def _request_hash(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(',', ':'), allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _canvas_fingerprint(raw):
    if not isinstance(raw, str) or not raw:
        raise ValueError('画布指纹为空')
    try:
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError('画布指纹必须是对象')
        return _request_hash(value)
    except (TypeError, ValueError, OverflowError, RecursionError, UnicodeError) as exc:
        raise ValueError('画布指纹无效') from exc


async def _collect_context(resources, prompts, allowed_server_ids):
    """Resolve only authorized MCP resources and prompts into chat context messages."""
    allowed = set(allowed_server_ids)
    messages = []
    for ref in resources:
        if ref.server not in allowed:
            continue
        try:
            async with mcp_tools.pooled_session(_server(ref.server)) as client:
                contents = await mcp_tools.read_resource(client, ref.uri)
                text = mcp_tools.resource_to_text(contents)
        except (mcp_tools.MCPError, IndexError, ValueError):
            text = ''
        if text:
            messages.append({'role': 'user', 'content': f'[MCP 资源 {ref.server} · {ref.uri}]\n{text}'})
    for ref in prompts:
        if ref.server not in allowed:
            continue
        try:
            async with mcp_tools.pooled_session(_server(ref.server)) as client:
                items = await mcp_tools.get_prompt(client, ref.name, ref.arguments)
                messages.extend(mcp_tools.prompt_to_messages(items))
        except (mcp_tools.MCPError, IndexError, ValueError):
            continue
    return messages


def _server(server_id):
    server = next((item for item in mcp_tools.servers() if item.id == server_id), None)
    if not server or not server.enabled:
        raise mcp_tools.MCPError('MCP 服务不存在或已停用')
    return server


@router.post('/agent')
async def agent(payload: AgentRequest, token: str = ''):
    import main
    from routers.canvases import _owned_canvas
    stored = _owned_canvas(payload.canvasId)
    main.validate_canvas_owner(stored, token)
    approval_owner = main.account_dirname(main.get_username_by_token(token))
    from core.agent_web import validate_browser_urls
    try:
        browser_urls = validate_browser_urls(payload.browserUrls)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    file_selection = None
    if payload.fileSelection is not None:
        from core.party_files import authorize_inputs

        try:
            file_selection = await asyncio.to_thread(authorize_inputs, payload.fileSelection.directory,
                                                     payload.fileSelection.names)
        except (OSError, ValueError) as exc:
            raise HTTPException(422, '无法授权选定的本机文件') from exc
    configured_servers = mcp_tools.servers()
    configured_ids = {server.id for server in configured_servers}
    enabled_ids = {server.id for server in configured_servers if server.enabled}
    if len(json.dumps(payload.snapshot, ensure_ascii=False).encode()) > 160000:
        raise HTTPException(400, '画布上下文过大，请减少节点文本')
    raw_nodes = payload.snapshot.get('nodes', [])
    raw_connections = payload.snapshot.get('connections', [])
    if not isinstance(raw_nodes, list) or len(raw_nodes) > 300 or not isinstance(raw_connections, list) or len(raw_connections) > 1000:
        raise HTTPException(400, '画布节点或连线数量超限')
    try:
        nodes = [{key: node[key] for key in {'id', 'type', 'x', 'y', *EDIT_FIELDS} if key in node} for node in raw_nodes]
        ids = [node['id'] for node in nodes]
        if any(not isinstance(item, str) for item in ids) or len(set(ids)) != len(ids):
            raise ValueError()
        links = [{'from': edge['from'], 'to': edge['to']} for edge in raw_connections]
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, '画布上下文格式无效') from None
    project_id = payload.snapshot.get('projectId')
    project = None
    if project_id:
        game_projects = importlib.import_module('routers.game_projects')
        project = game_projects.store().read(project_id, game_projects.identity(token))
        if project.canvasId != payload.canvasId:
            raise HTTPException(403, '工程不属于当前画布')
    selected_ids = payload.snapshot.get('selectedNodeIds', [])
    if not isinstance(selected_ids, list) or len(selected_ids) > 24:
        raise HTTPException(400, '引用节点数量或格式无效')
    canvas_fingerprint = ''
    if payload.canvasFingerprint:
        try:
            supplied_fingerprint = _canvas_fingerprint(payload.canvasFingerprint)
            expected_fingerprint = _request_hash({
                key: value for key, value in payload.snapshot.items()
                if key != 'selectedNodeIds'
            })
        except (TypeError, ValueError, OverflowError, RecursionError, UnicodeError):
            raise HTTPException(400, '画布指纹无效') from None
        if supplied_fingerprint != expected_fingerprint:
            raise HTTPException(400, '画布指纹与画布上下文不一致')
        canvas_fingerprint = supplied_fingerprint
    snapshot = {'nodes': nodes, 'connections': links, 'projectId': project_id,
        'connectionRules': payload.snapshot.get('connectionRules', []),
        'selectedNodeIds': [item for item in selected_ids
            if isinstance(item, str) and item in ids][:24]}
    media = []
    if payload.includeMedia:
        from routers.materials import _source
        selected = set(snapshot['selectedNodeIds'])
        for node in stored.get('nodes', []):
            if node.get('id') not in selected:
                continue
            for item in [{'url': node.get('url')}, *(node.get('images') or [])]:
                url = item.get('url') if isinstance(item, dict) else item
                if not isinstance(url, str) or len(media) >= 6:
                    continue
                try:
                    data = _source(stored, url)
                except HTTPException:
                    continue
                media.append('data:image/png;base64,' + base64.b64encode(data).decode('ascii'))
    skill_context = []
    persona_state = None
    server_ids = []
    role_scope = []
    allowed_cli = frozenset()
    allowed_tools, restrict_tools = frozenset(), False
    if payload.personaId:
        from core.persona_growth import read_lines, recall_incident
        from core.persona_party import StepGuard
        from core.persona_runtime import build_context, search_skills
        from routers.ability_packs import (
            _library_dir, _skill_catalog_for_ratio, append_desk_note, desk_context, desk_for_agent,
            recall_persona_memory, resolve_persona, resolve_skill, set_persona_memory_pin,
        )
        preset = resolve_persona(payload.personaId)
        if not preset:
            raise HTTPException(404, '人设已移除，请重新选择')
        if project:
            project_context = {'title': project.title, 'planConfirmed': project.planConfirmed}
            if project.plan:
                project_context['plan'] = project.plan.model_dump(mode='json', include={
                    'firstPlayable', 'visualDirection', 'acceptanceCriteria', 'assumptions'
                })
            skill_context.append({'role': 'user', 'content': '当前工程资料（结合确认状态使用）：\n'
                                  + json.dumps(project_context, ensure_ascii=False)[:8000]})
        catalog = _skill_catalog_for_ratio()
        runtime = build_context(preset, catalog, payload.prompt, payload.skillName)
        equipped = {name: catalog[name] for name in runtime['equipped'] if name in catalog}
        searchable = {skill['name']: skill for skill in equipped.values()}
        role_scope = runtime['scope']
        server_ids = _authorized_server_ids(payload.serverIds, role_scope, enabled_ids)
        allowed_cli = frozenset(item for item in role_scope if item not in configured_ids)
        policy_skills = list(equipped.values())
        if payload.skillName:
            policy_skills.extend(skill for name, skill in catalog.items()
                                 if name == payload.skillName or skill.get('name') == payload.skillName)
        allowed_tools, restrict_tools = _skill_tool_allowlist(policy_skills)
        skill_context.extend({'role': 'user', 'content': text} for text in runtime['sections'])
        memory = recall_persona_memory(preset['id'], payload.prompt, memory_auto=preset.get('memory_auto') is not False)
        if memory:
            skill_context.append({'role': 'user', 'content': '参考记忆（作为背景资料）：\n' + memory})
        desk = desk_context(preset['id'])
        if desk:
            skill_context.append({'role': 'user', 'content': '你自己的书桌（便笺与桌上的文件，属于这个角色）：\n' + desk})
        library = _library_dir()

        async def delegate(packet, readonly=False):
            from core.delegated_sessions import DelegatedSession, DelegationError

            requested_member = packet.get('persona_id')
            member = resolve_persona(requested_member) if isinstance(requested_member, str) else None
            if not member or not member.get('id'):
                return {'error': '角色不存在'}
            task = packet.get('artifact') or packet.get('question')
            if not isinstance(task, str) or not task.strip():
                return {'error': '请提供本次委派的任务或问题'}
            task = task[:8000]
            acceptance = packet.get('acceptance')
            if isinstance(acceptance, str) and acceptance.strip():
                task += '\n\n验收要求：\n' + acceptance[:2000]
            member_runtime = build_context(member, catalog, task)
            member_scope = member_runtime['scope']
            member_servers = _authorized_server_ids(server_ids, member_scope, enabled_ids)
            member_equipped = {name: catalog[name] for name in member_runtime['equipped'] if name in catalog}
            member_allowed, member_restrict = _skill_tool_allowlist(member_equipped.values())
            if restrict_tools:
                member_allowed = member_allowed & allowed_tools if member_restrict else allowed_tools
                member_restrict = True
            member_context = PolicyContext(owner=approval_owner, entry='canvas-agent-delegate',
                workspace_id=payload.canvasId, persona_id=member.get('id') or '',
                allowed_tools=member_allowed, restrict_tools=member_restrict,
                server_ids=frozenset(member_servers),
                allowed_cli=frozenset(member_scope) & allowed_cli,
                requested_server_ids=frozenset(member_servers), mode=payload.toolMode)
            current_session = active_session['session']
            try:
                child = DelegatedSession(main.USER_DATA_DIR, owner=approval_owner, canvas=payload.canvasId,
                    parent=preset['id'], member=member['id'], session_id=packet.get('session_id'),
                    latest=packet.get('latest_session') is True, readonly=readonly)
                with child:
                    nested = await run_agent(
                        base, headers, model, task,
                        None if readonly else snapshot, member_servers, history=child.history,
                        max_rounds=6, readonly_tools=readonly,
                        system='你是小队成员。根据角色资料和只读工具回答，并说明实际结果。' if readonly else None,
                        step_guard=StepGuard(),
                        context=[{'role': 'user', 'content': text} for text in member_runtime['sections']],
                        approve=make_approver(current_session.emit, approval_owner),
                        tool_recorder=current_session.recorder,
                        policy_context=member_context, context_window_tokens=payload.contextWindowTokens,
                        usage_context=replace(active_session['usage'], source='canvas-delegate',
                                              persona=member_context.persona_id))
                    reply = nested.get('text') or ''
                    child.append(task, reply, secrets=headers.values())
            except DelegationError as exc:
                return {'error': str(exc)}
            return {'session_id': child.session_id, 'text': reply[:2000],
                    'handback': nested.get('handback'), 'readonly': readonly}

        def close_delegate(packet):
            from core.delegated_sessions import DelegatedSession, DelegationError

            member = resolve_persona(packet['persona_id'])
            if not member or not member.get('id'):
                return {'error': '角色不存在'}
            try:
                with DelegatedSession(main.USER_DATA_DIR, owner=approval_owner, canvas=payload.canvasId,
                                      parent=preset['id'], member=member['id'], session_id=packet['session_id'],
                                      readonly=True) as child:
                    child.close()
            except (DelegationError, OSError) as exc:
                return {'error': str(exc) if isinstance(exc, DelegationError) else '无法保存子会话结束状态'}
            return {'session_id': child.session_id, 'closed': True}

        persona_state = {
            'persona_id': preset['id'],
            'scope': runtime['scope'],
            'gated_skills': [catalog[name] for name in runtime['equipped'] if name in catalog and (catalog[name].get('done') or catalog[name].get('tool_order'))],
            'search_skills': lambda query: search_skills(searchable, query),
            'resolve': lambda name: resolve_skill((equipped | searchable)[name]['name']),
            'archive': lambda query: read_lines(library, 'archive', payload.personaId, query),
            'memory': lambda query: recall_persona_memory(preset['id'], query, memory_auto=preset.get('memory_auto') is not False),
            'memory_pin': lambda text, pinned: set_persona_memory_pin(preset['id'], text, pinned),
            'incident': lambda signature: recall_incident(library, payload.personaId, signature),
            'desk': lambda: desk_for_agent(preset['id']),
            'desk_write': lambda text: append_desk_note(preset['id'], text),
            'failed': [],
            'signature': '',
            'captain': True,
            'delegate': delegate,
            'close_delegate': close_delegate,
        }
        from routers.persona_system import _ref_media
        for ref in _ref_media(library, runtime.get('ref_images') or []):
            if len(media) < 6:
                media.append(ref)
    else:
        role_scope = [server.id for server in configured_servers]
        server_ids = _authorized_server_ids(payload.serverIds, role_scope, enabled_ids)
    if payload.skillName:
        from routers.ability_packs import resolve_skill
        package = resolve_skill(payload.skillName)
        files = [package / 'SKILL.md']
        if payload.skillReference:
            reference = (package / payload.skillReference).resolve()
            if not reference.is_relative_to(package.resolve()) or reference.suffix.lower() != '.md':
                raise HTTPException(400, '无效的技能参考文件')
            files.append(reference)
        for file in files:
            if not file.is_file():
                raise HTTPException(404, '找不到所选技能文件')
            skill_context.append({'role': 'user', 'content': '本轮选择的技能规则：\n' + file.read_text(encoding='utf-8-sig')[:32000]})

    policy_context = PolicyContext(owner=approval_owner, entry='canvas-agent',
        workspace_id=payload.canvasId, persona_id=payload.personaId,
        allowed_tools=allowed_tools, restrict_tools=restrict_tools,
        server_ids=frozenset(item for item in role_scope if item in enabled_ids),
        allowed_cli=allowed_cli, requested_server_ids=frozenset(server_ids), mode=payload.toolMode)
    provider, model_name = payload.provider, payload.model
    if payload.personaId and isinstance(locals().get('runtime'), dict):
        pref = runtime.get('preferred_chat_model') or {}
        if not payload.model and isinstance(pref, dict) and pref.get('model'):
            provider = pref.get('provider') or provider
            model_name = pref['model']
    try:
        base, headers, model = main.resolve_chat_provider(provider, model_name, '')
    except Exception:
        base, headers, model = main.resolve_chat_provider(payload.provider, payload.model, '')
    config_snapshot = {
        'provider': provider,
        'model': model,
        'canvas_id': payload.canvasId,
        'persona_id': payload.personaId,
        'skill_name': payload.skillName,
        'skill_reference': payload.skillReference,
        'include_media': payload.includeMedia,
        'server_ids': server_ids,
        'prompt_sha256': _request_hash(payload.prompt),
        'snapshot_sha256': _request_hash(snapshot),
        'history_sha256': _request_hash([item.model_dump(mode='json') for item in payload.history]),
        'resources_sha256': _request_hash([item.model_dump(mode='json') for item in payload.resources]),
        'prompts_sha256': _request_hash([item.model_dump(mode='json') for item in payload.prompts]),
        'skill_context_sha256': _request_hash(skill_context),
        'preapproved_sha256': _request_hash(sorted(payload.preapproved)),
    }
    if payload.toolMode is not ToolMode.EXECUTE:
        config_snapshot['tool_mode'] = payload.toolMode.value
    if payload.contextWindowTokens is not None:
        config_snapshot['context_window_tokens'] = payload.contextWindowTokens
    if payload.enableWeb:
        config_snapshot['web_tools'] = True
    if browser_urls:
        config_snapshot['browser_urls_sha256'] = _request_hash(browser_urls)
    if payload.pluginTools:
        config_snapshot['plugin_tools'] = sorted(set(payload.pluginTools))
    if file_selection is not None:
        config_snapshot['file_selection_sha256'] = _request_hash(file_selection)
    budget = {'max_rounds': payload.maxRounds, 'timeout_seconds': 600}
    if payload.maxTokens is not None:
        budget['max_tokens'] = payload.maxTokens
    if payload.maxCost is not None:
        budget['max_cost'] = payload.maxCost.model_dump(mode='json')
    active_session = {}

    async def work(session):
        active_session['session'] = session
        usage_budget = None
        cost_limit = payload.maxCost
        if payload.maxTokens is not None or cost_limit is not None:
            usage_budget = UsageBudget(limit=payload.maxTokens, cost_limit=cost_limit.amount if cost_limit else None,
                                       currency=cost_limit.currency if cost_limit else '')
        usage = UsageContext(main.USER_DATA_DIR, approval_owner, 'canvas', session.run_id, policy_context.persona_id,
                             provider, usage_budget)
        active_session['usage'] = usage
        context = await _collect_context(payload.resources, payload.prompts, server_ids)
        file_notes = []
        if file_selection is not None:
            from core.agent_files import workspace_format_notes
            file_notes = await asyncio.to_thread(workspace_format_notes, file_selection)
        return await run_agent(base, headers, model, payload.prompt, snapshot, server_ids, emit=session.emit,
            history=[item.model_dump() for item in payload.history],
            preapproved=payload.preapproved,
            include_media=payload.includeMedia,
            approve=make_approver(session.emit, approval_owner),
            tool_recorder=session.recorder,
            context=[*skill_context, *context, *file_notes],
            media=media,
            comfy=comfy_context(payload.canvasId, token),
            dcc=dcc_context(payload.canvasId, token),
            persona_state=persona_state, policy_context=policy_context, max_rounds=payload.maxRounds,
            usage_context=usage, context_window_tokens=payload.contextWindowTokens, enable_web=payload.enableWeb,
            plugin_versions=payload.pluginTools, file_selection=file_selection, browser_urls=browser_urls)

    from core.agent_store import StoreError
    try:
        run = main.AGENT_RUN_MANAGER.submit(
            approval_owner,
            'canvas-agent',
            work,
            target={'canvas_id': payload.canvasId, 'project_id': project_id or '',
                    'canvas_fingerprint': canvas_fingerprint},
            config_snapshot=config_snapshot,
            budget=budget,
            idempotency_key=payload.idempotencyKey.strip(),
            run_id=payload.runId,
        )
    except StoreError as exc:
        raise HTTPException(409, str(exc)) from None

    async def stream():
        yield json.dumps({'type': 'meta', 'run_id': run.run_id}, ensure_ascii=False) + '\n'
        cursor = 0
        while True:
            try:
                current = main.AGENT_RUN_MANAGER.get(approval_owner, run.run_id)
                events = main.AGENT_RUN_MANAGER.events(approval_owner, run.run_id, after=cursor, limit=200)
            except StoreError:
                yield json.dumps({'type': 'error', 'message': '运行记录读取失败；外部操作不会自动重试'},
                                 ensure_ascii=False) + '\n'
                return
            for event in events:
                cursor = max(cursor, int(event.get('cursor') or 0))
                if str(event.get('type') or '').startswith('run_'):
                    continue
                yield json.dumps(event, ensure_ascii=False) + '\n'
            if current.status.value in {'succeeded', 'failed', 'cancelled', 'interrupted'}:
                report = main.AGENT_RUN_MANAGER.report(approval_owner, run.run_id)
                if current.status.value == 'succeeded':
                    yield json.dumps({**report, 'type': 'result'}, ensure_ascii=False) + '\n'
                elif current.status.value == 'cancelled':
                    yield json.dumps({'type': 'error', 'message': '运行已取消'}, ensure_ascii=False) + '\n'
                else:
                    yield json.dumps({'type': 'error', 'message': report.get('error') or
                        'AI 工具任务失败或已中断；请查看运行记录，外部操作不会自动重试'},
                        ensure_ascii=False) + '\n'
                return
            await asyncio.sleep(0.1)

    return StreamingResponse(stream(), media_type='application/x-ndjson',
        headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no', 'X-Agent-Run-Id': run.run_id})


def make_approver(emit, owner):
    """Build the tool approval callback; it blocks the agent until the user decides."""
    import secrets
    from core.generation_data import sanitize

    async def approve(request):
        approval_id = secrets.token_hex(16)
        future = asyncio.get_running_loop().create_future()
        _APPROVALS[approval_id] = (owner, future)
        try:
            await emit({'type': 'approval', 'id': approval_id, 'name': request['name'],
                'tool': request['tool'], 'risk': request['risk'], 'parameters': sanitize(request.get('arguments')),
                'run_id': request.get('run_id', ''), 'step_id': request.get('step_id', ''),
                'operation_id': request.get('operation_id', ''),
                'persist': bool(request.get('persist'))})
            decision = await asyncio.wait_for(future, APPROVAL_TIMEOUT)
        except asyncio.TimeoutError:
            return {'granted': False, 'remember': False}
        finally:
            _APPROVALS.pop(approval_id, None)
        return decision
    return approve
