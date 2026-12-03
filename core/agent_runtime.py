"""Shared model and tool loop for canvas, chat, and role dispatch."""
import asyncio
from contextlib import suppress
from dataclasses import replace
import json
import time

import httpx

from core import node_catalog
from core.agent_context import TODO_TOOL, compact_tool_history, remove_inline_history_images, summarize_tool_history, todo_result
from core.agent_contracts import (
    TOOL_MODE_INSTRUCTIONS,
    PolicyContext,
    RiskLevel,
    SideEffect,
    ToolDescriptor,
    ToolMode,
    ToolResult,
    ToolResultStatus,
)
from core.agent_model_response import model_channel_error, read_stream_envelope, read_model_envelope
from core.agent_tools import ToolGateway, _normalize_arguments
from core.canvas_agent_tools import canvas_config_test_tool, canvas_inspection_tools, canvas_service_query, canvas_tool
from core.comfy_installs import ComfyInstalls
from core.mcp_tools import MCPError, bounded_result, media_from_result, tool_pool
from core.node_plugin_builds import NodePluginBuilds
from core.canvas_proposal import PROPOSAL_SCHEMA, validate_proposal

MEDIA_TEXT = '工具返回了图片内容，已作为图像附在下面。'
SEED_MEDIA_TEXT = '用户随需求送来的参考图，按图里的形状、比例和材质建模。'
MAX_TOOL_ROUNDS = 24
MAX_TOOL_CONTEXT_BYTES = 512000
_RECORDED_BUILTIN_TOOLS = frozenset({
    'comfy_install_dependencies', 'comfy_restart_install',
    'canvas_test_plugin',
})
_COMFY_ACTIONS = frozenset({'comfy_start_test', 'comfy_cancel_build'})
_INSTALL_ACTIONS = frozenset({'comfy_retry_failed_install', 'comfy_cancel_install'})
_COMFY_QUERIES = frozenset({'comfy_list_builds', 'comfy_read_build_candidate', 'comfy_get_dependency_plan',
                            'comfy_read_template', 'comfy_inspect_environment'})
_INSTALL_QUERIES = frozenset({'comfy_find_models', 'comfy_inspect_model_source'})
_PLUGIN_QUERIES = frozenset({'canvas_get_plugin_environment', 'canvas_list_plugin_candidates',
                             'canvas_get_plugin_sdk', 'canvas_get_plugin_candidate'})
_DCC_QUERIES = frozenset({'dcc_list_jobs'})
_ROLE_READ_TOOLS = frozenset({'search_skills', 'read_skill', 'search_tools', 'recall_archive', 'recall_memory',
                              'recall_incident', 'read_desk', 'fs_list', 'fs_read', 'fs_glob', 'fs_grep',
                              'preview_page', 'model_list', 'mcp_servers', 'web_fetch'})


async def settle_job(read, value, event):
    """Wait without spending model calls; disconnecting the chat never resubmits the job."""
    active = {'queued', 'submitting', 'running', 'installing', 'restarting'}
    if value.get('status') not in active:
        return value
    await event({'type': 'comfyJob', 'id': value['id'], 'status': value['status']})
    deadline = time.monotonic() + 1250
    while value.get('status') in active and time.monotonic() < deadline:
        await event({'type': 'progress', 'message': '后台任务执行中，完成后 AI 会继续检查结果并配置节点；停止对话不会重复提交任务。'})
        value = await read(value['id'], 8)
    return value


def _payload_size(payload):
    """Serialized payload size ignoring inline image payloads (they are billed separately)."""
    clone = json.loads(json.dumps(payload, ensure_ascii=False))
    for message in clone.get('messages', []):
        content = message.get('content')
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, dict) and part.get('type') == 'image_url':
                part['image_url'] = {'url': '<image>'}
    return len(json.dumps(clone, ensure_ascii=False).encode())


def _media_message(urls, text=None):
    parts = [{'type': 'text', 'text': text or MEDIA_TEXT}]
    parts.extend({'type': 'image_url', 'image_url': {'url': url}} for url in urls)
    return {'role': 'user', 'content': parts}


def _mcp_gateway(tools, calls, context, preapproved, event, local_tools):
    if not isinstance(context, PolicyContext):
        raise TypeError('policy_context must be a PolicyContext')
    gateway = ToolGateway()
    specs = {tool['function']['name']: tool['function'].get('parameters')
             for tool in tools if tool.get('type') == 'function'}
    allowed = context.allowed_tools
    restricted = context.restrict_tools or bool(allowed)
    matched, granted, registered = set(), set(context.granted_tools), set()
    risks = {'readonly': (RiskLevel.READONLY, SideEffect.NONE),
             'mutating': (RiskLevel.MUTATING, SideEffect.UNKNOWN),
             'destructive': (RiskLevel.DANGEROUS, SideEffect.UNKNOWN),
             'trusted': (RiskLevel.DANGEROUS, SideEffect.UNKNOWN)}
    for name, (session, tool_name, server_id, risk) in calls.items():
        if server_id not in context.server_ids:
            continue
        if context.requested_server_ids and server_id not in context.requested_server_ids:
            continue
        tool_key = f'{server_id}/{tool_name}'
        if restricted and not ({name, tool_name, tool_key} & allowed):
            continue
        matched.add(name)
        if risk == 'trusted' or name in preapproved or tool_key in preapproved:
            granted.add(name)
        level, side_effect = risks.get(risk, (RiskLevel.DANGEROUS, SideEffect.UNKNOWN))

        async def invoke(arguments, session=session, tool_name=tool_name, server_id=server_id):
            display = f'{server_id} / {tool_name}'
            result, urls = await _call_tool(session, tool_name, arguments, display, event)
            return {'result': result, 'urls': urls}

        gateway.register(ToolDescriptor(name=name, source='mcp', schema=specs.get(name) or {},
            handler=invoke, risk=level, side_effect=side_effect,
            scopes=frozenset({server_id}), timeout_ms=120000,
            modes=frozenset(ToolMode) if level == RiskLevel.READONLY else frozenset({ToolMode.EXECUTE})))
        registered.add(name)
    for descriptor in local_tools.values():
        gateway.register(descriptor)
    effective = replace(context, allowed_tools=frozenset(matched | local_tools.keys()), restrict_tools=restricted,
                        granted_tools=frozenset(granted))
    return gateway, effective, registered


def _builtin_tool_result(name, value):
    if not isinstance(value, dict):
        return ToolResult(status=ToolResultStatus.UNKNOWN,
            summary='内置工具返回格式无法确认；不会自动重试', side_effect=SideEffect.UNKNOWN,
            error_code='unconfirmed_result')
    if value.get('denied') is True:
        return ToolResult(status=ToolResultStatus.DENIED,
            summary='内置工具未获授权或拒绝执行', side_effect=SideEffect.NONE,
            error_code='denied')
    if value.get('ok') is False:
        return ToolResult(status=ToolResultStatus.FAILED,
            summary=str(value.get('error') or value.get('output') or '内置工具执行失败')[:500],
            side_effect=SideEffect.UNKNOWN, error_code='handler_failed')
    status = str(value.get('status') or '').casefold()
    if status in ('failed', 'error'):
        return ToolResult(status=ToolResultStatus.FAILED,
            summary=str(value.get('error') or '内置工具执行失败')[:500],
            side_effect=SideEffect.UNKNOWN, error_code='handler_failed')
    if status in ('denied', 'rejected'):
        return ToolResult(status=ToolResultStatus.DENIED,
            summary='内置工具未获授权或拒绝执行', side_effect=SideEffect.NONE,
            error_code='denied')
    if status in ('queued', 'submitting', 'running', 'installing', 'restarting',
                  'paused', 'cancelling', 'uncertain', 'verification_required'):
        return ToolResult(status=ToolResultStatus.UNKNOWN,
            summary='内置工具仍在执行或结果未确认；不会自动重试',
            side_effect=SideEffect.UNKNOWN, error_code='unconfirmed_result')
    if name in ('comfy_install_dependencies', 'comfy_restart_install') and status in ('staged', 'restart_required'):
        return ToolResult(status=ToolResultStatus.UNKNOWN,
            summary='安装或重启尚未完成验证；不会自动重试',
            side_effect=SideEffect.UNKNOWN, error_code='unconfirmed_result')
    if name in ('comfy_cancel_install', 'comfy_cancel_build') and status == 'cancelled':
        return ToolResult(status=ToolResultStatus.UNKNOWN,
            summary='已停止本地监控；已派发的外部任务可能仍在执行',
            side_effect=SideEffect.UNKNOWN, error_code='unconfirmed_result')
    if (status in ('succeeded', 'passed', 'installed', 'completed', 'ready', 'verified')
            or value.get('ok') is True
            or name == 'comfy_retry_failed_install' and status == 'prepared'
            or name in ('dcc_send_assets', 'dcc_import_products')
            or not status):
        return ToolResult(status=ToolResultStatus.COMPLETED, summary='内置工具调用完成',
            side_effect=SideEffect.UNKNOWN)
    return ToolResult(status=ToolResultStatus.UNKNOWN,
        summary='内置工具结果尚未确认；不会自动重试', side_effect=SideEffect.UNKNOWN,
        error_code='unconfirmed_result')


