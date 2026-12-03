"""Assemble canvas requests and keep the original agent entry points."""

import asyncio

from core.agent_runtime import run_model
from core.canvas_agent_prompt import canvas_system_prompt
from core.canvas_proposal import EDIT_FIELDS, NODE_TYPES, PROPOSAL_SCHEMA, validate_proposal


async def run_agent(base, headers, model, prompt, snapshot, server_ids, emit=None, history=None,
                    approve=None, preapproved=None, include_media=True, context=None, comfy=None, dcc=None,
                    media=None, max_rounds=None, system=None, stream_text=None, persona_state=None,
                    step_guard=None, readonly_tools=False, policy_context=None, tool_recorder=None, usage_context=None,
                    context_window_tokens=None, enable_web=False, plugin_versions=(), file_selection=None,
                    browser_urls=()):
    system = canvas_system_prompt(NODE_TYPES, prompt=prompt, snapshot=snapshot, server_ids=server_ids,
                                  system=system)
    conversation = [{'role': 'system', 'content': system},
        *(history or []),
        *(context or []),
        {'role': 'user', 'content': prompt}]
    async with asyncio.timeout(600):
        return await run_model(base, headers, model, conversation, server_ids, snapshot=snapshot, emit=emit,
            approve=approve, preapproved=preapproved, include_media=include_media, comfy=comfy, dcc=dcc,
            stream_text=stream_text, persona_state=persona_state, step_guard=step_guard,
            readonly_tools=readonly_tools, policy_context=policy_context, tool_recorder=tool_recorder,
            seed_media=media, max_rounds=max_rounds, usage_context=usage_context,
            context_window_tokens=context_window_tokens, enable_web=enable_web, plugin_versions=plugin_versions,
            file_selection=file_selection, browser_urls=browser_urls)
