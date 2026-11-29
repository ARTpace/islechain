// 角色形象编辑器：技能库与工作台共用同一套字段与交互。
// 契约见 core/persona_visual.py —— 这里只负责把 visual 摆出来，不自己发明字段。

(function () {
  const STRENGTHS = [
    ['off', '不用', '只聊文字'],
    ['soft', '建议', '模型自己写'],
    ['strict', '严格', '强制对齐长相'],
  ];

  // 图标沿用项目 Lucide 体系，不用字符占位；模块不依赖宿主页面的 ICONS
  const SVG = {
    plus: '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
    x: '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  };

  function normalize(raw) {
    const source = raw && typeof raw === 'object' ? raw : {};
    const strength = STRENGTHS.some(([id]) => id === source.strength) ? source.strength : 'soft';
    const loras = Array.isArray(source.loras) ? source.loras
      .filter(item => item && String(item.name || '').trim())
      .slice(0, 8)
      .map(item => ({
        name: String(item.name).trim().slice(0, 120),
        strength: Number.isFinite(Number(item.strength)) ? Math.min(2, Math.max(0, Number(item.strength))) : 1,
      })) : [];
    return {
      image_prompt: String(source.image_prompt || '').slice(0, 2000),
      negative: String(source.negative || '').slice(0, 1000),
      loras,
      strength,
    };
  }

  function parseLoraLines(text) {
    return String(text || '').split(/\r?\n/).map(line => {
      const [name, weight] = line.split(':').map(part => String(part || '').trim());
      if (!name) return null;
      const value = Number(weight);
      return {name: name.slice(0, 120), strength: Number.isFinite(value) ? Math.min(2, Math.max(0, value)) : 1};
    }).filter(Boolean).slice(0, 8);
  }

  function loraLines(loras) {
    return (loras || []).map(item => item.name + ':' + item.strength).join('\n');
  }

  function field(labelText, control) {
    const wrap = document.createElement('div');
    wrap.className = 'field';
    const label = document.createElement('label');
    label.textContent = labelText;
    wrap.append(label, control);
    return wrap;
  }

  function textarea(rows, maxLength, placeholder, value) {
    const area = document.createElement('textarea');
    area.rows = rows;
    area.maxLength = maxLength;
    area.placeholder = placeholder;
    area.value = value || '';
    return area;
  }

  /**
   * 把形象编辑区挂到 container。
   * persona: {id, visual, ref_images}
   * options: {onChange, apiUpload, notify, refUrl, refsReady}
   *   onChange() 在任何字段改动后调用，由宿主决定怎么存
   *   refsReady(refs) 在参考图增删后回传新的 ref_images，宿主须同步回自己的数据里，
   *   否则下次整份保存会把手里的旧值写回去
   */
  function mount(container, persona, options = {}) {
    const visual = normalize(persona.visual);
    persona.visual = visual;
    const notify = options.notify || (() => {});
    const refs = Array.isArray(persona.ref_images) ? persona.ref_images.slice() : [];

    const body = document.createElement('div');
    body.className = 'form-grid';

    const strengthRow = document.createElement('div');
    strengthRow.className = 'yuan-row';
    strengthRow.setAttribute('role', 'group');
    strengthRow.setAttribute('aria-label', '出图注入强度');
    for (const [id, name, hint] of STRENGTHS) {
      const chip = document.createElement('button');
      chip.type = 'button';
      chip.className = 'yuan-chip';
      chip.innerHTML = '<b></b><small></small>';
      chip.querySelector('b').textContent = name;
      chip.querySelector('small').textContent = hint;
      chip.setAttribute('aria-pressed', String(visual.strength === id));
      chip.onclick = () => {
        visual.strength = id;
        strengthRow.querySelectorAll('.yuan-chip').forEach(node => node.setAttribute('aria-pressed', String(node === chip)));
        options.onChange?.();
      };
      strengthRow.append(chip);
    }

    const lookArea = textarea(3, 2000, '长相与画风锚定词：银发红瞳、黑色军装、厚涂冷色调…', visual.image_prompt);
    lookArea.setAttribute('aria-label', '形象锚定词');
    lookArea.onchange = () => { visual.image_prompt = lookArea.value.trim(); options.onChange?.(); };

    const negative = document.createElement('input');
    negative.maxLength = 1000;
    negative.placeholder = '这个角色固定不要出现的：帽子、眼镜、写实风…';
    negative.setAttribute('aria-label', '角色负面词');
    negative.value = visual.negative || '';
    negative.onchange = () => { visual.negative = negative.value.trim(); options.onChange?.(); };

    const loraArea = textarea(2, 1000, '每行一个 LoRA，写成 名称:权重，例如 chara_silver:0.8', loraLines(visual.loras));
    loraArea.setAttribute('aria-label', '角色 LoRA');
    loraArea.onchange = () => { visual.loras = parseLoraLines(loraArea.value); options.onChange?.(); };

    const refWrap = document.createElement('div');
    refWrap.className = 'field';
    const refHead = document.createElement('div');
    refHead.className = 'look-ref-head';
    const refLabel = document.createElement('span');
    refLabel.textContent = '参考图';
    const picker = document.createElement('input');
    picker.type = 'file';
    picker.accept = 'image/*';
    picker.multiple = true;
    picker.hidden = true;
    const addButton = document.createElement('button');
    addButton.type = 'button';
    addButton.className = 'btn btn-soft btn-icon btn-sm';
    addButton.innerHTML = SVG.plus;
    addButton.title = '添加参考图';
    addButton.setAttribute('aria-label', '添加参考图');
    addButton.onclick = () => picker.click();
    refHead.append(refLabel, addButton, picker);
    const slots = document.createElement('div');
    slots.className = 'look-ref-slots';
    refWrap.append(refHead, slots);

    function paintRefs() {
      if (!refs.length) {
        slots.replaceChildren(Object.assign(document.createElement('span'), {
          className: 'look-ref-empty', textContent: '没有参考图：参考图会随角色卡一起导出',
        }));
        return;
      }
      slots.replaceChildren(...refs.map((ref, index) => {
        const cell = document.createElement('span');
        cell.className = 'look-ref-cell';
        const img = document.createElement('img');
        img.alt = '参考图 ' + (index + 1);
        img.src = options.refUrl ? options.refUrl(ref) : '';
        img.onerror = () => { img.remove(); cell.prepend(Object.assign(document.createElement('b'), {textContent: String(index + 1)})); };
        const remove = document.createElement('button');
        remove.type = 'button';
        remove.className = 'look-ref-remove';
        remove.innerHTML = SVG.x;
        remove.title = '删除这张参考图';
        remove.setAttribute('aria-label', '删除参考图 ' + (index + 1));
        remove.onclick = async () => {
          remove.disabled = true;
          try {
            const result = await fetch('/api/packs/personas/' + encodeURIComponent(persona.id) + '/refs/' + index, {method: 'DELETE'})
              .then(async response => {
                const data = await response.json().catch(() => ({}));
                if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '删除失败');
                return data;
              });
            refs.splice(0, refs.length, ...(result.ref_images || []));
            options.refsReady?.(refs.slice());
            paintRefs();
          } catch (error) { notify(error.message); }
          finally { remove.disabled = false; }
        };
        cell.append(img, remove);
        return cell;
      }));
    }

    picker.onchange = async () => {
      const files = [...picker.files];
      picker.value = '';
      if (!files.length) return;
      addButton.disabled = true;
      try {
        const form = new FormData();
        files.slice(0, 3 - refs.length).forEach(file => form.append('files', file));
        const result = await options.apiUpload('/api/packs/personas/' + encodeURIComponent(persona.id) + '/refs', form);
        refs.splice(0, refs.length, ...(result.ref_images || []));
        options.refsReady?.(refs.slice());
        paintRefs();
      } catch (error) { notify(error.message); }
      finally { addButton.disabled = false; }
    };

    body.append(strengthRow, field('锚定词', lookArea), field('负面词', negative), field('LoRA', loraArea), refWrap);
    paintRefs();
    container.replaceChildren(body);
    return {visual, refs};
  }

  window.PersonaVisualEditor = {normalize, parseLoraLines, loraLines, mount};
})();