def _builtin_action(spec, call, timeout_ms):
    function = spec['function']
    name = function['name']

    async def invoke(arguments):
        value = await call(name, arguments)
        return replace(_builtin_tool_result(name, value), data=value if isinstance(value, dict) else {})

    return ToolDescriptor(name=name, source='builtin', schema=function['parameters'],
                          handler=invoke, risk=RiskLevel.MUTATING, timeout_ms=timeout_ms)


async def _recorded_builtin(name, arguments, *, operation_id, step_id, recorder, invoke):
    if recorder is None:
        return await invoke()
    try:
        _, arguments_hash = _normalize_arguments(arguments)
    except Exception as exc:
        raise MCPError('工具参数无效，未执行') from exc
    try:
        call_id = recorder.prepare(
            tool_name=name,
            tool_revision='1',
            arguments_hash=arguments_hash,
            operation_id=operation_id or f'op-{arguments_hash[:24]}',
            step_id=step_id,
        )
        if not isinstance(call_id, str) or not call_id:
            raise ValueError('recorder returned an invalid call id')
    except Exception as exc:
        raise MCPError('工具调用未能持久化，未执行') from exc
    try:
        recorder.dispatched(call_id)
    except Exception as exc:
        with suppress(Exception):
            recorder.finish(call_id, ToolResult(status=ToolResultStatus.FAILED,
                summary='工具派发状态未能持久化，未执行', side_effect=SideEffect.NONE,
                error_code='recording_failed'))
        raise MCPError('工具派发状态未能持久化，未执行') from exc
    try:
        value = await invoke()
    except asyncio.CancelledError:
        with suppress(Exception):
            recorder.finish(call_id, ToolResult(status=ToolResultStatus.UNKNOWN,
                summary='工具执行被取消；副作用状态未知，不会自动重试',
                side_effect=SideEffect.UNKNOWN, error_code='cancelled'))
        raise
    except Exception as exc:
        with suppress(Exception):
            recorder.finish(call_id, ToolResult(status=ToolResultStatus.UNKNOWN,
                summary='工具已派发但执行结果未知；不会自动重试',
                side_effect=SideEffect.UNKNOWN, error_code='handler_error'))
        raise MCPError('工具已派发但执行结果未知；不会自动重试') from exc
    try:
        recorder.finish(call_id, _builtin_tool_result(name, value))
    except Exception as exc:
        raise MCPError('工具已执行但结果未能持久化；不会自动重试') from exc
    return value


