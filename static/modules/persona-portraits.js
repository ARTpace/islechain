/* Role portrait history and presentation. Generation goes through configured providers. */
window.openPersonaPortraits = async ({persona, api, icons, onSave}) => {
    const dialog = document.createElement('dialog');
    dialog.className = 'ui-modal portrait-generator';
    const paths = {
        refresh: '<path d="M20 10a8 8 0 1 0-1 7M20 4v6h-6"/>',
        expand: '<path d="M8 3H3v5m13-5h5v5M3 16v5h5m13-5v5h-5"/>',
        upload: '<path d="M12 16V3m-5 5 5-5 5 5M3 16v5h18v-5"/>',
        download: '<path d="M12 3v13m-5-5 5 5 5-5M3 16v5h18v-5"/>',
        check: '<path d="m5 12 4 4L19 6"/>',
    };
    const icon = name => paths[name]
        ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths[name] + '</svg>'
        : icons[name] || icons.sparkles;
    const button = (name, label, attributes = '') =>
        '<button type="button" title="' + label + '" aria-label="' + label + '" ' + attributes + '>' + icon(name) + '</button>';
    dialog.innerHTML = `
      <div class="ui-modal-card">
        <div class="ui-modal-head portrait-toolbar">
          <h3>角色形象</h3>
          <button type="button" data-generate>${icon('sparkles')}<span>生成角色</span></button>
          ${button('refresh', '重新生成六个形象', 'data-retry hidden')}
          <span role="status" aria-live="polite"></span>
          <label class="portrait-model" title="选择生图模型">${icon('layers')}<select data-model aria-label="生图模型"></select></label>
          ${button('x', '关闭', 'data-close')}
        </div>
        <div class="ui-modal-body portrait-history-bar">
          <label>历史 <select data-history aria-label="形象历史"></select></label>
          <label>底座 <select data-base aria-label="角色底座"><option value="none">无</option><option value="grass">草地</option><option value="stone">岩石</option></select></label>
          ${button('upload', '导入角色图片', 'data-import')}
          <input type="file" data-file accept="image/png,image/jpeg,image/webp" hidden>
        </div>
        <div class="ui-modal-body portrait-workspace">
          <div class="portrait-preview">
            <div class="portrait-stage">
              <span data-placeholder>${icon('doll')}</span>
              <img class="portrait-base" alt="" hidden>
              ${button('expand', '放大预览', 'data-zoom')}
              ${button('check', '设为角色形象和底座', 'data-apply')}
            </div>
            <strong></strong><small></small>
            <div class="portrait-exports">
              <label>导出 <select data-format aria-label="导出格式"><option value="normal">普通 PNG</option><option value="pixel">像素 PNG</option><option value="svg">像素 SVG</option></select></label>
              ${button('download', '导出形象', 'data-export')}
            </div>
          </div>
          <div class="portrait-candidates" aria-label="候选形象"></div>
        </div>
      </div>`;
    const find = selector => dialog.querySelector(selector);
    const path = '/api/packs/personas/' + encodeURIComponent(persona.id);
    const model = find('[data-model]');
    const history = find('[data-history]');
    const base = find('[data-base]');
    const status = find('[role=status]');
    const grid = find('.portrait-candidates');
    const stage = find('.portrait-stage');
    let batches = [], active = null, selected = null, busy = false;
    base.value = persona.raw?.portrait_base || 'none';
    find('strong').textContent = persona.name;
    find('small').textContent = 'Lv.' + persona.level;

    function image(source, style) {
        const img = document.createElement('img');
        img.alt = '';
        img.className = 'portrait-character';
        if (style) {
            window.PortraitAppearance.data(source, style).then(url => { img.src = url; })
                .catch(error => { status.textContent = error.message; });
            if (style === 'pixel') img.style.imageRendering = 'pixelated';
        } else window.PortraitAppearance.mount(img, source);
        return img;
    }

    function update() {
        stage.querySelector('.portrait-character')?.remove();
        const source = selected || persona.thumbnail;
        find('[data-placeholder]').hidden = Boolean(source);
        if (source) stage.prepend(image(source));
        stage.dataset.base = base.value;
        const platform = stage.querySelector('.portrait-base');
        platform.hidden = base.value === 'none';
        if (!platform.hidden) platform.src = '/static/assets/persona-bases/' + base.value + '.svg';
        find('[data-generate] span').textContent = busy ? '正在处理…' : active ? '选择形象' : '生成角色';
        find('[data-retry]').hidden = !active;
        for (const control of dialog.querySelectorAll('button, select, input')) control.disabled = busy;
        model.disabled = busy || !model.options.length;
        find('[data-generate]').disabled = busy || Boolean(active) || !model.options.length;
        find('[data-retry]').disabled = busy || !model.options.length;
        history.disabled = busy || !batches.length;
        for (const action of ['apply', 'zoom', 'export']) find('[data-' + action + ']').disabled = busy || !source;
        dialog.setAttribute('aria-busy', String(busy));
        drawCandidates();
    }

    function drawCandidates() {
        grid.replaceChildren();
        for (let slot = 0; slot < 6; slot++) {
            const source = active?.candidates[slot];
            const tile = document.createElement('div');
            tile.className = 'portrait-tile';
            const pick = document.createElement('button');
            pick.type = 'button';
            pick.className = 'portrait-pick';
            pick.disabled = busy || !source;
            pick.setAttribute('aria-label', '选择形象 ' + (slot + 1));
            pick.setAttribute('aria-pressed', String(Boolean(source) && source === selected));
            pick.onclick = () => { selected = source; update(); };
            if (source) pick.append(image(source));
            tile.append(pick);
            if (source) {
                const actions = document.createElement('div');
                actions.className = 'portrait-tile-actions';
                actions.innerHTML = button('expand', '放大形象 ' + (slot + 1), 'data-preview')
                    + button('refresh', '重新生成形象 ' + (slot + 1), 'data-single');
                actions.querySelector('[data-preview]').onclick = () => enlarge(source);
                const single = actions.querySelector('[data-single]');
                single.disabled = busy || !model.options.length;
                single.onclick = () => generate(slot);
                actions.querySelector('[data-preview]').disabled = busy;
                tile.append(actions);
            }
            grid.append(tile);
        }
    }

    function restoreHistory(id) {
        history.replaceChildren(...[...batches].reverse().map((batch, index) =>
            new Option(new Date(batch.created_at * 1000).toLocaleString() + ' · ' + batch.model, batch.id)));
        active = batches.find(batch => batch.id === id) || batches.at(-1) || null;
        if (active) history.value = active.id;
        selected = active?.candidates.includes(persona.thumbnail) ? persona.thumbnail : null;
        update();
    }

    async function operation(action) {
        if (busy) return;
        busy = true;
        status.textContent = '';
        update();
        try { await action(); }
        catch (error) { status.textContent = error.message; }
        finally { busy = false; if (dialog.isConnected) update(); }
    }

    async function generate(slot) {
        if (!model.value) return;
        const batchId = active?.id;
        await operation(async () => {
            const [provider_id, modelId] = JSON.parse(model.value);
            const suffix = slot === undefined ? '/portrait-candidates'
                : '/portrait-candidates/' + batchId + '/' + slot;
            const batch = await api(path + suffix, 'POST', {provider_id, model: modelId});
            batches.push(batch);
            restoreHistory(batch.id);
            status.textContent = slot === undefined ? '六个形象已保存' : '单张形象已更新';
        });
    }

    function enlarge(source) {
        const viewer = document.createElement('dialog');
        viewer.className = 'ui-modal portrait-lightbox';
        viewer.innerHTML = '<div class="ui-modal-card"><div class="ui-modal-head portrait-toolbar"><h3>形象预览</h3>'
            + button('x', '关闭预览') + '</div><div class="ui-modal-body portrait-comparison"></div></div>';
        const body = viewer.querySelector('.portrait-comparison');
        for (const [style, label] of [['normal', '普通'], ['pixel', '像素']]) {
            const figure = document.createElement('figure');
            const caption = document.createElement('figcaption');
            caption.textContent = label;
            figure.append(image(source, style), caption);
            body.append(figure);
        }
        viewer.querySelector('button').onclick = () => viewer.close();
        viewer.onclose = () => viewer.remove();
        document.body.append(viewer);
        viewer.showModal();
    }

    async function exportImage() {
        const source = selected || persona.thumbnail;
        const format = find('[data-format]').value;
        const url = await window.PortraitAppearance.data(source, format === 'normal' ? 'normal' : 'pixel');
        const character = new Image();
        character.src = url;
        await character.decode();
        const canvas = document.createElement('canvas');
        const withBase = base.value !== 'none';
        const size = format === 'normal' ? 512 : window.PortraitAppearance.precision();
        canvas.width = size;
        canvas.height = size;
        const context = canvas.getContext('2d');
        context.imageSmoothingEnabled = format === 'normal';
        const availableHeight = size * (withBase ? .76 : 1);
        const scale = Math.min(size / character.naturalWidth, availableHeight / character.naturalHeight);
        const width = Math.max(1, Math.round(character.naturalWidth * scale));
        const height = Math.max(1, Math.round(character.naturalHeight * scale));
        const top = Math.round(availableHeight - height);
        if (withBase) {
            const platform = new Image();
            platform.src = '/static/assets/persona-bases/' + base.value + '.svg';
            await platform.decode();
            context.drawImage(platform, 0, Math.round(size * .75), size, Math.round(size * .25));
        }
        context.drawImage(character, Math.round((size - width) / 2), top, width, height);
        let blob;
        if (format === 'svg') {
            const pixels = context.getImageData(0, 0, size, size).data;
            const colors = new Map();
            for (let y = 0; y < size; y++) {
                let x = 0;
                while (x < size) {
                    const offset = (y * size + x) * 4;
                    const color = Array.from(pixels.slice(offset, offset + 4)).join(',');
                    let end = x + 1;
                    while (end < size && Array.from(pixels.slice((y * size + end) * 4, (y * size + end) * 4 + 4)).join(',') === color) end++;
                    if (pixels[offset + 3] >= 128) {
                        const hex = '#' + Array.from(pixels.slice(offset, offset + 3)).map(value => value.toString(16).padStart(2, '0')).join('');
                        colors.set(hex, (colors.get(hex) || '') + 'M' + x + ' ' + y + 'h' + (end - x) + 'v1h-' + (end - x) + 'z');
                    }
                    x = end;
                }
            }
            const paths = [...colors].map(([color, d]) => '<path fill="' + color + '" d="' + d + '"/>').join('');
            blob = new Blob(['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ' + size + ' ' + size + '" shape-rendering="crispEdges">' + paths + '</svg>'], {type: 'image/svg+xml'});
        } else blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/png'));
        if (!blob) throw new Error('导出失败');
        const link = document.createElement('a');
        const objectUrl = URL.createObjectURL(blob);
        link.href = objectUrl;
        link.download = persona.name.replace(/[\\/:*?"<>|]/g, '_') + '-' + format + (format === 'svg' ? '.svg' : '.png');
        link.click();
        setTimeout(() => URL.revokeObjectURL(objectUrl), 30000);
        status.textContent = '已导出';
    }

    find('[data-generate]').onclick = () => generate();
    find('[data-retry]').onclick = () => generate();
    find('[data-close]').onclick = () => dialog.close();
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    dialog.onclose = () => dialog.remove();
    history.onchange = () => restoreHistory(history.value);
    base.onchange = update;
    find('[data-zoom]').onclick = () => enlarge(selected || persona.thumbnail);
    find('[data-export]').onclick = () => operation(exportImage);
    find('[data-import]').onclick = () => find('[data-file]').click();
    find('[data-file]').onchange = async event => {
        const file = event.target.files[0];
        event.target.value = '';
        if (!file) return;
        await operation(async () => {
            const form = new FormData();
            form.append('file', file);
            const response = await fetch(path + '/portrait-import', {method: 'POST', body: form});
            const batch = await response.json();
            if (!response.ok) throw new Error(typeof batch.detail === 'string' ? batch.detail : '导入失败');
            batches.push(batch);
            restoreHistory(batch.id);
            selected = batch.candidates[0];
            status.textContent = '图片已导入';
        });
    };
    find('[data-apply]').onclick = () => operation(async () => {
        const source = selected || persona.thumbnail;
        const saved = await api(path + '/portrait-choice', 'PUT', {filename: source.split('/').pop(), base: base.value});
        persona.thumbnail = saved.thumbnail;
        persona.avatarStyle = saved.avatar_style;
        persona.raw = {...persona.raw, portrait_base: saved.portrait_base};
        dialog.close();
        onSave();
    });
    document.body.append(dialog);
    update();
    dialog.showModal();
    await operation(async () => {
        const data = await api(path + '/portrait-history');
        batches = data.batches;
        restoreHistory();
    });
    try {
        const data = await api('/api/providers?view=runtime');
        if (!dialog.isConnected) return;
        const options = (data.providers || []).filter(provider => provider.enabled !== false)
            .flatMap(provider => (provider.image_models || []).map(name =>
                new Option((provider.name || provider.id) + ' · ' + name, JSON.stringify([provider.id, name]))));
        model.replaceChildren(...options);
        if (!options.length) status.textContent = '请先配置在线生图渠道';
        update();
    } catch (error) { if (dialog.isConnected) status.textContent = error.message; }
};
