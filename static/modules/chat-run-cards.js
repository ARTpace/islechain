/* 对话页「状态 / 活动」卡：吃 SSE 的 tool / progress 事件 + 用量账本接口，按会话落 localStorage 并渲染。
   状态卡 = 阶段 / 本轮耗时与步数 / 会话累计 token 与费用；活动卡 = 最近 8 条工具动作。 */
(() => {
    'use strict';

    const HOST_ID = 'chatRunCardsHost';
    const ACT_KEY = cid => 'xy_chat_activity:' + (cid || 'scratch');
    const RUN_KEY = cid => 'xy_chat_run:' + (cid || 'scratch');
    const MAX_ROWS = 20;
    const SHOW_ROWS = 8;
    const STATUS_TEXT = { running: '进行中', completed: '完成', failed: '失败', denied: '已拒绝' };

    const state = {
        cid: '', mounted: false, timer: null,
        phase: 'idle', startedAt: 0, elapsedMs: 0, runSteps: 0, stage: '',
        activity: [], usage: null, fetching: false,
        openStatus: false, openActivity: false
    };
    let host = null;

    const esc = value => String(value == null ? '' : value)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');

    function fmtMs(ms) {
        const value = Math.max(0, Number(ms) || 0);
        if (value < 1000) return (value / 1000).toFixed(1) + 's';
        if (value < 60000) return (value / 1000).toFixed(1) + 's';
        const total = Math.round(value / 1000);
        return Math.floor(total / 60) + 'm ' + String(total % 60).padStart(2, '0') + 's';
    }

    function fmtNum(value) {
        const number = Number(value) || 0;
        return number.toLocaleString('zh-CN');
    }

    function fmtCost(cost) {
        const entries = Object.entries(cost || {}).filter(([, amount]) => amount != null && amount !== '');
        if (!entries.length) return '';
        return entries.map(([currency, amount]) => {
            const symbol = currency === 'CNY' ? '¥' : (currency === 'USD' ? '$' : currency + ' ');
            const number = Number(amount) || 0;
            return symbol + (number >= 0.01 ? number.toFixed(3) : number.toFixed(4));
        }).join(' + ');
    }

    function readActivity(cid) {
        try {
            const rows = JSON.parse(localStorage.getItem(ACT_KEY(cid)) || '[]');
            if (!Array.isArray(rows)) return [];
            return rows.filter(row => row && row.name).slice(-MAX_ROWS).map(row => ({
                name: String(row.name).slice(0, 60),
                status: STATUS_TEXT[row.status] ? row.status : 'completed',
                seconds: Number(row.seconds) || 0,
                at: Number(row.at) || 0
            }));
        } catch (error) {
            return [];
        }
    }

    function readRun(cid) {
        try {
            const row = JSON.parse(localStorage.getItem(RUN_KEY(cid)) || 'null');
            return row && typeof row === 'object' ? row : null;
        } catch (error) {
            return null;
        }
    }

    function writeActivity(cid, rows) {
        try {
            if (rows.length) localStorage.setItem(ACT_KEY(cid), JSON.stringify(rows.slice(-MAX_ROWS)));
            else localStorage.removeItem(ACT_KEY(cid));
        } catch (error) {}
    }

    function writeRun(cid, run) {
        try {
            if (run) localStorage.setItem(RUN_KEY(cid), JSON.stringify(run));
            else localStorage.removeItem(RUN_KEY(cid));
        } catch (error) {}
    }

    function shell() {
        if (!host) host = document.getElementById(HOST_ID);
        return host;
    }

    function mount() {
        const node = shell();
        if (!node) return false;
        if (state.mounted && node.firstElementChild) return true;
        node.innerHTML = `
            <section class="crc-card" data-crc-status aria-label="本轮状态">
                <button type="button" class="crc-head" data-crc-status-toggle aria-expanded="false">
                    <span class="crc-title">状态</span>
                    <span class="crc-badge" data-crc-phase>就绪</span>
                    <span class="crc-summary" data-crc-summary></span>
                    <svg class="crc-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none"
                         stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
                </button>
                <div class="crc-body" data-crc-status-body>
                    <div class="crc-row"><span class="crc-k">阶段</span><span class="crc-v" data-crc-stage>—</span></div>
                    <div class="crc-row"><span class="crc-k">本轮</span><span class="crc-v" data-crc-run>—</span></div>
                    <div class="crc-row"><span class="crc-k">会话</span><span class="crc-v" data-crc-session>—</span></div>
                </div>
            </section>
            <section class="crc-card" data-crc-activity aria-label="本轮活动">
                <button type="button" class="crc-head" data-crc-act-toggle aria-expanded="false">
                    <span class="crc-title">活动</span>
                    <span class="crc-badge" data-crc-act-count></span>
                    <svg class="crc-chevron" width="14" height="14" viewBox="0 0 24 24" fill="none"
                         stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
                </button>
                <ol class="crc-list" data-crc-act-list></ol>
            </section>`;
        node.querySelector('[data-crc-status-toggle]').addEventListener('click', () => {
            state.openStatus = !state.openStatus;
            node.querySelector('[data-crc-status-toggle]').setAttribute('aria-expanded', String(state.openStatus));
            node.querySelector('[data-crc-status]').classList.toggle('is-collapsed', !state.openStatus);
        });
        node.querySelector('[data-crc-act-toggle]').addEventListener('click', () => {
            state.openActivity = !state.openActivity;
            node.querySelector('[data-crc-act-toggle]').setAttribute('aria-expanded', String(state.openActivity));
            node.querySelector('[data-crc-activity]').classList.toggle('is-collapsed', !state.openActivity);
        });
        state.mounted = true;
        return true;
    }

    function render() {
        const node = shell();
        if (!node) return;
        const hasActivity = state.activity.length > 0;
        const visible = state.phase !== 'idle' || hasActivity;
        node.hidden = !visible;
        if (!visible) return;
        if (!mount()) return;

        const phase = state.phase === 'run' ? '进行中' : (state.phase === 'done' ? '已完成' : '就绪');
        node.querySelector('[data-crc-phase]').textContent = phase;
        node.querySelector('[data-crc-phase]').classList.toggle('is-run', state.phase === 'run');
        node.querySelector('[data-crc-summary]').textContent = state.elapsedMs ? fmtMs(state.elapsedMs) : '';
        node.querySelector('[data-crc-stage]').textContent = state.stage || (state.phase === 'run' ? '思考中' : '—');

        const steps = state.runSteps ? (state.runSteps + ' 次工具') : '无工具调用';
        node.querySelector('[data-crc-run]').textContent = state.phase === 'run'
            ? (steps + ' · 计时中') : (steps + (state.elapsedMs ? ' · ' + fmtMs(state.elapsedMs) : ''));

        const usage = state.usage;
        if (usage) {
            const parts = [usage.requests + ' 次请求', fmtNum(usage.tokens) + ' tok'];
            const cost = fmtCost(usage.cost);
            if (cost) parts.push(cost);
            node.querySelector('[data-crc-session]').textContent = parts.join(' · ');
        } else {
            node.querySelector('[data-crc-session]').textContent = state.cid ? '读取中…' : '新对话';
        }

        const activityCard = node.querySelector('[data-crc-activity]');
        activityCard.hidden = !hasActivity;
        node.querySelector('[data-crc-act-count]').textContent = hasActivity ? String(state.activity.length) : '';
        const rows = state.activity.slice(-SHOW_ROWS);
        node.querySelector('[data-crc-act-list]').innerHTML = rows.map(item => {
            const meta = item.status === 'running'
                ? '进行中'
                : (STATUS_TEXT[item.status] || '完成') + (item.seconds >= 0.1 ? ' · ' + fmtMs(item.seconds * 1000) : '');
            return `<li class="crc-item is-${esc(item.status)}" title="${esc(STATUS_TEXT[item.status] || '')}">
                <span class="crc-dot" aria-hidden="true"></span>
                <span class="crc-name">${esc(item.name)}</span>
                <span class="crc-meta">${esc(meta)}</span>
            </li>`;
        }).join('');
        node.querySelector('[data-crc-status]').classList.toggle('is-collapsed', !state.openStatus);
        activityCard.classList.toggle('is-collapsed', !state.openActivity);
    }

    function tick() {
        state.elapsedMs = Date.now() - state.startedAt;
        render();
    }

    function stopTimer() {
        if (state.timer) {
            clearInterval(state.timer);
            state.timer = null;
        }
    }

    function saveRun() {
        if (!state.cid) return;
        writeRun(state.cid, state.elapsedMs ? { elapsedMs: state.elapsedMs, steps: state.runSteps, at: Date.now() } : null);
    }

    /** 一次请求开始 */
    function begin() {
        stopTimer();
        state.cid = state.cid || currentCid();
        state.phase = 'run';
        state.startedAt = Date.now();
        state.elapsedMs = 0;
        state.runSteps = 0;
        state.stage = '';
        state.activity = [];
        writeActivity(state.cid, state.activity);
        render();
        state.timer = setInterval(tick, 500);
    }

    /** SSE tool 事件：running 起一条，completed / failed / denied 收掉同名最后一条 */
    function tool(event) {
        const name = String((event && event.name) || '').trim();
        if (!name) return;
        const status = STATUS_TEXT[event.status] ? event.status : 'completed';
        const now = Date.now();
        if (status === 'running') {
            state.runSteps += 1;
            state.activity.push({ name: name.slice(0, 60), status: 'running', at: now, t0: now, seconds: 0 });
        } else {
            let matched = false;
            for (let index = state.activity.length - 1; index >= 0; index -= 1) {
                const item = state.activity[index];
                if (item.status === 'running' && item.name === name.slice(0, 60)) {
                    item.status = status;
                    item.seconds = Math.max(0, (now - (item.t0 || now)) / 1000);
                    item.t0 = 0;
                    matched = true;
                    break;
                }
            }
            if (!matched) state.activity.push({ name: name.slice(0, 60), status: status, at: now, seconds: 0 });
        }
        if (state.activity.length > MAX_ROWS) state.activity = state.activity.slice(-MAX_ROWS);
        if (state.phase === 'idle') state.phase = 'run';
        writeActivity(state.cid || currentCid(), state.activity);
        render();
    }

    /** SSE progress 事件：只更新阶段文案 */
    function progress(message) {
        const text = String(message || '').trim();
        if (!text) return;
        state.stage = text.slice(0, 80);
        render();
    }

    /** SSE 结束（含报错 / 取消）：停表、落盘、拉一次用量 */
    function settle() {
        if (state.phase !== 'run') return;
        stopTimer();
        state.elapsedMs = Date.now() - state.startedAt;
        state.phase = 'done';
        state.stage = '';
        saveRun();
        render();
        refresh();
    }

    async function refresh() {
        const cid = state.cid;
        if (!cid || state.fetching) return;
        state.fetching = true;
        try {
            const response = await fetch('/api/agent/runs/usage?session=' + encodeURIComponent(cid) + '&limit=1',
                { credentials: 'same-origin' });
            if (!response.ok) return;
            const data = await response.json();
            const totals = data && data.totals;
            if (!totals || state.cid !== cid) return;
            state.usage = {
                requests: Number(totals.requests) || 0,
                tokens: Number(totals.total_tokens) || 0,
                output: Number(totals.output_tokens) || 0,
                cost: totals.cost_by_currency || {}
            };
            render();
        } catch (error) {
        } finally {
            state.fetching = false;
        }
    }

    function currentCid() {
        return window.chatCurrentConversationId || state.cid || '';
    }

    /** 切换 / 新建会话：读回该会话的活动与上一轮耗时 */
    function switchTo(cid) {
        const next = cid || '';
        if (state.phase === 'run' && next !== state.cid) {
            // 会话 id 是流里 meta 才回填的：把正在跑的本轮状态迁到新 id，别清掉计时与活动
            state.cid = next;
            writeActivity(next, state.activity);
            render();
            return;
        }
        stopTimer();
        state.cid = cid || '';
        state.activity = readActivity(state.cid);
        const run = readRun(state.cid);
        state.phase = run && run.elapsedMs ? 'done' : 'idle';
        state.elapsedMs = run && run.elapsedMs ? Number(run.elapsedMs) || 0 : 0;
        state.runSteps = run && run.steps ? Number(run.steps) || 0 : 0;
        state.stage = '';
        state.usage = null;
        render();
        if (state.cid) refresh();
    }

    function start() {
        if (mount()) {
            switchTo(currentCid());
            return;
        }
        if (state.timer) return;
        let left = 40;
        const timer = setInterval(() => {
            if (mount()) {
                clearInterval(timer);
                if (state.timer === timer) state.timer = null;
                switchTo(currentCid());
            } else if (--left <= 0) {
                clearInterval(timer);
                if (state.timer === timer) state.timer = null;
            }
        }, 500);
        state.timer = timer;
    }

    window.ChatRunCards = {
        begin, tool, progress, settle, refresh, switchTo,
        clear: () => { stopTimer(); state.phase = 'idle'; state.elapsedMs = 0; state.runSteps = 0; state.stage = ''; state.activity = []; state.usage = null; writeActivity(state.cid, []); writeRun(state.cid, null); render(); },
        state: () => ({ phase: state.phase, elapsedMs: state.elapsedMs, steps: state.runSteps, activity: state.activity.slice() })
    };

    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
})();
