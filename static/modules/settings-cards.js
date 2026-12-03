/* Settings card composition only; permissions, API calls and persistence stay page-owned. */
(function () {
    'use strict';
    const esc = value => String(value ?? '').replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[ch]));
    function tile(o) {
        const prefix=o.prefix, on=o.enabled, label=o.statusLabel || (on?'已启用':'已停用');
        return '<div class="'+prefix+'-tile'+(on?'':' is-off')+'" data-open="'+esc(o.id)+'" role="button" tabindex="0" title="点击查看详情">'
            + '<div class="'+prefix+'-tile-top"><span class="'+prefix+'-tile-mark">'+esc(o.mark)+'</span><span class="'+prefix+'-tile-name">'+esc(o.name)+'</span>'
            + '<span class="sk-state" data-state="'+esc(o.status)+'" title="'+esc(label)+'" aria-label="'+esc(label)+'"><i></i></span></div>'
            + '<div class="'+prefix+'-tile-meta">'+o.meta+'</div>'
            + (o.endpoint != null ? '<div class="'+prefix+'-tile-endpoint" title="'+esc(o.endpoint)+'">'+esc(o.endpoint)+'</div>':'')
            + '<div class="'+prefix+'-tile-foot"><span class="'+prefix+'-tile-hint">'+esc(o.hint)+'</span>'
            + '<button type="button" class="sk-switch'+(on?' is-on':'')+'" data-toggle="'+esc(o.id)+'" data-enabled="'+on+'" role="switch" aria-checked="'+on+'" aria-label="'+esc((on?'停用 ':'启用 ')+o.name)+'" title="'+(on?'停用':'启用')+'"></button></div></div>';
    }
    function bindNavigation(root, open) {
        function keydown(event) {
            if (event.key!=='Enter' && event.key!==' ') return;
            if (event.target.closest('button,input,select,textarea,a,[role="switch"]')) return;
            const card=event.target.closest('[data-open]');
            if (card) {event.preventDefault();open(card.dataset.open);}
        }
        root.addEventListener('keydown',keydown);
        return ()=>root.removeEventListener('keydown',keydown);
    }
    function gate() {
        return window.RequestControl.gate();
    }
    function focusCard(root,id) {
        const card=Array.from(root.querySelectorAll('[data-open]')).find(el=>el.dataset.open===id);
        card?.focus({preventScroll:true});
    }
    window.SettingsCards={tile,bindNavigation,gate,focusCard};
})();
