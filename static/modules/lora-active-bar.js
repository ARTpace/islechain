/* Shared LoRA card view. Data and persistence stay with the owning page. */
(function () {
    'use strict';
    const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
    const icon = paths => '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + paths + '</svg>';
    const icons = {
        remove: icon('<path d="m18 6-12 12M6 6l12 12"/>'),
        on: icon('<path d="m20 6-11 11-5-5"/>'),
        off: icon('<circle cx="12" cy="12" r="9"/>'),
        add: icon('<path d="M12 5v14M5 12h14"/>')
    };
    const instances = new WeakMap();
    function create(root, options) {
        if (instances.has(root)) instances.get(root).destroy();
        let items = [], timers = new Map(), destroyed = false;
        const cardAt = index => root.querySelector('[data-lora-index="' + index + '"]');
        function clearTimers() { timers.forEach(clearTimeout); timers.clear(); }
        function hideStrength(index) {
            clearTimeout(timers.get(index));
            const card = cardAt(index);
            if (!card) return;
            timers.set(index, setTimeout(() => {
                timers.delete(index);
                card.classList.remove('lac-dragging');
                card.querySelector('.lac-strength-badge').classList.remove('show');
            }, 700));
        }
        function onInput(event) {
            if (!event.target.matches('.lac-slider')) return;
            const card = event.target.closest('[data-lora-index]'), index = Number(card.dataset.loraIndex);
            const value = Number(event.target.value);
            if (!Number.isFinite(value) || !items[index]) return;
            clearTimeout(timers.get(index));
            const badge = card.querySelector('.lac-strength-badge');
            badge.textContent = String(Number(value.toFixed(2)));
            badge.classList.add('show');
            card.classList.add('lac-dragging');
            options.onStrength(index, value);
        }
        function onEnd(event) {
            if (event.target.matches('.lac-slider')) hideStrength(Number(event.target.closest('[data-lora-index]').dataset.loraIndex));
        }
        function onClick(event) {
            const button = event.target.closest('[data-lora-action]');
            if (!button || !root.contains(button)) return;
            const action = button.dataset.loraAction;
            if (action === 'add') { options.onAdd?.(); return; }
            const index = Number(button.closest('[data-lora-index]').dataset.loraIndex);
            if (!items[index]) return;
            if (action === 'remove') options.onRemove(index);
            else if (action === 'toggle') options.onToggle?.(index);
        }
        function onError(event) {
            if (event.target.tagName !== 'IMG') return;
            event.target.style.display = 'none';
            event.target.parentNode.classList.add('lac-cover-empty');
        }
        const listeners = {input:onInput, change:onEnd, pointerup:onEnd, pointercancel:onEnd, focusout:onEnd, click:onClick, error:onError};
        Object.entries(listeners).forEach(([type, fn]) => root.addEventListener(type, fn, type === 'error'));
        function render(nextItems) {
            if (destroyed) return;
            const focused = root.ownerDocument?.activeElement;
            const ownedFocus = focused && root.contains(focused);
            const focusedCard = ownedFocus && focused.closest('[data-lora-index]');
            const oldIndex = focusedCard ? Number(focusedCard.dataset.loraIndex) : -1;
            const oldItem = items[oldIndex];
            const action = ownedFocus && focused.dataset.loraAction;
            clearTimers();
            items = nextItems || [];
            root.innerHTML = items.map((item, index) => {
                const name = String(item.name || '').split(/[/\\]/).pop(), enabled = item.disabled !== true;
                const preview = options.preview(item) || '';
                const value = item.strength == null ? 0.8 : Number(item.strength);
                const strength = Number.isFinite(value) ? value : 0.8;
                const action = (kind, title, content, extra='') => '<button type="button" class="lac-action-btn lac-action-' + kind + extra + '" data-lora-action="' + kind + '" title="' + title + '" aria-label="' + escape(title + ' ' + name) + '"' + (kind === 'toggle' ? ' aria-pressed="' + enabled + '"' : '') + '>' + content + '</button>';
                return '<span class="lac-card' + (options.onToggle && !enabled ? ' lac-disabled' : '') + '" data-lora-index="' + index + '" data-name="' + escape(name) + '">'
                    + '<span class="lac-cover' + (preview ? '' : ' lac-cover-empty') + '">'
                    + (preview ? '<img src="' + escape(preview) + '" alt="" loading="lazy">' : '<span class="lac-cover-ph">' + escape((name[0] || 'L').toUpperCase()) + '</span>')
                    + '<span class="lac-strength-badge"></span><span class="lac-actions-top">'
                    + (options.onToggle ? action('toggle', enabled ? '已启用，点击禁用' : '已禁用，点击启用', enabled ? icons.on : icons.off, enabled ? ' lac-toggle-on' : '') : '')
                    + action('remove', '移除', icons.remove) + '</span><span class="lac-slider-inner">'
                    + '<input type="range" min="0" max="2" step="0.05" value="' + strength.toFixed(2) + '" class="lac-slider" aria-label="' + escape(name + ' 强度') + '"></span></span>'
                    + '<span class="lac-hover-name">' + escape(name) + '</span></span>';
            }).join('') + (items.length && options.onAdd ? '<button type="button" class="lv-ref-add-tile" data-lora-action="add" title="添加 LoRA">' + icons.add + '<span>添加</span></button>' : '');
            if (ownedFocus) {
                const retained = items.indexOf(oldItem);
                const index = retained >= 0 ? retained : Math.min(oldIndex, items.length - 1);
                const card = index >= 0 ? cardAt(index) : null;
                const selector = action === 'toggle' ? '[data-lora-action="toggle"]' : action === 'remove' ? '[data-lora-action="remove"]' : '.lac-slider';
                const target = action === 'add' ? root.querySelector('[data-lora-action="add"]') : card?.querySelector(selector);
                if (!target && !root.hasAttribute('tabindex')) root.setAttribute('tabindex', '-1');
                (target || root).focus({preventScroll:true});
            }
        }
        function destroy() {
            if (destroyed) return;
            clearTimers(); destroyed = true; items = [];
            Object.entries(listeners).forEach(([type, fn]) => root.removeEventListener(type, fn, type === 'error'));
            root.innerHTML = '';
            instances.delete(root);
        }
        const api = {render, destroy};
        instances.set(root, api);
        return api;
    }
    window.LoraActiveBar = {create};
})();
