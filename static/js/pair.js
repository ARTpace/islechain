/* 电脑端配对页：出码、显示局域网地址、管理已配对设备。 */
(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    let deadline = 0;
    let ticker = null;

    async function api(path, options = {}) {
        const res = await fetch(path, { credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, ...options });
        let data = null;
        try { data = await res.json(); } catch (error) { data = null; }
        if (!res.ok) throw new Error((data && data.detail) || ('请求失败（HTTP ' + res.status + '）'));
        return data;
    }

    function paintCountdown() {
        const left = Math.max(0, Math.floor(deadline - Date.now() / 1000));
        const code = $('pairCode');
        code.classList.toggle('soon', left <= 60);
        $('pairHint').textContent = left > 0
            ? '这个码 ' + Math.floor(left / 60) + ' 分 ' + String(left % 60).padStart(2, '0') + ' 秒后失效，用一次就作废'
            : '配对码已过期，点右上角「重新生成」';
        if (left <= 0 && ticker) { clearInterval(ticker); ticker = null; }
    }

    async function newCode() {
        const btn = $('pairNew');
        btn.disabled = true;
        try {
            const data = await api('/api/devices/pair-code', { method: 'POST', body: '{}' });
            $('pairCode').textContent = data.code;
            deadline = Date.now() / 1000 + (data.expires_in || 300);
            if (ticker) clearInterval(ticker);
            ticker = setInterval(paintCountdown, 1000);
            paintCountdown();
            const urls = (data.urls || []).concat([data.local_url]).filter(Boolean);
            $('pairUrls').innerHTML = urls.length
                ? urls.map(url => '<a href="' + esc(url) + '" target="_blank" rel="noreferrer">' + esc(url) + '</a>').join('')
                : '<p class="hint">没读到局域网地址；确认这台电脑连了 Wi-Fi/网线。</p>';
        } catch (error) {
            $('pairCode').textContent = '------';
            $('pairHint').textContent = error.message;
        } finally {
            btn.disabled = false;
        }
    }

    async function loadDevices() {
        try {
            const data = await api('/api/devices');
            const rows = data.devices || [];
            $('deviceList').innerHTML = rows.length ? rows.map(item => {
                return '<div class="device"><div><div class="name">' + esc(item.name || '设备') + '</div>'
                    + '<div class="meta">配对于 ' + esc(item.created_at || '') +
                    (item.last_seen ? ' · 最近 ' + esc(item.last_seen) : ' · 还没连过') + '</div></div>'
                    + '<span class="grow"></span>'
                    + '<button type="button" class="danger" data-revoke="' + esc(item.id) + '">吊销</button></div>';
            }).join('') : '<p class="empty">还没有配对过设备。</p>';
        } catch (error) {
            $('deviceList').innerHTML = '<p class="empty">' + esc(error.message) + '</p>';
        }
    }

    $('pairNew').addEventListener('click', newCode);
    $('revokeAll').addEventListener('click', async () => {
        if (!window.confirm('吊销所有已配对设备？手机需要重新配对。')) return;
        try { await api('/api/devices/revoke-all', { method: 'POST', body: '{}' }); } catch (error) { }
        loadDevices();
    });
    $('deviceList').addEventListener('click', async event => {
        const btn = event.target.closest('button[data-revoke]');
        if (!btn) return;
        if (!window.confirm('吊销这台设备？它需要重新配对。')) return;
        try { await api('/api/devices/' + encodeURIComponent(btn.dataset.revoke), { method: 'DELETE' }); } catch (error) { }
        loadDevices();
    });

    newCode();
    loadDevices();

    window.PairPage = { reload: () => { newCode(); loadDevices(); } };
})();