async def run_model(base, headers, model, messages, server_ids, *, snapshot=None, options=None, emit=None,
                    approve=None, preapproved=None, include_media=True, comfy=None, dcc=None,
                    seed_media=None, max_rounds=None, stream_text=None, extra_inputs=None,
                    persona_state=None, step_guard=None, readonly_tools=False, policy_context=None,
                    tool_recorder=None, suspend_for_approval=False, checkpoint=None, usage_context=None,
                    context_window_tokens=None, enable_web=False, plugin_versions=(), file_selection=None,
                    browser_urls=(), writable_tools=(), ask=None, desktop=''):
    """Run one bounded tool loop.

    approve: async callback ``({'name','tool','risk','arguments'}) -> {'granted': bool, 'remember': bool}``.
    preapproved: tool keys the user already allowed for this session.
    writable_tools: 只读会话里仍然放行的写工具（例如角色改自己的记忆），其余写工具照旧剔除。
    stream_text: async callback receiving answer deltas; when set the request streams.
    ask: async callback ``(form_payload) -> answers | None``; when supplied the model may call
        ``ask_user`` to pop a structured form and block until the user fills it.
    desktop: 非空表示用户在这一轮打开了桌面控制（值当轮 run id 用）；只在这时才挂鼠标键盘工具。
    extra_inputs: async callback returning user interjections to merge before the next round.
    policy_context: when supplied, every MCP call crosses the unified policy gateway.
    """
    async def event(item):
        if emit:
            await emit(item)

    async def check_usage_budget():
        budget = usage_context.budget if usage_context is not None else None
        reason = budget.stop_reason() if budget is not None else ''
        if reason:
            await event({'type': 'progress', 'message': reason})
            raise MCPError(reason)
    # 记录本轮是否已经在流里吐过正文；只有「一个字都没出」时才允许降级重试，避免重复输出。
    stream_state = {'sent': False}
    preapproved = set(preapproved or ())
    writable_tools = frozenset(writable_tools or ())
    remembered = []
    comfy_names = set()
    plugins, plugin_names = None, set()
    installs, install_names = None, set()
    discovery_errors = []
    async def discovery_error(item):
        discovery_errors.append({key: value for key, value in item.items() if key != 'type'})
        await event(item)
    async with tool_pool(server_ids, on_error=discovery_error) as (tools, calls):
        tools = list(tools)
        local_tools = {}
        proposal = None
        mode = policy_context.mode if policy_context is not None else ToolMode.EXECUTE
        if snapshot is not None:
            for spec, descriptor in canvas_inspection_tools(snapshot):
                tools.append(spec)
                local_tools[descriptor.name] = descriptor

            async def propose_workflow(arguments):
                nonlocal proposal
                try:
                    submitted = validate_proposal(arguments, snapshot)
                    for item in submitted['nodes']:
                        if item['type'] == 'comfy':
                            if not comfy:
                                raise MCPError('当前会话没有 ComfyUI 构建上下文')
                            await comfy.check_node(item['fields'])
                except (MCPError, ValueError, TypeError, KeyError) as exc:
                    return {'error': str(exc)[:400]}
                proposal = submitted
                return {'status': 'proposed', 'summary': proposal['summary'], 'notApplied': True}

            if mode in (ToolMode.EXECUTE, ToolMode.PLAN):
                spec, descriptor = canvas_tool('canvas_propose_workflow',
                    '提交新增节点、修改文本和连线的候选方案；用户采用后才生效。不会运行节点。',
                    PROPOSAL_SCHEMA, propose_workflow, modes=frozenset({ToolMode.EXECUTE, ToolMode.PLAN}))
                tools.append(spec)
                local_tools[descriptor.name] = descriptor
            if mode is ToolMode.EXECUTE:
                spec, descriptor = canvas_config_test_tool()
                tools.append(spec)
                local_tools[descriptor.name] = descriptor
            if (mode is ToolMode.EXECUTE and not readonly_tools and policy_context is not None
                    and (not (policy_context.restrict_tools or policy_context.allowed_tools)
                         or 'unity_generate_ground' in policy_context.allowed_tools)):
                unity = {'type': 'function', 'function': {
                    'name': 'unity_generate_ground',
                    'description': ('在【当前已打开的 Unity 编辑器】里生成 PlaneGenerator 地表。用户只给一张参考图和一句自然语言，'
                        '所有几何参数必须由你从图片和描述中推断，绝对不要让用户填写。会自动读取当前场景、自动找参考对象、'
                        '自动建输出目录、先 DryRun 预检通过后才正式生成。points 是世界 XZ 坐标（x=世界X，y=世界Z），'
                        '按轮廓顺序、至少3个不重复点、不要重复首点；多层叠加用不同 height 避免共面。'
                        '生成需要用户审批。返回场景路径、参考对象、材质配色和 Error。'
                        '若结果不确定，请先检查场景状态再考虑重新提交。'),
                    'parameters': {'type': 'object', 'properties': {
                        'instruction': {'type': 'string', 'description': '用户的原始要求，简短记录'},
                        'regions': {'type': 'array', 'minItems': 1, 'maxItems': 12,
                            'description': '按参考图推断出的图层：每个是一个封闭轮廓 + 色档 + 高度',
                            'items': {'type': 'object', 'properties': {
                                'slot': {'type': 'integer', 'minimum': 0, 'maximum': 11, 'description': 'UV 颜色档位 0-11'},
                                'height': {'type': 'number', 'description': '世界 Y 高度（米）'},
                                'points': {'type': 'array', 'minItems': 3, 'maxItems': 256,
                                    'items': {'type': 'array', 'items': {'type': 'number'}, 'minItems': 2, 'maxItems': 2}}
                            }, 'required': ['slot', 'height', 'points'], 'additionalProperties': False}},
                        'reference': {'type': 'string', 'description': '可选：参考对象层级路径；留空自动在场景里找'},
                        'root_name': {'type': 'string', 'description': '可选：新根节点名；留空自动生成唯一名字'},
                        'output_folder': {'type': 'string', 'description': '可选：Assets/ 下输出目录；留空自动创建'},
                        'save_scene': {'type': 'boolean', 'description': '是否保存场景，默认 false'}
                    }, 'required': ['instruction', 'regions'], 'additionalProperties': False}
                }}

                async def generate_unity_ground(_name, arguments):
                    from core import uloop_ground
                    return await asyncio.to_thread(uloop_ground.generate, arguments)

                tools.append(unity)
                local_tools['unity_generate_ground'] = _builtin_action(unity, generate_unity_ground, 650_000)

            def add_service_tools(specs, queries, call, *, actions=(), timeout_ms=120_000):
                native_names = set()
                restricted = policy_context and (policy_context.restrict_tools or policy_context.allowed_tools)
                for spec in specs:
                    name = spec['function']['name']
                    if restricted and name not in policy_context.allowed_tools:
                        continue
                    if name in actions:
                        if mode is ToolMode.EXECUTE and not readonly_tools and policy_context is not None:
                            tools.append(spec)
                            local_tools[name] = _builtin_action(spec, call, timeout_ms)
                    elif name not in queries:
                        tools.append(spec)
                        native_names.add(name)
                    elif mode is ToolMode.EXECUTE:
                        tools.append(spec)
                        local_tools[name] = canvas_service_query(spec, call)
                return native_names

            if comfy:
                async def invoke_comfy(name, arguments):
                    value = await comfy.call(name, arguments)
                    return await settle_job(comfy.get, value, event) if name == 'comfy_start_test' else value

                installs = ComfyInstalls(comfy)
                install_names = add_service_tools(installs.tools(), _INSTALL_QUERIES, installs.call,
                                                  actions=_INSTALL_ACTIONS)
                plugins = NodePluginBuilds(comfy)
                plugin_names = add_service_tools(plugins.tools(), _PLUGIN_QUERIES, plugins.call_async,
                                                 actions={'canvas_install_plugin'})
                comfy_names = add_service_tools(comfy.tools(), _COMFY_QUERIES, invoke_comfy,
                                                actions=_COMFY_ACTIONS, timeout_ms=1_280_000)
            if dcc:
                add_service_tools(dcc.tools(), _DCC_QUERIES, dcc.call,
                                  actions={'dcc_send_assets', 'dcc_import_products'})
        if persona_state:
            from core.persona_runtime import fixed_tool_specs
            mutating = {'write_desk', 'call_persona', 'fs_write', 'fs_edit',
                        'memory_write', 'memory_forget', 'global_rule_write', 'setting_update', 'persona_update',
                        'model_preference', 'mcp_toggle', 'shell_run', 'browser_click', 'browser_type'}
            tools += [tool for tool in fixed_tool_specs()
                      if (tool['function']['name'] != 'recall_memory' or persona_state.get('memory'))
                      and (not readonly_tools or tool['function']['name'] not in mutating
                           or tool['function']['name'] in writable_tools)]
            if persona_state.get('captain') and not readonly_tools:
                tools += [
                    {'type': 'function', 'function': {'name': 'command_member', 'description': '把产物和完成清单交给一名队员。追问时填 session_id 或设 latest_session 为 true。', 'parameters': {'type': 'object', 'properties': {'persona_id': {'type': 'string'}, 'artifact': {'type': 'string'}, 'acceptance': {'type': 'string'}, 'session_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'}, 'latest_session': {'type': 'boolean'}}, 'required': ['persona_id', 'artifact'], 'additionalProperties': False}}},
                    {'type': 'function', 'function': {'name': 'assist_member', 'description': '让队员只读查看并回答。追问时填 session_id 或设 latest_session 为 true。', 'parameters': {'type': 'object', 'properties': {'persona_id': {'type': 'string'}, 'question': {'type': 'string'}, 'session_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'}, 'latest_session': {'type': 'boolean'}}, 'required': ['persona_id', 'question'], 'additionalProperties': False}}},
                ]
        read_only_mode = mode is not ToolMode.EXECUTE
        report_target = None
        move_preview = None
        edit_target = None
        close_delegate = persona_state.get('close_delegate') if persona_state else None
        if close_delegate and policy_context is not None and not readonly_tools and not read_only_mode:
            name = 'close_member_session'
            if not (policy_context.restrict_tools or policy_context.allowed_tools) or name in policy_context.allowed_tools:
                schema = {'type': 'object', 'properties': {
                    'persona_id': {'type': 'string', 'minLength': 1, 'maxLength': 128},
                    'session_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'},
                }, 'required': ['persona_id', 'session_id'], 'additionalProperties': False}
                tools.append({'type': 'function', 'function': {'name': name, 'parameters': schema,
                    'description': '经用户审批结束指定成员子会话，保留历史。只在用户要求结束该会话时调用。'}})
                local_tools[name] = ToolDescriptor(name=name, source='builtin', schema=schema,
                    handler=close_delegate, risk=RiskLevel.MUTATING)
        if file_selection is not None and policy_context is not None:
            from core.agent_files import selected_edit_tool, selected_file_tools, selected_move_tool, selected_report_tool
            from core.agent_tasks import selected_task_tools
            selected_tools = list(selected_file_tools(file_selection))
            if not readonly_tools and mode is ToolMode.EXECUTE:
                selected_tools.extend(selected_task_tools(file_selection))
                spec, descriptor, report_target = selected_report_tool(
                    file_selection, usage_context.session if usage_context is not None else '')
                selected_tools.append((spec, descriptor))
                move = selected_move_tool(file_selection)
                if move:
                    spec, descriptor, move_preview = move
                    selected_tools.append((spec, descriptor))
                edit = selected_edit_tool(file_selection)
                if edit:
                    spec, descriptor, edit_target = edit
                    selected_tools.append((spec, descriptor))
            for spec, descriptor in selected_tools:
                if (policy_context.restrict_tools or policy_context.allowed_tools) and descriptor.name not in policy_context.allowed_tools:
                    continue
                local_tools[descriptor.name] = descriptor
                tools.append(spec)
        set_pin = persona_state.get('memory_pin') if persona_state else None
        if (set_pin and policy_context is not None and not read_only_mode
                and (not readonly_tools or 'pin_memory' in writable_tools)):
            for name, pinned, label in (('pin_memory', True, '固定'), ('unpin_memory', False, '取消固定')):
                if (policy_context.restrict_tools or policy_context.allowed_tools) and name not in policy_context.allowed_tools:
                    continue
                schema = {'type': 'object', 'properties': {'text': {
                    'type': 'string', 'minLength': 1, 'maxLength': 1200,
                }}, 'required': ['text'], 'additionalProperties': False}

                async def update_pin(arguments, value=pinned):
                    return set_pin(arguments['text'], value)

                tools.append({'type': 'function', 'function': {'name': name,
                    'description': f'{label}已有的当前角色记忆，传入记忆原文，需要用户审批。', 'parameters': schema}})
                local_tools[name] = ToolDescriptor(name=name, source='builtin', schema=schema,
                    handler=update_pin, risk=RiskLevel.MUTATING, side_effect=SideEffect.REVERSIBLE)
        if (enable_web or browser_urls) and policy_context is not None:
            from core.agent_web import web_tools
            budget = usage_context.budget if usage_context is not None else None
            for spec, descriptor in web_tools(enabled=enable_web, allowed_urls=browser_urls):
                if mode not in descriptor.modes or (readonly_tools and descriptor.risk != RiskLevel.READONLY):
                    continue
                if budget is not None and budget.cost_limit is not None and descriptor.risk == RiskLevel.EXTERNAL_PAID:
                    continue
                allowed_names = {descriptor.name}
                if browser_urls and descriptor.name == 'web_fetch':
                    allowed_names.add('browser_snapshot')
                if (policy_context.restrict_tools or policy_context.allowed_tools) and not (allowed_names & policy_context.allowed_tools):
                    continue
                local_tools[descriptor.name] = descriptor
                tools.append(spec)
        if plugin_versions and policy_context is not None:
            from core.agent_plugin_tools import plugin_tools
            for spec, descriptor in plugin_tools(plugin_versions):
                if (policy_context.restrict_tools or policy_context.allowed_tools) and descriptor.name not in policy_context.allowed_tools:
                    continue
                local_tools[descriptor.name] = descriptor
                tools.append(spec)
        if policy_context is not None:
            # Resident capability tools: catalog + four entry points, full schemas loaded on demand.
            from core import capability_catalog
            for spec, descriptor in capability_catalog.tools(
                    policy_context, owner=policy_context.owner, emit=event):
                local_tools[descriptor.name] = descriptor
                tools.append(spec)
        if ask is not None:
            # 结构化追问：会话里有回填通道时才挂这个工具，其它渠道（画布、子代理）不暴露。
            from core.agent_ask import ASK_SPEC, WAIT_TIMEOUT_MS

            async def ask_user(arguments):
                answers = await ask(arguments)
                if not answers:
                    return {'answered': False,
                            'detail': '用户没有填写表单（超时或关闭）。请改用一句话追问，不要重复弹表。'}
                return {'answered': True, 'answers': answers}

            spec = ASK_SPEC
            local_tools['ask_user'] = ToolDescriptor(
                name='ask_user', source='builtin', schema=spec['function']['parameters'],
                handler=ask_user, risk=RiskLevel.READONLY, timeout_ms=WAIT_TIMEOUT_MS,
                modes=frozenset({ToolMode.EXECUTE, ToolMode.PLAN}))
            tools.append(spec)
        if desktop and policy_context is not None and mode is ToolMode.EXECUTE and not read_only_mode:
            # 系统级桌面控制：只在用户在对话页显式打开开关的这一轮挂上，动作本身就不再逐个弹授权。
            from core import desktop_control
            ok, reason = desktop_control.available()
            if ok:
                desktop_control.reset_run(str(desktop))
                for spec, descriptor in desktop_control.tools():
                    local_tools[descriptor.name] = descriptor
                    tools.append(spec)
                    preapproved.add(descriptor.name)
                await event({'type': 'desktop_state', 'enabled': True,
                             'detail': '桌面控制已开启：可截屏、移鼠标、按键'})
            else:
                await event({'type': 'progress', 'message': '桌面控制没启用：%s' % reason})
        if (snapshot is not None and policy_context is not None and not readonly_tools
                and (not read_only_mode or mode is ToolMode.PLAN)
                and (not (policy_context.restrict_tools or policy_context.allowed_tools)
                     or 'todo_write' in policy_context.allowed_tools)):
            async def set_todo(arguments):
                try:
                    result = todo_result(arguments)
                except ValueError as exc:
                    return {'error': str(exc)}
                await event({'type': 'todo', 'items': result['todos']})
                return result

            function = TODO_TOOL['function']
            spec, descriptor = canvas_tool(function['name'], function['description'], function['parameters'],
                set_todo, modes=frozenset({ToolMode.EXECUTE, ToolMode.PLAN}))
            tools.append(spec)
            local_tools[descriptor.name] = descriptor
        if read_only_mode:
            allowed_names = (_ROLE_READ_TOOLS - calls.keys()) | local_tools.keys() | {
                name for name, item in calls.items() if item[3] == 'readonly'}
            tools = [tool for tool in tools if tool['function']['name'] in allowed_names]
            instruction = TOOL_MODE_INSTRUCTIONS[mode]
            if messages and messages[0].get('role') == 'system' and isinstance(messages[0].get('content'), str):
                from core.canvas_agent_prompt import insert_before_canvas_safety
                messages = [{**messages[0], 'content': insert_before_canvas_safety(messages[0]['content'], instruction)},
                            *messages[1:]]
            else:
                messages = [{'role': 'system', 'content': instruction}, *messages]
        if readonly_tools or read_only_mode:
            dropped = {name for name, item in calls.items()
                       if item[3] != 'readonly' and name not in writable_tools}
            calls = {name: item for name, item in calls.items() if name not in dropped}
            tools = [tool for tool in tools if tool['function']['name'] not in dropped]
        gateway, effective_context = None, None
        if policy_context is not None:
            discovered_names = set(calls)
            gateway, effective_context, registered = _mcp_gateway(
                tools, calls, policy_context, preapproved, event, local_tools)
            calls = {name: item for name, item in calls.items() if name in registered}
            tools = [tool for tool in tools if tool['function']['name'] not in discovered_names
                     or tool['function']['name'] in registered]
        elif local_tools:
            # Legacy callers without policy metadata can still inspect their supplied snapshot.
            gateway, effective_context, _ = _mcp_gateway(
                tools, {}, PolicyContext(owner='local', entry='canvas-inspection'), (), event, local_tools)
        if readonly_tools:
            readonly_names = (_ROLE_READ_TOOLS | calls.keys() | writable_tools
                              | {name for name, tool in local_tools.items() if tool.risk is RiskLevel.READONLY})
            tools = [tool for tool in tools if tool['function']['name'] in readonly_names]
        deferred_tools = {}
        visible_mcp = set(calls)
        if persona_state and len(calls) > 20:
            deferred_tools = {tool['function']['name']: tool for tool in tools
                              if tool['function']['name'] in calls}
            visible_mcp.clear()
        base_tools = [tool for tool in tools if tool['function']['name'] not in deferred_tools]
        trace, usage, called = list(discovery_errors), [], set()
        invalid_json_counts = {}
        media_urls = []
        media_messages = []
        if seed_media:
            seeded = _media_message(list(seed_media)[:6], text=SEED_MEDIA_TEXT)
            messages.append(seeded)
            media_messages.append(seeded)
            await event({'type': 'progress', 'message': '已附上 %d 张参考图' % (len(seeded['content']) - 1)})
        rounds = int(max_rounds or MAX_TOOL_ROUNDS)
        stream_flags = {'stream': True, 'stream_options': {'include_usage': True}} if stream_text is not None else {}
        model_compaction_attempted = False
        # ponytail: ASCII source averages multiple bytes per token, while CJK needs a tighter budget.
        # Use serialized text size as a conservative estimate until providers expose a tokenizer.
        context_limit = min(MAX_TOOL_CONTEXT_BYTES, context_window_tokens * 2 * 85 // 100
                            ) if context_window_tokens else MAX_TOOL_CONTEXT_BYTES
        async with httpx.AsyncClient(timeout=120, trust_env=False) as client:
            start_round = checkpoint['round'] if checkpoint else 0
            if checkpoint:
                messages = checkpoint['messages']
                called.update(checkpoint['called'])
                visible_mcp.update(name for name in checkpoint.get('visible_mcp', ()) if name in deferred_tools)
                if snapshot is not None and checkpoint.get('proposal') is not None:
                    proposal = validate_proposal(checkpoint['proposal'], snapshot)
            for round_index in range(start_round, rounds + 1):
                await event({'type': 'progress', 'message': f'AI 正在处理，第 {round_index + 1} 轮'})
                tools = base_tools + [tool for name, tool in deferred_tools.items() if name in visible_mcp]
                advertised_mcp = visible_mcp.copy()
                resumed = checkpoint if round_index == start_round else None
                if resumed:
                    advertised_mcp = set(resumed.get('advertised_mcp', advertised_mcp))
                    requested = resumed['pending']
                else:
                    # 用户中途插话：在下一轮开始前并入对话，让正在跑的这一轮也能听见。
                    if extra_inputs is not None:
                        try:
                            pending = await extra_inputs()
                        except Exception:
                            pending = []
                        for item in pending or ():
                            item = str(item or '').strip()
                            if not item:
                                continue
                            messages.append({'role': 'user',
                                             'content': '用户在你执行过程中插话，优先满足：' + item})
                            await event({'type': 'interject', 'text': item, 'applied': True})
                    if not read_only_mode and max_rounds and rounds - round_index == 5:
                        messages.append({'role': 'user', 'content':
                            '只剩 5 轮工具调用。立刻收敛：先把当前成果导出到规定路径并确认文件存在，再停止扩展。'})
                    if round_index == rounds:
                        tools = []
                        messages.append({'role': 'user', 'content': '工具调用额度已用完。请总结实际已完成的内容、已有产出以及待办事项。'})
                    payload = dict(model=model, messages=messages, **stream_flags, **(options or {}))
                    if tools:
                        payload['tools'] = tools
                    context_size = _payload_size(payload)
                    if (context_size > context_limit and not model_compaction_attempted
                            and (usage_context is None or usage_context.budget is None)):
                        model_compaction_attempted = True
                        candidate, rounds_summarized = await summarize_tool_history(
                            messages, client, base.rstrip('/') + '/chat/completions', headers, model,
                            usage_context=usage_context)
                        candidate_size = _payload_size({**payload, 'messages': candidate}) if rounds_summarized else context_size
                        if candidate_size < context_size:
                            messages = payload['messages'] = candidate
                            await event({'type': 'compact', 'level': 'model', 'before_bytes': context_size,
                                         'after_bytes': candidate_size, 'summarized_rounds': rounds_summarized})
                            context_size = candidate_size
                    if context_size > context_limit:
                        messages, shortened = compact_tool_history(messages)
                        payload['messages'] = messages
                        remaining_size = _payload_size(payload)
                        if shortened:
                            await event({'type': 'compact', 'level': 'local',
                                         'before_bytes': context_size, 'after_bytes': remaining_size,
                                         'shortened_results': shortened})
                        context_size = remaining_size
                    if context_size > context_limit:
                        if context_limit < MAX_TOOL_CONTEXT_BYTES:
                            raise MCPError('工具调用上下文超过配置的模型窗口预算，请拆分任务')
                        raise MCPError('工具调用上下文超过 512 KiB，请拆分任务')
                    media_retry = False
                    while True:
                        await check_usage_budget()
                        try:
                            async with client.stream('POST', base.rstrip('/') + '/chat/completions', headers=headers, json=payload) as response:
                                if response.status_code >= 400:
                                    raise await model_channel_error(response, headers)
                                if stream_text is not None:
                                    async def relay(text, callback=stream_text):
                                        stream_state['sent'] = True
                                        await callback(text)
                                    envelope = await read_stream_envelope(response, relay)
                                else:
                                    envelope = await read_model_envelope(response)
                            break
                        except MCPError:
                            # 渠道不支持「流式 + 工具调用」时退回一次性响应，否则整条对话会直接不可用。
                            if stream_text is not None and not stream_state['sent']:
                                stream_text = None
                                stream_flags = {}
                                payload = dict(model=model, messages=messages, **(options or {}))
                                if tools:
                                    payload['tools'] = tools
                                continue
                            # A channel without vision support rejects inline images; retry without them once.
                            # Only the media messages this run added are removed; user reference images stay.
                            if include_media and media_messages and not media_retry:
                                media_retry = True
                                include_media = False
                                messages = [item for item in messages if not any(item is media for media in media_messages)]
                                payload = dict(model=model, messages=messages, **stream_flags, **(options or {}))
                                if tools:
                                    payload['tools'] = tools
                                continue
                            raise
                    if usage_context is not None:
                        await usage_context.record_async(model, envelope.get('usage'))
                    choice = envelope['choices'][0]
                    if choice.get('finish_reason') in ('length', 'max_tokens'):
                        raise MCPError('模型输出被截断，请缩小任务后重试')
                    message = choice['message']
                    usage.append(envelope.get('usage', {}))
                    requested = message.get('tool_calls') or []
                    if not requested:
                        text = message.get('content') or ''
                        blocked = '' if read_only_mode else _block_unfinished(persona_state, called, text)
                        if blocked:
                            text = blocked
                        return dict(text=text, proposal=proposal, trace=trace, usage=usage,
                            remembered=remembered, done=not blocked)
                    if round_index == rounds or len(requested) > 8:
                        return dict(text=message.get('content') or '工具调用达到上限。当前结果已保留，可拆分任务后继续。',
                                    proposal=proposal, trace=trace, usage=usage, remembered=remembered, done=False)
                    messages.append({key: message[key] for key in ('role', 'content', 'tool_calls') if key in message})
                for call_index, call in enumerate(requested):
                    await check_usage_budget()
                    name = call['function']['name']
                    display = f'{calls[name][2]} / {calls[name][1]}' if name in calls else name
                    await event({'type': 'tool', 'name': display, 'status': 'running'})
                    status = 'completed'
                    failure = ''
                    builtin_value = None
                    try:
                        arguments = json.loads(call['function']['arguments'])
                        invalid_json_counts.pop(name, None)
                        if not isinstance(arguments, dict):
                            raise MCPError('工具参数必须是对象')
                        if read_only_mode and name not in allowed_names:
                            raise MCPError('当前工具模式只允许查询，不能执行该工具')
                        if readonly_tools and name not in readonly_names and name not in writable_tools:
                            raise MCPError('当前角色调用仅允许只读工具')
                        if name in deferred_tools and name not in advertised_mcp:
                            raise MCPError('请先用 search_tools 查找该工具，等待加载参数说明后再调用')
                        if name == 'search_tools' and persona_state and deferred_tools:
                            matches = _search_role_tools(arguments, persona_state, calls)
                            visible_mcp.update(item['name'] for item in matches)
                            result = json.dumps(matches, ensure_ascii=False)
                        elif persona_state and name in ('search_skills', 'read_skill', 'search_tools', 'recall_archive', 'recall_memory', 'recall_incident', 'read_desk', 'write_desk', 'call_persona', 'command_member', 'assist_member',
                                                        'fs_list', 'fs_read', 'fs_write', 'fs_edit', 'fs_glob', 'fs_grep', 'preview_page',
                                                        'memory_write', 'memory_forget', 'global_rule_write', 'setting_update', 'persona_update',
                                                        'model_list', 'model_preference', 'mcp_servers', 'mcp_toggle',
                                                        'shell_run', 'web_fetch', 'notify', 'stage_file'):
                            result = await _persona_tool_result(name, arguments, persona_state, calls, approve=approve)
                        elif name in install_names and snapshot is not None:
                            if name in ('comfy_install_dependencies', 'comfy_restart_install'):
                                install = installs.read(arguments['install_id'])
                                if name == 'comfy_install_dependencies' and arguments['revision'] != install['revision']:
                                    raise MCPError('安装版本已变化')
                                restarting = name == 'comfy_restart_install'
                                already_approved = install.get('restartApprovedRevision' if restarting else 'approvedRevision') == install['revision']
                                if approve is None and not already_approved:
                                    raise MCPError('当前渠道未配置第三方插件安装授权入口')
                                decision = {'granted': True} if already_approved else await approve({'name': '重启受管 ComfyUI 实例' if restarting else '下载 ComfyUI 模型' if install.get('kind') == 'model' else '安装 ComfyUI 第三方插件',
                                    'tool': 'comfy.install/' + install['revision'], 'risk': 'mutating',
                                    'arguments': {'instance': install['instance'], 'packages': install['packages'],
                                                  'risk': '仅重启本工具启动的空闲实例；外部实例不强杀' if restarting else install['risk'], 'revision': install['revision']}})
                                if not isinstance(decision, dict) or not decision.get('granted'):
                                    value = {'denied': True, 'error': '未获得当前固定版本插件的安装授权'}
                                    status = 'denied'
                                    builtin_value = value
                                else:
                                    async def invoke_install():
                                        installed = await installs.restart(install['id']) if restarting else await installs.start(install['id'], install['revision'], allow_scripts=True)
                                        if not installed.get('denied'):
                                            installed = await settle_job(installs.get, installed, event)
                                        return installed
                                    value = await _recorded_builtin(name, arguments,
                                        operation_id=str(call.get('id') or ''), step_id=f'round-{round_index}',
                                        recorder=tool_recorder, invoke=invoke_install)
                                    builtin_value = value
                            else:
                                value = await installs.call(name, arguments)
                            result = json.dumps(value, ensure_ascii=False)
                        elif name in plugin_names and snapshot is not None:
                            worker_revision = ''
                            if name == 'canvas_test_plugin':
                                plugin = plugins.read(arguments['candidate_id'])
                                if plugin['definition']['execution']['kind'] == 'worker.python' and plugin.get('trustedRevision') != plugin['revision']:
                                    if approve is None:
                                        raise MCPError('当前渠道没有可信 worker 授权入口')
                                    decision = await approve({'name': '测试第三方 Python worker',
                                        'tool': 'canvas.worker/' + plugin['revision'], 'risk': 'mutating',
                                        'arguments': {'typeId': plugin['definition']['typeId'], 'revision': plugin['revision'],
                                            'code': plugin['definition']['execution']['code'],
                                            'dependencies': plugin['definition']['execution'].get('dependencies', []),
                                            'permissions': '不是操作系统沙箱，可访问当前用户文件、网络并创建进程。所列PyPI wheel依赖将在当前账号的独立目录安装，不改宿主/ComfyUI。仅授权可信代码和包。'}})
                                    if not isinstance(decision, dict) or not decision.get('granted'):
                                        raise MCPError('未授权 worker 代码，未执行测试')
                                    worker_revision = plugin['revision']
                            async def invoke_plugin():
                                if worker_revision:
                                    plugins.approve_worker(arguments['candidate_id'], worker_revision)
                                return await plugins.call_async(name, arguments)
                            if name in _RECORDED_BUILTIN_TOOLS:
                                value = await _recorded_builtin(name, arguments,
                                    operation_id=str(call.get('id') or ''), step_id=f'round-{round_index}',
                                    recorder=tool_recorder, invoke=invoke_plugin)
                            else:
                                value = await invoke_plugin()
                            builtin_value = value
                            if name == 'canvas_test_plugin' and value.get('status') == 'failed':
                                status = 'failed'
                                failures = [f"测试{item['index'] + 1}：{item.get('error') or '实际输出与预期不符'}"
                                            for item in value['report']['results'] if not item['passed']]
                                failure = ('节点测试未通过；' + '；'.join(failures))[:1200]
                            if name == 'canvas_propose_plugin':
                                proposal = validate_proposal(value['proposal'], snapshot)
                            result = json.dumps(value, ensure_ascii=False)
                        elif name in comfy_names and snapshot is not None:
                            value = await comfy.call(name, arguments)
                            if name == 'comfy_propose_node':
                                proposal = validate_proposal(value['proposal'], snapshot)
                            result = json.dumps(value, ensure_ascii=False)
                        elif name in local_tools or (policy_context is not None and name in calls):
                            from core.generation_data import sanitize
                            if name in local_tools:
                                tool_key, risk = name, local_tools[name].risk.value
                            else:
                                _, tool_name, server_id, risk = calls[name]
                                tool_key = f'{server_id}/{tool_name}'
                            approval_response = None
                            deferred = None
                            saved_decision = resumed['decision'] if resumed and call_index == 0 else None

                            async def gateway_approve(request):
                                nonlocal approval_response, deferred
                                fingerprint = [tool_key, request['tool_revision'], request['arguments_hash'], risk]
                                if saved_decision:
                                    return saved_decision['allow'] and saved_decision['fingerprint'] == fingerprint
                                preview = sanitize(request['arguments'])
                                if name == 'workspace_write_report' and report_target is not None:
                                    from core.agent_runs import _redact_text
                                    content = request['arguments']['content']
                                    target = str(report_target)
                                    if (not content.strip() or preview['content'] != content or _redact_text(content) != content
                                            or sanitize(target) != target or _redact_text(target) != target):
                                        return False
                                    preview['target'] = target
                                if name == 'workspace_move_files' and move_preview is not None:
                                    from core.agent_runs import _redact_text
                                    moves = move_preview(request['arguments'])
                                    if sanitize(moves) != moves or any(_redact_text(path) != path
                                                for move in moves for path in move.values()):
                                        return False
                                    preview['moves'] = moves
                                if name == 'workspace_edit_file' and edit_target is not None:
                                    from core.agent_runs import _redact_text
                                    preview['target'] = edit_target(request['arguments'])
                                    if (sanitize(preview['target']) != preview['target']
                                            or any(_redact_text(value) != value for value in preview.values())
                                            or any(preview[key] != request['arguments'][key]
                                                   for key in ('before', 'after', 'name'))):
                                        return False
                                details = {'name': display, 'tool': tool_key, 'risk': risk,
                                           'arguments': preview,
                                           'run_id': request.get('run_id', ''), 'step_id': request.get('step_id', ''),
                                           'operation_id': request.get('operation_id', ''),
                                           'arguments_hash': request.get('arguments_hash', '')}
                                if suspend_for_approval:
                                    deferred = (details, fingerprint)
                                    return False
                                if approve is not None:
                                    approval_response = await approve(details)
                                return approval_response

                            if saved_decision and (not saved_decision['allow'] or saved_decision['fingerprint'][0] != tool_key
                                                   or saved_decision['fingerprint'][3] != risk):
                                messages.append({'role': 'tool', 'tool_call_id': call['id'],
                                                 'content': '{"error":"授权被拒绝，或工具权限已变化"}'})
                                await event({'type': 'tool', 'name': display, 'status': 'denied'})
                                continue
                            outcome = await gateway.execute(name, arguments, effective_context,
                                approve=gateway_approve, step_id=f'round-{round_index}',
                                operation_id=str(call.get('id') or ''), recorder=tool_recorder)
                            if deferred:
                                details, fingerprint = deferred
                                state = {'messages': messages, 'pending': requested[call_index:],
                                         'called': sorted(called), 'round': round_index}
                                if proposal is not None:
                                    state['proposal'] = proposal
                                if deferred_tools:
                                    state['visible_mcp'] = sorted(visible_mcp)
                                    state['advertised_mcp'] = sorted(advertised_mcp)
                                context_size = len(json.dumps(state, ensure_ascii=False).encode('utf-8'))
                                if context_size > MAX_TOOL_CONTEXT_BYTES:
                                    state['messages'], shortened = compact_tool_history(messages)
                                    state['messages'], removed_images = remove_inline_history_images(state['messages'])
                                    state_size = len(json.dumps(state, ensure_ascii=False).encode('utf-8'))
                                    if shortened or removed_images:
                                        await event({'type': 'compact', 'level': 'local',
                                                     'before_bytes': context_size, 'after_bytes': state_size,
                                                     'shortened_results': shortened, 'removed_inline_images': removed_images})
                                    if state_size > MAX_TOOL_CONTEXT_BYTES:
                                        raise MCPError('审批续跑上下文超过 512 KiB，工具未执行')
                                return {'approval_pause': {'details': details, 'fingerprint': fingerprint,
                                                           'checkpoint': state}}
                            if outcome.status.value == 'completed':
                                if name in local_tools:
                                    result = json.dumps(outcome.data, ensure_ascii=False)
                                    if outcome.data.get('error'):
                                        status, failure = 'failed', outcome.data['error']
                                    elif name in ('browser_open', 'browser_click', 'browser_type'):
                                        await event({'type': 'browser_state', 'url': outcome.data.get('url') or '',
                                                     'title': outcome.data.get('title') or '',
                                                     'needs_user': bool(outcome.data.get('needs_user')),
                                                     'hint': outcome.data.get('hint') or ''})
                                    elif name == 'browser_snapshot':
                                        text = str(outcome.data.get('text') or '')
                                        await event({'type': 'browser_snapshot',
                                                     'url': outcome.data.get('url') or '',
                                                     'text': text[:1600],
                                                     'truncated': bool(outcome.data.get('truncated')) or len(text) > 1600})
                                    elif name == 'browser_screenshot':
                                        await event({'type': 'browser_shot',
                                                     'url': outcome.data.get('link') or '',
                                                     'path': outcome.data.get('path') or '',
                                                     'page': outcome.data.get('url') or '',
                                                     'name': outcome.data.get('shot') or ''})
                                    elif name == 'desktop_screenshot':
                                        await event({'type': 'desktop_shot',
                                                     'link': outcome.data.get('link') or '',
                                                     'path': outcome.data.get('path') or '',
                                                     'name': outcome.data.get('shot') or '',
                                                     'screen': outcome.data.get('screen') or {}})
                                    elif name.startswith('desktop_'):
                                        await event({'type': 'desktop_state', 'enabled': True,
                                                     'action': name,
                                                     'detail': json.dumps(
                                                         {key: value for key, value in outcome.data.items()
                                                          if key not in ('untrusted', 'link', 'path')},
                                                         ensure_ascii=False)[:300]})
                                    elif name in ('web_fetch',) and browser_urls and 'headings' in outcome.data:
                                        text = outcome.data['text']
                                        await event({'type': 'browser_snapshot', 'url': outcome.data['url'],
                                                     'text': text[:1600],
                                                     'truncated': outcome.data['truncated'] or len(text) > 1600})
                                else:
                                    result = outcome.data['result']
                                    media_urls.extend(outcome.data.get('urls') or [])
                            else:
                                denied = outcome.status.value == 'denied'
                                status = 'denied' if denied else ('unknown' if outcome.status.value in ('timeout', 'unknown') else 'failed')
                                failure = outcome.summary
                                details = dict(outcome.data) if name in local_tools else {}
                                details.setdefault('error', outcome.summary)
                                details['denied'] = denied
                                result = json.dumps(details, ensure_ascii=False)
                            if (outcome.status.value == 'completed' and isinstance(approval_response, dict)
                                    and name not in local_tools and approval_response.get('remember')
                                    and tool_key not in preapproved):
                                preapproved.add(tool_key)
                                remembered.append(tool_key)
                                effective_context = replace(effective_context,
                                    granted_tools=effective_context.granted_tools | {name})
                        elif name in calls:
                            session, tool_name, server_id, risk = calls[name]
                            tool_key = f'{server_id}/{tool_name}'
                            needs_approval = risk not in ('readonly', 'trusted') and approve is not None
                            if needs_approval and tool_key not in preapproved:
                                decision = await approve({'name': display, 'tool': tool_key, 'risk': risk, 'arguments': arguments})
                                granted = bool(decision.get('granted')) if isinstance(decision, dict) else bool(decision)
                                remember = bool(decision.get('remember')) if isinstance(decision, dict) else False
                                if not granted:
                                    result = json.dumps({'error': '用户拒绝了该工具调用', 'denied': True}, ensure_ascii=False)
                                    status = 'denied'
                                else:
                                    if remember:
                                        preapproved.add(tool_key)
                                        remembered.append(tool_key)
                                    result, urls = await _call_tool(session, tool_name, arguments, display, event)
                                    media_urls.extend(urls)
                            else:
                                result, urls = await _call_tool(session, tool_name, arguments, display, event)
                                media_urls.extend(urls)
                        else:
                            raise MCPError('工具未启用或不存在')
                    except (MCPError, ValueError, TypeError, KeyError) as exc:
                        if isinstance(exc, json.JSONDecodeError):
                            invalid_json_counts[name] = invalid_json_counts.get(name, 0) + 1
                            exc = MCPError('工具参数不是有效的单个JSON对象；请勿拼接多个对象或附加说明。'
                                           f'解析位置：{exc.pos}；{exc.msg}')
                        result = json.dumps({'error': str(exc)[:400]}, ensure_ascii=False)
                        status = 'failed'
                        failure = str(exc)[:1200]
                    if name in _RECORDED_BUILTIN_TOOLS and builtin_value is not None and status == 'completed':
                        outcome = _builtin_tool_result(name, builtin_value)
                        if outcome.status.value != 'completed':
                            status = {'denied': 'denied', 'failed': 'failed'}.get(outcome.status.value, 'unknown')
                            failure = outcome.summary
                    record = {'name': display, 'status': status}
                    if failure:
                        record['error'] = failure
                    if status == 'completed':
                        called.add(name)
                    trace.append(record)
                    await event({'type': 'tool', **record})
                    messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': result})
                    if step_guard is not None and step_guard.observe(name, arguments, result):
                        return dict(text='这一步已交回。', proposal=proposal, trace=trace, usage=usage,
                                    remembered=remembered, handback=step_guard.packet([]))
                    if invalid_json_counts.get(name, 0) >= 3:
                        return dict(text='同一工具连续三次返回无效JSON参数，已停止重复调用。'
                                    '已完成的候选保留，请根据错误修改后继续。',
                                    proposal=proposal, trace=trace, usage=usage, remembered=remembered)
                    if name in ('canvas_propose_plugin', 'comfy_propose_node') and status == 'completed' and proposal is not None:
                        # 提交插件候选是这一创建流程的终态，由宿主收尾，不再依赖模型记住停止。
                        return dict(text='节点已通过测试并生成画布候选，请采用方案添加到画布。',
                                    proposal=proposal, trace=trace, usage=usage, remembered=remembered)
                if media_urls:
                    if include_media:
                        media = _media_message(media_urls)
                        messages.append(media)
                        media_messages.append(media)
                    media_urls = []


