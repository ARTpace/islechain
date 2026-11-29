// 角色视觉注入的纯逻辑：输入提示词与 /visual 编译结果，输出这一次生成该用的参数。
// 不含 DOM、不发请求，对话生图与画布共用同一套规则。

(function () {
  function tags(text) {
    const seen = new Set(), out = [];
    for (const part of String(text || '').replace(/，/g, ',').split(',')) {
      const value = part.trim();
      const key = value.toLowerCase();
      if (value && !seen.has(key)) { seen.add(key); out.push(value); }
    }
    return out;
  }

  function mergeNegative(userText, extra) {
    const own = tags(userText);
    const seen = new Set(own.map(function (tag) { return tag.toLowerCase(); }));
    const out = own.slice();
    for (const tag of tags(extra)) {
      const key = tag.toLowerCase();
      if (!seen.has(key)) { seen.add(key); out.push(tag); }
    }
    return out.join(', ');
  }

  function mergeLoras(active, extra) {
    const by = new Map((active || []).filter(function (item) { return item && item.name; })
      .map(function (item) { return [String(item.name).toLowerCase(), {name: item.name, strength: item.strength}]; }));
    for (const item of extra || []) {
      if (!item || !item.name) continue;
      by.set(String(item.name).toLowerCase(), {name: item.name, strength: item.strength});
    }
    return [...by.values()];
  }

  // 点名信号：出现角色名，或明确在要「这个角色本身」。
  // 与 core/persona_visual.py 的 CHARACTER_CUES 保持同一份口径。
  const CHARACTER_CUES = ['画我', '画她', '画他', '画一下她', '画一下他', '这个角色', '角色本人',
    '立绘', '人设图', '三视图', '表情包', '她的样子', '我的样子', '角色形象',
    '换成她', '换成他', '让她', '让他'];

  function wantsCharacter(text, name) {
    const body = String(text || '');
    if (!body.trim()) return false;
    const who = String(name || '').trim();
    if (who && body.indexOf(who) >= 0) return true;
    const lowered = body.toLowerCase();
    return CHARACTER_CUES.some(function (cue) { return lowered.indexOf(cue.toLowerCase()) >= 0; });
  }

  /**
   * @param prompt   模型或用户给出的画面描述
   * @param refs     本轮已选的参考图 [{url,name}]
   * @param visual   /api/packs/personas/{id}/visual 的返回，可为 null
   * @param options  {off:boolean, character:string, userText:string}
   *                 off 用户临时关闭；character 角色名；userText 用户本轮原话
   *
   * 角色形象只在「这一轮点名要这个角色」时才并入生成参数。
   * 配了形象不等于每张图都要出现这个人——画风景就该是风景。
   */
  function plan(prompt, refs, visual, options) {
    const result = {prompt: String(prompt || ''), refs: (refs || []).slice(), negative: '', loras: [], applied: []};
    const opts = options || {};
    if (opts.off || !visual || !visual.active || !visual.visual || visual.visual.strength !== 'strict') return result;
    if (!wantsCharacter([result.prompt, opts.userText].join('\n'), opts.character)) return result;
    const config = visual.visual;

    const prefix = String(config.image_prompt || '').trim();
    if (prefix && result.prompt.toLowerCase().indexOf(prefix.toLowerCase()) < 0) {
      result.prompt = result.prompt.trim() ? prefix + ', ' + result.prompt : prefix;
      result.applied.push('形象锚定');
    }

    result.negative = String(config.negative || '').trim();
    if (result.negative) result.applied.push('负面词');

    const loras = Array.isArray(config.loras) ? config.loras.filter(function (item) { return item && item.name; }) : [];
    if (loras.length) { result.loras = loras; result.applied.push('LoRA ×' + loras.length); }

    const seen = new Set(result.refs.map(function (ref) { return ref && ref.url; }).filter(Boolean));
    const extras = (visual.refs || []).filter(function (ref) { return ref && ref.url && !seen.has(ref.url); });
    if (extras.length) {
      // 用户自己的参考图排前面：用户给的画面信息比通用角色图更具体
      result.refs = result.refs.concat(extras).slice(0, 3);
      result.applied.push('参考图 ×' + Math.min(extras.length, 3));
    }
    return result;
  }

  window.PersonaVisualPlan = {plan: plan, mergeNegative: mergeNegative, mergeLoras: mergeLoras, tags: tags, wantsCharacter: wantsCharacter};
})();
