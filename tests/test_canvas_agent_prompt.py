import asyncio

from core import canvas_agent
from core.canvas_agent_prompt import canvas_system_prompt, insert_before_canvas_safety


SAFETY = '权限和确认状态以宿主实际授权为准'


def test_ordinary_canvas_prompt_contains_canvas_rules_and_final_safety():
    system = canvas_system_prompt({'prompt': '文本'}, prompt='整理这些文本')
    assert 'canvas_propose_workflow' in system
    assert '"prompt": "文本"' in system
    for domain_rule in ('comfy_read_template', 'canvas_find_python_package', 'dcc_list_jobs'):
        assert domain_rule not in system
    final = insert_before_canvas_safety(system, '仅检查')
    assert final.index('仅检查') < final.index(SAFETY)
    assert insert_before_canvas_safety('custom', '仅检查') == 'custom\n\n仅检查'


def test_canvas_domains_selected_from_task_and_environment():
    system = canvas_system_prompt({}, prompt='安装插件', snapshot={'nodes': [{'type': 'comfy'}]},
                                  server_ids=['blender'])
    assert 'comfy_read_template' in system
    assert 'canvas_find_python_package' in system
    assert 'dcc_list_jobs' in system
    assert system.index('dcc_list_jobs') < system.index(SAFETY)


def test_run_agent_assembles_trusted_rules_before_context(monkeypatch):
    captured = []

    async def fake_model(base, headers, model, messages, server_ids, **kwargs):
        captured.extend(messages)
        return {'text': 'ok'}

    monkeypatch.setattr(canvas_agent, 'run_model', fake_model)
    context = [{'role': 'user', 'content': '角色资料涉及 ComfyUI'}]
    result = asyncio.run(canvas_agent.run_agent('base', {}, 'test', '核对文本', None, [],
                                                system='你是小队成员。', context=context))
    assert result == {'text': 'ok'}
    assert captured[0]['role'] == 'system'
    assert captured[0]['content'].startswith('你是小队成员。')
    assert SAFETY in captured[0]['content']
    assert 'comfy_read_template' not in captured[0]['content']
    assert captured[1:] == [*context, {'role': 'user', 'content': '核对文本'}]
