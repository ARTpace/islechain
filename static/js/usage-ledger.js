/* 用量账本：读取 /api/agent/usage，渲染汇总卡、按天柱图、按模型与最近调用。 */
(() => {
    'use strict';
    const token = () => {
        try { return localStorage.getItem('xy_auth_token') || ''; } catch { return ''; }
    };
    let days = 14;
    let loading = false;

    const el = (tag, className, text) => {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    };

    function fmtTokens(value) {
        const number = Number(value) || 0;
        if (number >= 1e9) return (number / 1e9).toFixed(2) + 'B';
        if (number >= 1e6) return (number / 1e6).toFixed(2) + 'M';
        if (number >= 1000) return (number / 1000).toFixed(number >= 10000 ? 0 : 1) + 'k';
        return String(number);
    }

    function fmtMoney(cost, currency) {
        const number = Number(cost);
        if (!Number.isFinite(number)) return String(cost);
        const fixed = number >= 1 ? number.toFixed(2) : number.toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
        return currency ? currency + ' ' + fixed : fixed;
    }

    function moneyText(map) {
        const entries = Object.entries(map || {});
        if (!entries.length) return '—';
        return entries.map(([currency, amount]) => fmtMoney(amount, currency)).join(' / ');
    }

    function when(iso) {
        const date = new Date(iso);
        if (Number.isNaN(date.getTime())) return '—';
        const pad = value => String(value).padStart(2, '0');
        return (date.getMonth() + 1) + '-' + pad(date.getDate()) + ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes());
    }

    async function api(path) {
        const headers = { 'Content-Type': 'application/json' };
        if (token()) headers.Authorization = 'Bearer ' + token();
        const response = await fetch(path, { headers, credentials: 'same-origin' });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '读取失败');
        return data;
    }

    function card(title, value, hint) {
        const box = el('div', 'card');
        box.append(el('h3', '', title), el('strong', '', value));
        if (hint) box.append(el('small', '', hint));
        return box;
    }

    function renderCards(data) {
        const box = document.getElementById('cards');
        const totals = data.totals || {};
        box.replaceChildren();
        box.append(
            card('请求数', String(totals.requests || 0),
                (totals.requests_with_cost || 0) + ' 次带费用 · ' + (data.window_days || days) + ' 天窗口'),
            card('Token', fmtTokens(totals.total_tokens),
                '输入 ' + fmtTokens(totals.input_tokens) + ' · 输出 ' + fmtTokens(totals.output_tokens)),
            card('费用', moneyText(totals.cost_by_currency),
                totals.requests_with_cost ? '以模型返回的币种为准' : '模型未返回费用'),
            card('模型', String(data.model_count || 0),
                '账本保留最近 ' + (data.retained_records || 0) + ' 条 / 上限 ' + (data.retention_limit || 0)),
        );
    }

    function renderChart(data) {
        const wrap = document.getElementById('chartWrap');
        wrap.replaceChildren();
        const rows = data.by_day || [];
        if (!rows.length) { wrap.append(el('p', 'empty', '没有可画的日期。')); return; }
        const width = 900, height = 190, padL = 44, padR = 8, padT = 10, padB = 24;
        const max = Math.max(1, ...rows.map(row => row.total_tokens || 0));
        const plotW = width - padL - padR, plotH = height - padT - padB;
        const step = plotW / rows.length;
        const barW = Math.max(3, Math.min(26, step * 0.58));
        const NS = 'http://www.w3.org/2000/svg';
        const svg = document.createElementNS(NS, 'svg');
        svg.setAttribute('class', 'chart');
        svg.setAttribute('viewBox', '0 0 ' + width + ' ' + height);
        svg.setAttribute('role', 'img');
        svg.setAttribute('aria-label', '最近 ' + rows.length + ' 天的 token 用量');

        [0, 0.5, 1].forEach(ratio => {
            const y = padT + plotH * (1 - ratio);
            const line = document.createElementNS(NS, 'line');
            line.setAttribute('class', 'axis');
            line.setAttribute('x1', padL);
            line.setAttribute('x2', width - padR);
            line.setAttribute('y1', y);
            line.setAttribute('y2', y);
            svg.append(line);
            const label = document.createElementNS(NS, 'text');
            label.setAttribute('x', padL - 6);
            label.setAttribute('y', y + 3);
            label.setAttribute('text-anchor', 'end');
            label.textContent = fmtTokens(Math.round(max * ratio));
            svg.append(label);
        });

        rows.forEach((row, index) => {
            const value = row.total_tokens || 0;
            const barHeight = value ? Math.max(2, plotH * value / max) : 0;
            const rect = document.createElementNS(NS, 'rect');
            rect.setAttribute('class', 'bar' + (value ? '' : ' is-empty'));
            rect.setAttribute('x', padL + step * index + (step - barW) / 2);
            rect.setAttribute('y', padT + plotH - barHeight);
            rect.setAttribute('width', barW);
            rect.setAttribute('height', Math.max(1, barHeight));
            rect.setAttribute('rx', 2);
            const title = document.createElementNS(NS, 'title');
            title.textContent = row.date + ' · ' + fmtTokens(value) + ' token · ' + row.requests + ' 次'
                + (Object.keys(row.cost_by_currency || {}).length ? ' · ' + moneyText(row.cost_by_currency) : '');
            rect.append(title);
            svg.append(rect);

            const every = Math.ceil(rows.length / 7);
            if (index % every === 0 || index === rows.length - 1) {
                const label = document.createElementNS(NS, 'text');
                label.setAttribute('x', padL + step * index + step / 2);
                label.setAttribute('y', height - 6);
                label.setAttribute('text-anchor', 'middle');
                label.textContent = row.date.slice(5);
                svg.append(label);
            }
        });
        wrap.append(svg);
    }

    function table(headers, rows, numeric) {
        const box = document.createElement('table');
        const thead = document.createElement('thead');
        const headRow = document.createElement('tr');
        headers.forEach((item, index) => {
            const th = el('th', numeric.includes(index) ? 'num' : '', item);
            headRow.append(th);
        });
        thead.append(headRow);
        const tbody = document.createElement('tbody');
        rows.forEach(cells => {
            const tr = document.createElement('tr');
            cells.forEach((cell, index) => {
                const td = el('td', numeric.includes(index) ? 'num' : '');
                if (cell instanceof Node) td.append(cell);
                else td.textContent = cell;
                tr.append(td);
            });
            tbody.append(tr);
        });
        box.append(thead, tbody);
        return box;
    }

    function renderModels(data) {
        const host = document.getElementById('models');
        host.replaceChildren();
        const rows = data.by_model || [];
        if (!rows.length) { host.append(el('p', 'empty', '还没有模型调用记录。')); return; }
        const max = Math.max(1, ...rows.map(row => row.total_tokens || 0));
        const body = rows.map(row => {
            const name = el('div');
            name.append(el('div', 'model', row.model || '未标注模型'));
            if (row.provider) name.append(el('div', 'prov', row.provider));
            const share = el('div', 'share');
            const fill = el('i');
            fill.style.width = Math.max(2, Math.round(100 * (row.total_tokens || 0) / max)) + '%';
            share.append(fill);
            return [name, share, String(row.requests), fmtTokens(row.input_tokens), fmtTokens(row.output_tokens),
                fmtTokens(row.total_tokens), moneyText(row.cost_by_currency)];
        });
        host.append(table(['模型', '占比', '请求', '输入', '输出', '合计', '费用'], body, [2, 3, 4, 5, 6]));
    }

    function renderRecords(data) {
        const host = document.getElementById('records');
        host.replaceChildren();
        const rows = data.records || [];
        if (!rows.length) { host.append(el('p', 'empty', '窗口内没有调用记录。')); return; }
        const body = rows.slice(0, 50).map(row => {
            const cost = row.cost === null || row.cost === undefined ? '—' : fmtMoney(row.cost, row.currency);
            const session = el('span', 'pill', String(row.session || row.source || '—').slice(0, 18));
            return [when(row.at), row.model || '—', session, row.tool || '—',
                fmtTokens(row.total_tokens), cost];
        });
        host.append(table(['时间', '模型', '会话', '工具', 'Token', '费用'], body, [4, 5]));
    }

    function fail(message) {
        document.getElementById('cards').replaceChildren(el('p', 'err', message));
        ['chartWrap', 'models', 'records'].forEach(id => {
            document.getElementById(id).replaceChildren(el('p', 'err', message));
        });
    }

    async function load() {
        if (loading) return;
        loading = true;
        document.querySelectorAll('.ranges button').forEach(button => {
            button.classList.toggle('is-on', Number(button.dataset.days) === days);
        });
        document.getElementById('scope').textContent = '正在读取…';
        try {
            const query = '/api/agent/runs/usage?days=' + days + '&limit=50';
            const data = await api(query);
            const totals = data.totals || {};
            document.getElementById('scope').textContent = totals.requests
                ? '最近 ' + (data.window_days || days) + ' 天 · ' + totals.requests + ' 次调用'
                : '最近 ' + (data.window_days || days) + ' 天 · 暂无调用';
            renderCards(data);
            renderChart(data);
            renderModels(data);
            renderRecords(data);
            document.getElementById('foot').textContent = '数据来自本机 Agent 用量账本（按账号隔离），只统计走 Agent 的模型调用；'
                + '费用以模型返回的 currency/cost 为准，未返回时不计入。';
        } catch (error) {
            document.getElementById('scope').textContent = '读取失败';
            fail(error.message === 'Unauthorized' || /401/.test(error.message)
                ? '没有登录态：请从画布页的 AI 面板进入，或先登录。'
                : '读取失败：' + error.message);
        } finally {
            loading = false;
        }
    }

    document.querySelectorAll('.ranges button').forEach(button => {
        button.addEventListener('click', () => {
            const next = Number(button.dataset.days);
            if (!next || next === days) return;
            days = next;
            load();
        });
    });

    load();
})();