def _block_unfinished(state, called, text):
    from core.persona_runtime import block_claim
    if not state:
        return ''
    return block_claim(state.get('gated_skills') or [], called, text)


def _search_role_tools(arguments, state, calls):
    query = arguments.get('query', '')
    if not isinstance(query, str) or len(query) > 500:
        raise MCPError('工具查询最多 500 字')
    query = query.casefold()
    scope = set(state.get('scope') or [])
    rows = []
    for name, item in calls.items():
        if scope and item[2] not in scope:
            continue
        if query and query not in name.casefold() and query not in str(item[1]).casefold():
            continue
        rows.append({'name': name, 'server': item[2]})
        if len(rows) == 8:
            break
    return rows


async def _persona_tool_result(name, arguments, state, calls, approve=None):
    from core.persona_party import allow_reassign
    from core.persona_runtime import read_skill_file, strip_handoff
    # 会改动磁盘或全局配置的工具要用户点头；记忆写入可逆，不打断
    needs_approval = {'fs_write', 'fs_edit', 'fs_undo', 'global_rule_write', 'setting_update', 'persona_update',
                      'model_preference', 'mcp_toggle', 'shell_run',
                      'schedule_toggle', 'schedule_delete',
                      'browser_click', 'browser_type'}
    # 低风险且高频的三件事：本会话同意一次，后面不再逐步打断（通知、暂存产物、建定时任务）
    session_approval = {'notify', 'stage_file', 'schedule_create'}
    if (name in needs_approval or name in session_approval) and approve is not None:
        approved = state.setdefault('tool_approvals', set())
        if name not in approved:
            labels = {'fs_write': '写入或覆盖本机文件', 'fs_edit': '修改本机文件',
                      'fs_undo': '撤销之前的文件改动',
                      'global_rule_write': '修改全局规则（所有角色共用）',
                      'setting_update': '修改工具设置', 'persona_update': '修改角色设定',
                      'model_preference': '切换角色使用的模型渠道', 'mcp_toggle': '启停 MCP 服务',
                      'shell_run': '在本机执行命令',
                      'notify': '给你发一条站内通知',
                      'stage_file': '把文件复制到产物暂存区',
                      'schedule_create': '创建一个定时任务',
                      'schedule_toggle': '暂停或恢复定时任务',
                      'schedule_delete': '删除一个定时任务',
                      'browser_click': '在浏览器里点击页面元素',
                      'browser_type': '在浏览器里填写表单'}
            decision = await approve({'name': labels.get(name, name), 'tool': name,
                                      'risk': 'mutating', 'arguments': arguments,
                                      'persist': name in session_approval})
            if not isinstance(decision, dict) or not decision.get('granted'):
                raise MCPError('用户拒绝了这次操作，未做任何修改')
            if name in session_approval or decision.get('remember'):
                approved.add(name)
    if name == 'search_skills':
        return json.dumps(state['search_skills'](arguments.get('query') or ''), ensure_ascii=False)
    if name == 'read_skill':
        try:
            return read_skill_file(state['resolve'](arguments.get('skill') or ''), arguments.get('reference') or '')
        except (ValueError, KeyError) as exc:
            raise MCPError(str(exc)) from exc
    if name == 'search_tools':
        return json.dumps(_search_role_tools(arguments, state, calls), ensure_ascii=False)
    if name == 'recall_archive':
        return json.dumps({'untrusted': True, 'items': state['archive'](arguments.get('query') or '')}, ensure_ascii=False)
    if name == 'recall_memory':
        query = arguments.get('query')
        if not isinstance(query, str) or not query.strip() or len(query) > 500 or not state.get('memory'):
            raise MCPError('请提供 1–500 字的记忆查询')
        return json.dumps({'untrusted': True, 'text': state['memory'](query)}, ensure_ascii=False)
    if name == 'recall_incident':
        found = state['incident'](arguments.get('signature') or '')
        return json.dumps(found or {'untrusted': True, 'fix': ''}, ensure_ascii=False)
    if name == 'read_desk':
        return json.dumps(state['desk'](), ensure_ascii=False)
    if name == 'write_desk':
        try:
            saved = state['desk_write'](arguments.get('text') or '')
        except ValueError as exc:
            raise MCPError(str(exc)) from exc
        return json.dumps({'saved': saved['text'][:600], 'updated_at': saved['stamp']}, ensure_ascii=False)
    if name.startswith('schedule_'):
        from core import schedules

        if not state.get('captain'):
            raise MCPError('只有主控会话能管理定时任务；把它交给主控来建')
        try:
            if name == 'schedule_create':
                record = schedules.create(arguments['task'], arguments['cron'],
                                          persona_id=str(state.get('persona_id') or ''),
                                          enabled=arguments.get('enabled', True))
                return json.dumps({'created': True, 'id': record['id'], 'title': record['title'],
                                   'next_run': record.get('next_run')}, ensure_ascii=False)
            if name == 'schedule_list':
                items = schedules.list_items(persona_id='' if arguments.get('all') else str(state.get('persona_id') or ''))
                return json.dumps({'items': [{'id': item.get('key'), 'title': item.get('title') or item.get('task', '')[:40],
                                              'cron': item.get('cron', ''), 'enabled': item.get('enabled'),
                                              'status': item.get('status'), 'next_run': item.get('next_run'),
                                              'result': str(item.get('result') or '')[:200]} for item in items]},
                                  ensure_ascii=False)
            if name == 'schedule_toggle':
                record = schedules.toggle(arguments['id'], bool(arguments['enabled']))
                return json.dumps({'id': record.get('id'), 'enabled': record.get('enabled')}, ensure_ascii=False)
            return json.dumps(schedules.remove(arguments['id']), ensure_ascii=False)
        except (ValueError, KeyError, OSError) as exc:
            raise MCPError(str(exc) or '定时任务操作失败') from exc
    if name.startswith('fs_') or name == 'preview_page':
        from core import checkpoints, workspace_files

        owner = str(state.get('persona_id') or '')
        handlers = {
            'fs_list': lambda: workspace_files.list_dir(arguments.get('path') or '.', arguments.get('depth') or 1),
            'fs_read': lambda: workspace_files.read_file(arguments['path'], arguments.get('offset') or 0,
                                                        arguments.get('limit') or workspace_files.DEFAULT_READ_LINES),
            'fs_write': lambda: workspace_files.write_file(arguments['path'], arguments['content'], owner=owner,
                                                          tool='fs_write'),
            'fs_edit': lambda: workspace_files.edit_file(arguments['path'], arguments['old'],
                                                        arguments.get('new') or '', owner=owner, tool='fs_edit'),
            'fs_undo': lambda: checkpoints.undo(arguments.get('path') or '', owner=owner,
                                               steps=arguments.get('steps') or 1),
            'fs_glob': lambda: workspace_files.glob_files(arguments['pattern']),
            'fs_grep': lambda: workspace_files.grep_files(arguments['pattern'], arguments.get('glob') or ''),
            'preview_page': lambda: workspace_files.preview_url(arguments['path']),
        }
        try:
            value = handlers[name]()
            if name == 'fs_undo':
                if value.get('skipped') or value.get('failed') or not value.get('undone'):
                    raise MCPError(json.dumps(value, ensure_ascii=False))
                return json.dumps(value, ensure_ascii=False)
            return json.dumps(value, ensure_ascii=False)
        except (ValueError, KeyError, OSError) as exc:
            raise MCPError(str(exc) or '文件操作失败') from exc
    if name.startswith('browser_'):
        from core import browser_tools

        try:
            return json.dumps(await browser_tools.call(name, arguments), ensure_ascii=False)
        except (ValueError, KeyError) as exc:
            raise MCPError(str(exc) or '浏览器操作失败') from exc
    if name in ('notify', 'stage_file'):
        from core import notifications, staged_outputs

        try:
            if name == 'notify':
                item = notifications.push(arguments['title'], arguments.get('body') or '',
                                          owner=str(state.get('persona_id') or ''),
                                          link=arguments.get('link') or '')
                return json.dumps({'sent': True, 'id': item['id'], 'title': item['title']},
                                  ensure_ascii=False)
            return json.dumps(staged_outputs.stage(arguments['path'], arguments.get('name') or ''),
                              ensure_ascii=False)
        except (ValueError, KeyError, OSError) as exc:
            raise MCPError(str(exc) or '通知或产物暂存失败') from exc
    if name in ('shell_run', 'web_fetch'):
        from core import terminal_tools

        try:
            if name == 'shell_run':
                value = await asyncio.to_thread(
                    terminal_tools.run_shell, arguments['command'],
                    arguments.get('cwd') or '', arguments.get('timeout') or terminal_tools.DEFAULT_TIMEOUT)
            else:
                value = await asyncio.to_thread(
                    terminal_tools.fetch_url, arguments['url'], arguments.get('max_chars') or 8000)
        except (ValueError, KeyError) as exc:
            raise MCPError(str(exc)) from exc
        return json.dumps(value, ensure_ascii=False)
    if name in ('model_list', 'mcp_servers'):
        from routers import ability_packs as packs

        try:
            data = packs.provider_options() if name == 'model_list' else packs.mcp_server_options()
        except (OSError, ValueError) as exc:
            raise MCPError(str(exc)) from exc
        return json.dumps(data, ensure_ascii=False)
    if name in ('memory_write', 'memory_forget', 'global_rule_write', 'setting_update', 'persona_update',
                'model_preference', 'mcp_toggle'):
        from routers import ability_packs as packs

        persona_id = state.get('persona_id')
        try:
            if name == 'memory_write':
                if not persona_id:
                    raise MCPError('当前会话没有绑定角色，不能写角色记忆')
                value = packs.add_role_memory(
                    persona_id, arguments.get('text') or '', track=arguments.get('track') or 'profile',
                    kind=arguments.get('kind') or '', value=arguments.get('value') or '',
                    scope=arguments.get('scope') or '', pinned=bool(arguments.get('pinned')),
                    replaces=arguments.get('replaces') or '')
                return json.dumps(value, ensure_ascii=False)
            if name == 'memory_forget':
                if not persona_id:
                    raise MCPError('当前会话没有绑定角色')
                result = packs.forget_role_memory(persona_id, arguments.get('query') or '')
                if result.get('protected'):
                    result['hint'] = '带「固定」标记的记忆不能由角色停用，需要用户自己在记忆面板解除固定'
                return json.dumps(result, ensure_ascii=False)
            if name == 'global_rule_write':
                if not state.get('captain'):
                    raise MCPError('只有主控会话能改全局规则；队员只能写自己的记忆')
                return json.dumps(packs.add_global_rule(arguments.get('text') or ''), ensure_ascii=False)
            if name == 'persona_update':
                if not persona_id:
                    raise MCPError('当前会话没有绑定角色')
                fields = {key: arguments[key] for key in (
                    'name', 'description', 'prompt', 'standards', 'acceptance', 'category', 'memory_auto',
                    'tags', 'habits', 'traits', 'identity', 'public_face', 'yuan', 'avatar_style',
                    'ref_images', 'look', 'visual', 'skill_bindings',
                ) if key in arguments and arguments[key] is not None}
                saved = packs.update_persona_fields(persona_id, fields)
                return json.dumps({'updated': sorted(fields), 'persona': {
                    'id': saved.get('id'), 'name': saved.get('name')}}, ensure_ascii=False)
            if name == 'model_preference':
                if not persona_id:
                    raise MCPError('当前会话没有绑定角色')
                return json.dumps(packs.set_model_preference(
                    persona_id, arguments.get('kind') or 'chat',
                    arguments.get('provider') or '', arguments.get('model') or ''), ensure_ascii=False)
            if name == 'mcp_toggle':
                if not state.get('captain'):
                    raise MCPError('只有主控会话能启停 MCP 服务')
                return json.dumps(packs.toggle_mcp_server(
                    arguments.get('server_id') or '', bool(arguments.get('enabled'))), ensure_ascii=False)
            if not state.get('captain'):
                raise MCPError('只有主控会话能改工具设置')
            return json.dumps(packs.update_workdir(arguments.get('workdir') or ''), ensure_ascii=False)
        except ValueError as exc:
            raise MCPError(str(exc)) from exc
    if name in ('call_persona', 'command_member', 'assist_member'):
        packet = strip_handoff({key: arguments[key] for key in (
            'persona_id', 'artifact', 'acceptance', 'question', 'session_id', 'latest_session',
        ) if key in arguments})
        if name == 'command_member' and not allow_reassign(state.get('signature') or '', packet.get('persona_id'), state.get('failed') or []):
            return json.dumps({'stopped': True, 'reason': '同一报错不能派回该队员'}, ensure_ascii=False)
        delegate = state.get('delegate')
        if delegate is None:
            return json.dumps({'returned': True, 'readonly': name == 'assist_member', **packet}, ensure_ascii=False)
        return json.dumps(await delegate(packet, readonly=name == 'assist_member'), ensure_ascii=False)
    raise MCPError('工具未启用或不存在')


async def _call_tool(session, tool_name, arguments, display, event):
    async def progress(value, total, note):
        await event({'type': 'toolProgress', 'name': display, 'progress': value, 'total': total, 'message': note})
    from core.mcp_tools import call_once
    tool_result = await call_once(session, tool_name, arguments, progress)
    if getattr(tool_result, 'isError', False):
        from core.mcp_tools import tool_error
        # Blender 的 Python traceback 常超过 1200 字符，截断后模型只看到报错开头，
        # 看不到出错行和 API 名，只能瞎改；这条链路单独放宽。
        limit = 4000 if 'blender' in (str(tool_name) + str(display)).lower() else 1200
        raise MCPError(tool_error(tool_result, limit))
    return bounded_result(tool_result), media_from_result(tool_result)
