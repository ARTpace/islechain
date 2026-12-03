/* 对话页结构化追问表单：接 SSE ask_form 事件，在对话里渲染多字段卡，提交打 POST /api/chat/ask/{id}。
   一个会话同一时间只留一张待填表；提交成功后就地冻结成摘要，避免重复提交。 */
(() => {
    'use strict';

    const state = { forms: new Map(), expired: false };
    let thread = null;

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    function container() {
        if (thread && document.body.contains(thread)) return thread;
        thread = document.getElementById('chatThread') || document.getElementById('chatAskHost') || null;
        return thread;
    }

    function fieldHtml(item) {
        const key = esc(item.key);
        const required = item.required !== false;
        const placeholder = item.placeholder ? ` placeholder="${esc(item.placeholder)}"` : '';
        const label = `<span class="caf-label">${esc(item.label)}${required ? '<i class="caf-req">*</i>' : ''}</span>`;
        if (item.type === 'textarea') {
            return `<label class="caf-field" data-caf-field="${key}">${label}
                <textarea rows="3" data-caf-key="${key}"${placeholder}></textarea></label>`;
        }
        if (item.type === 'select') {
            const options = ['<option value="">请选择</option>'].concat((item.options || []).map(option =>
                `<option value="${esc(option)}">${esc(option)}</option>`)).join('');
            return `<label class="caf-field" data-caf-field="${key}">${label}
                <select data-caf-key="${key}">${options}</select></label>`;
        }
        if (item.type === 'multi') {
            const options = (item.options || []).map((option, index) =>
                `<label class="caf-opt"><input type="checkbox" data-caf-key="${key}"
                    value="${esc(option)}" id="caf-${key}-${index}"><span>${esc(option)}</span></label>`).join('');
            return `<div class="caf-field" data-caf-field="${key}">${label}
                <div class="caf-options">${options}</div></div>`;
        }
        if (item.type === 'confirm') {
            return `<div class="caf-field" data-caf-field="${key}">${label}
                <div class="caf-options">
                    <label class="caf-opt"><input type="radio" name="caf-${key}" data-caf-key="${key}" value="是"><span>是</span></label>
                    <label class="caf-opt"><input type="radio" name="caf-${key}" data-caf-key="${key}" value="否"><span>否</span></label>
                </div></div>`;
        }
        return `<label class="caf-field" data-caf-field="${key}">${label}
            <input type="text" data-caf-key="${key}"${placeholder}></label>`;
    }

    function values(card, form) {
        const answers = {};
        form.fields.forEach(item => {
            const key = item.key;
            if (item.type === 'multi') {
                answers[key] = [...card.querySelectorAll(`input[data-caf-key="${key}"]:checked`)].map(node => node.value);
            } else if (item.type === 'confirm') {
                const picked = card.querySelector(`input[data-caf-key="${key}"]:checked`);
                answers[key] = picked ? picked.value : '';
            } else {
                const node = card.querySelector(`[data-caf-key="${key}"]`);
                answers[key] = node ? String(node.value || '').trim() : '';
            }
        });
        return answers;
    }

    function missing(form, answers) {
        const gaps = [];
        form.fields.forEach(item => {
            if (item.required === false) return;
            const value = answers[item.key];
            const empty = Array.isArray(value) ? !value.length : !String(value || '').trim();
            if (empty) gaps.push(item.label || item.key);
        });
        return gaps;
    }

    function freeze(card, text) {
        card.classList.add('is-done');
        const note = card.querySelector('[data-caf-status]');
        if (note) note.textContent = text;
        card.querySelectorAll('input, textarea, select, button').forEach(node => { node.disabled = true; });
    }

    function submit(card, form) {
        const answers = values(card, form);
        const gaps = missing(form, answers);
        const error = card.querySelector('[data-caf-error]');
        if (gaps.length) {
            if (error) error.textContent = '还需要填写：' + gaps.join('、');
            return;
        }
        if (error) error.textContent = '';
        const button = card.querySelector('[data-caf-submit]');
        if (button) { button.disabled = true; button.textContent = '提交中…'; }
        fetch('/api/chat/ask/' + encodeURIComponent(form.id), {
            method: 'POST', credentials: 'same-origin',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ answers: answers })
        }).then(async response => {
            if (response.ok) {
                freeze(card, '已提交，AI 会按这里的答案继续');
                state.forms.delete(form.id);
                return;
            }
            let detail = '提交失败';
            try {
                const data = await response.json();
                detail = data.detail || detail;
            } catch (err) {}
            if (error) error.textContent = detail;
            if (button) { button.disabled = false; button.textContent = '提交答案'; }
        }).catch(() => {
            if (error) error.textContent = '网络异常，请重试';
            if (button) { button.disabled = false; button.textContent = '提交答案'; }
        });
    }

    function open(form) {
        if (!form || !form.id || !Array.isArray(form.fields) || !form.fields.length) return null;
        if (state.forms.has(form.id)) return state.forms.get(form.id);
        const host = container();
        if (!host) return null;
        state.expired = false;
        const row = document.createElement('div');
        row.className = 'caf-row';
        row.dataset.cafForm = form.id;
        row.innerHTML = `<section class="caf-card" role="group" aria-label="待填写的问题">
            <div class="caf-head"><span class="caf-title">${esc(form.title || '需要你补充信息')}</span>
                <span class="caf-badge">待填写</span></div>
            ${form.note ? `<p class="caf-note">${esc(form.note)}</p>` : ''}
            <div class="caf-fields">${form.fields.map(fieldHtml).join('')}</div>
            <p class="caf-error" data-caf-error></p>
            <div class="caf-foot">
                <span class="caf-status" data-caf-status></span>
                <button type="button" class="caf-submit" data-caf-submit>提交答案</button>
            </div>
        </section>`;
        const card = row.querySelector('.caf-card');
        row.querySelector('[data-caf-submit]').addEventListener('click', () => submit(card, form));
        row.querySelectorAll('input[type="text"], textarea').forEach(node => {
            node.addEventListener('keydown', event => {
                if (event.key === 'Enter' && !event.shiftKey && node.tagName === 'INPUT') {
                    event.preventDefault();
                    submit(card, form);
                }
            });
        });
        host.appendChild(row);
        state.forms.set(form.id, { form: form, card: card, row: row });
        row.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        return state.forms.get(form.id);
    }

    /** 本轮结束：还没提交的表标成失效，别让用户白填 */
    function expire() {
        state.forms.forEach(entry => {
            if (entry.card.classList.contains('is-done')) return;
            freeze(entry.card, '本轮对话已结束，这张表单不再接收答案');
            entry.card.querySelector('.caf-badge').textContent = '已结束';
        });
        state.forms.clear();
    }

    /** 新建对话：把现有表清掉 */
    function reset() {
        state.forms.forEach(entry => entry.row.remove());
        state.forms.clear();
        state.expired = false;
    }

    window.ChatAskForm = { open, expire, reset, pending: () => [...state.forms.keys()] };
})();
