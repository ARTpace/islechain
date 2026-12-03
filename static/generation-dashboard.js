(() => {
    'use strict';
    const $ = id => document.getElementById(id);
    const labels = {image:'在线生图',comfy:'ComfyUI',video:'视频',audio:'语音',succeeded:'成功',failed:'失败',running:'进行中',interrupted:'结果未知'};
    const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    let page = 1, current = null, controller = null;
    const runExport = RequestControl.gate();
    const runUsage = RequestControl.gate();
    const fields = ['start','end','user','kind','provider','model','status'];
    function params() { const q = new URLSearchParams(); fields.forEach(k => { if ($(k).value) q.set(k,$(k).value); }); q.set('page',page); return q; }
    function localDate(date) { return new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(date); }
    function range(days) {
        const now = new Date(); $('end').value = days ? localDate(now) : '';
        $('start').value = days ? localDate(new Date(now.getTime()-(days-1)*86400000)) : '';
        document.querySelectorAll('[data-days]').forEach(b => b.classList.toggle('selected',Number(b.dataset.days)===days));
    }
    const duration = ms => ms == null ? '—' : ms < 60000 ? `${(ms/1000).toFixed(1)} 秒` : `${(ms/60000).toFixed(1)} 分钟`;
    function options(data) {
        ['user','kind','provider','model'].forEach(k => {
            const value = $(k).value, first = $(k).options[0].text;
            $(k).innerHTML = `<option value="">${esc(first)}</option>` + data.options[k].map(v => `<option value="${esc(v)}">${esc(labels[v] || v)}</option>`).join('');
            $(k).value = value;
        });
        $('user-field').hidden = data.scope !== 'all';
        $('scope').textContent = data.scope === 'all' ? '全部用户 · 汇总访问本服务的局域网生成记录' : '我的生成 · 仅显示当前登录账号的记录';
    }
    function render(data) {
        current = data; const s = data.summary;
        const cards = [['生成任务',s.total,'当前筛选范围'],['成功率',s.success_rate == null ? '—' : `${s.success_rate}%`,`${s.succeeded} 成功 / ${s.failed} 失败`],['生成产物',s.outputs,'按实际返回媒体数量统计'],['平均耗时',duration(s.avg_ms),'仅统计成功任务'],['参与用户',s.users,'当前范围内活跃用户'],['未完成',s.running+s.interrupted,`${s.running} 进行中 / ${s.interrupted} 未知`]];
        $('metrics').innerHTML = cards.map(([label,value,note]) => `<article class="metric"><label>${label}</label><strong>${esc(value)}</strong><small>${esc(note)}</small></article>`).join('');
        options(data);
        const max = Math.max(1,...data.trend.map(d=>d.total));
        $('trend').innerHTML = data.trend.length ? data.trend.map(d => `<div class="day" title="${esc(d.day)}：${d.total} 次，成功 ${d.succeeded}，失败 ${d.failed}"><div class="bars"><div class="bar pending" style="height:${(d.total-d.succeeded-d.failed)/max*145}px"></div><div class="bar failure" style="height:${d.failed/max*145}px"></div><div class="bar" style="height:${d.succeeded/max*145}px"></div></div><small>${esc(d.day.slice(5))}</small></div>`).join('') : '<p class="empty">暂无生成记录</p>';
        const peak = Math.max(1,...data.groups.model.map(x=>x.total));
        $('models').innerHTML = data.groups.model.map(x=>`<div class="rank-row"><div class="rank-label"><span title="${esc(x.name)}">${esc(x.name || '未指定模型')}</span><b>${x.total}</b></div><div class="track"><div style="width:${x.total/peak*100}%"></div></div></div>`).join('') || '<p class="empty">暂无模型用量</p>';
        $('users').innerHTML = data.groups.user.map(x=>`<div class="user-card"><strong>${esc(x.name)}</strong><span>${x.total} 次 · ${x.succeeded} 成功 · ${x.failed} 失败 · ${x.outputs} 个产物</span></div>`).join('') || '<p class="empty">暂无用户用量</p>';
        $('records').innerHTML = data.records.map((r,i)=>`<tr><td>${esc(new Date(r.started*1000).toLocaleString('zh-CN',{timeZone:'Asia/Shanghai',hour12:false}))}</td><td>${esc(r.user)}</td><td>${esc(labels[r.kind] || r.kind)}<small>${esc(r.provider || '—')}</small></td><td title="${esc(r.model)}">${esc(r.model || '未指定')}</td><td><span class="badge ${esc(r.status)}">${esc(labels[r.status] || r.status)}</span></td><td>${duration(r.elapsed_ms)}</td><td>${r.output_count}</td><td><button data-detail="${i}">详情</button></td></tr>`).join('') || '<tr><td colspan="8" class="empty">当前条件下没有记录</td></tr>';
        const pages = Math.max(1,Math.ceil(s.total/data.page_size));
        $('total').textContent = `共 ${s.total} 条任务`;
        $('paging').textContent = `第 ${data.page} / ${pages} 页 · 每页 ${data.page_size} 条`;
        $('prev').disabled = page <= 1; $('next').disabled = page >= pages;
        $('updated').textContent = '更新于 ' + new Date().toLocaleTimeString('zh-CN',{hour12:false});
    }
    async function load() {
        if(controller) controller.abort();
        const request = controller = new AbortController();
        $('message').textContent = '正在读取…'; UIKit.busy($('refresh'), true, '读取中…');
        $('prev').disabled = $('next').disabled = true;
        try {
            const response = await fetch('/api/generation-data?'+params(),{signal:request.signal});
            const data = await response.json();
            if(request !== controller) return;
            if(!response.ok) throw new Error(data.detail || '读取失败');
            render(data); $('message').textContent = '';
        } catch(e) {
            if(request !== controller || e.name === 'AbortError') return;
            $('message').textContent = e.message + '，可点击刷新重试。';
            ['metrics','records','trend','models','users'].forEach(id => $(id).replaceChildren());
            $('total').textContent = ''; $('paging').textContent = ''; $('updated').textContent = '';
            current = null; $('prev').disabled = $('next').disabled = true;
        } finally {
            if(request === controller) { controller = null; UIKit.busy($('refresh'), false); }
        }
    }
    async function exportCsv() {
        UIKit.busy($('export'), true, '导出中…');
        try {
            const q=params();q.set('export','true');
            const response=await fetch('/api/generation-data?'+q);
            if(!response.ok){const error=await response.json();throw new Error(error.detail || '导出失败');}
            const url=URL.createObjectURL(await response.blob());
            const a=document.createElement('a');a.href=url;a.download='生成数据.csv';a.click();
            setTimeout(()=>URL.revokeObjectURL(url),1000);
        } catch(e) { $('message').textContent=e.message; }
        finally { UIKit.busy($('export'), false); }
    }
    const usageTools = {chat_completion:'模型对话', image_generate:'图片生成', video_generate:'视频生成',
        model3d_generate:'3D 生成', party_plan:'小队派工', party_review:'小队验收'};

    async function loadUsage() {
        const summary = $('agent-usage-summary');
        const records = $('agent-usage-records');
        const table = $('agent-usage-table');
        summary.textContent = '正在读取…';
        table.hidden = true;
        records.replaceChildren();
        try {
            const response = await fetch('/api/agent/runs/usage?limit=10', {cache:'no-store'});
            if (response.status === 401) throw new Error('登录后可查看 Agent 用量');
            if (response.status === 403) throw new Error('请在本机打开生成数据查看 Agent 用量');
            if (!response.ok) throw new Error('暂时无法读取 Agent 用量');
            const {totals, records: recent} = await response.json();
            if (!totals.requests) {
                summary.textContent = '暂无 Agent 用量记录';
                return;
            }
            const costs = Object.entries(totals.cost_by_currency).map(([unit, amount]) => `${amount} ${unit}`);
            summary.textContent = [
                `${totals.requests} 次调用`,
                `${totals.total_tokens} Token（${totals.requests_with_tokens} 次有数据）`,
                Number.isInteger(totals.cached_input_tokens) ? `${totals.cached_input_tokens} 缓存命中 Token` : '',
                costs.length ? `${costs.join(' / ')}（${totals.requests_with_cost} 次有费用数据）` : '暂无费用数据',
                `显示最近 ${recent.length} 条`
            ].filter(Boolean).join(' · ');
            records.innerHTML = recent.map(record => `<tr>
                <td>${esc(new Date(record.at).toLocaleString('zh-CN', {hour12:false}))}</td>
                <td>${esc(usageTools[record.tool] || record.tool)}</td>
                <td>${esc(record.model || '—')}<small>${esc(record.provider)}</small></td>
                <td>${esc(record.total_tokens ?? '—')}</td>
                <td>${record.cost == null ? '—' : esc(`${record.cost} ${record.currency}`)}</td>
            </tr>`).join('');
            table.hidden = !recent.length;
        } catch (error) {
            summary.textContent = error.message;
        }
    }

    const runStatus = {...labels, queued:'排队中', needs_input:'等待输入', needs_approval:'等待审批',
        cancelling:'取消中', cancelled:'已取消', completed:'完成', denied:'拒绝', prepared:'已准备',
        dispatched:'已派发', confirmed:'已确认', unknown:'结果未知', done:'完成', pending:'待执行', skipped:'已跳过'};
    const runEvents = {run_started:'开始运行', run_finished:'运行完成', run_failed:'运行失败',
        run_cancelled:'运行取消', run_interrupted:'运行中断', run_resumed:'恢复运行',
        tool_call_prepared:'准备工具调用', tool_call_dispatched:'派发工具调用', tool_call_finished:'工具调用结束',
        tool:'工具状态', approval:'请求审批', todo:'更新任务步骤', progress:'进度更新', result:'返回结果',
        party_status:'小队当前状态', party_step:'小队步骤'};
    let listedRuns = [], openRun = '', timelineCursor = 0, listRequest, timelineRequest, timelineDirty = false;

    function runTime(seconds) {
        return Number.isFinite(seconds) && seconds > 0 ? new Date(seconds * 1000).toLocaleString('zh-CN', {hour12:false}) : '—';
    }

    function renderRuns() {
        const focused = document.activeElement?.dataset.agentRun;
        $('agent-runs-table').hidden = !listedRuns.length;
        $('agent-runs-records').innerHTML = listedRuns.map(item => `<tr>
            <td>${esc(runTime(item.created_at))}</td><td>${esc(item.entry === 'canvas-agent' ? '画布助手' : item.entry === 'party' ? '小队派工' : item.entry || '—')}</td>
            <td><span class="badge ${esc(item.status)}">${esc(runStatus[item.status] || item.status)}</span></td>
            <td><button type="button" data-agent-run="${esc(item.run_id)}" aria-controls="agent-run-timeline"
                aria-expanded="${item.run_id === openRun}">${item.run_id === openRun ? '收起时间线' : '查看时间线'}</button></td>
        </tr>`).join('');
        if (focused) {
            [...$('agent-runs-records').querySelectorAll('[data-agent-run]')]
                .find(button => button.dataset.agentRun === focused)?.focus({preventScroll:true});
        }
    }

    async function loadRuns() {
        listRequest?.abort();
        const request = listRequest = new AbortController();
        const status = $('agent-runs-status');
        if (!listedRuns.length) status.textContent = '正在读取…';
        try {
            const response = await fetch('/api/agent/runs?limit=10&include_party=true', {cache:'no-store', signal:request.signal});
            if (response.status === 401) throw new Error('登录后可查看 Agent 运行');
            if (response.status === 403) throw new Error('请在本机打开生成数据查看 Agent 运行');
            if (!response.ok) throw new Error('暂时无法读取 Agent 运行，请刷新重试');
            const {runs} = await response.json();
            if (request !== listRequest) return;
            listedRuns = runs;
            status.textContent = runs.length ? '' : '暂无 Agent 运行记录';
            if (openRun && !runs.some(item => item.run_id === openRun)) openTimeline('');
            else renderRuns();
        } catch (error) {
            if (request !== listRequest) return;
            listedRuns = [];
            openTimeline('');
            status.textContent = error.message;
        } finally {
            if (request === listRequest) listRequest = undefined;
        }
    }

    async function loadTimeline() {
        if (!openRun) return;
        if (timelineRequest) { timelineDirty = true; return; }
        const request = timelineRequest = new AbortController();
        const status = $('agent-run-timeline-status');
        const body = $('agent-run-timeline-records');
        const more = $('agent-run-more');
        const limit = 100;
        const isParty = listedRuns.find(record => record.run_id === openRun)?.entry === 'party';
        const after = isParty ? 0 : timelineCursor;
        if (!timelineCursor) status.textContent = '正在读取时间线…';
        more.disabled = true;
        try {
            const response = await fetch(`/api/agent/runs/${encodeURIComponent(openRun)}/events?after=${after}&limit=${limit}${isParty ? '&source=party' : ''}`,
                {cache:'no-store', signal:request.signal});
            if (!response.ok) throw new Error('暂时无法读取时间线');
            const {events} = await response.json();
            if (request !== timelineRequest) return;
            if (isParty) body.replaceChildren();
            body.insertAdjacentHTML('beforeend', events.map(event => `<tr>
                <td>${esc(runTime(event.created_at))}</td><td>${esc(runEvents[event.type] || event.type)}</td>
                <td>${esc([event.step_id, event.tool_name || event.name].filter(Boolean).join(' · ') || '—')}</td>
                <td>${esc(runStatus[event.status] || event.status || '—')}</td>
            </tr>`).join(''));
            timelineCursor = events.at(-1)?.cursor ?? timelineCursor;
            status.textContent = timelineCursor ? '' : '暂无时间线事件';
            more.textContent = '读取后续事件';
            more.hidden = isParty || events.length < limit;
        } catch (error) {
            if (request !== timelineRequest) return;
            status.textContent = error.message;
            more.textContent = '重试读取事件';
            more.hidden = false;
        } finally {
            if (request === timelineRequest) {
                timelineRequest = undefined;
                more.disabled = false;
                if (timelineDirty) {
                    timelineDirty = false;
                    loadTimeline();
                }
            }
        }
    }

    function openTimeline(run) {
        timelineRequest?.abort();
        timelineRequest = undefined;
        timelineDirty = false;
        openRun = run;
        timelineCursor = 0;
        $('agent-run-timeline').hidden = !run;
        const item = listedRuns.find(record => record.run_id === run);
        $('agent-run-timeline-title').textContent = item ? `运行时间线 · ${runTime(item.created_at)}` : '运行时间线';
        $('agent-run-timeline-records').replaceChildren();
        $('agent-run-more').hidden = true;
        renderRuns();
        if (run) loadTimeline();
    }

    $('agent-runs-records').addEventListener('click', event => {
        const button = event.target.closest('[data-agent-run]');
        const row = button && listedRuns.find(item => item.run_id === button.dataset.agentRun);
        if (row) openTimeline(row.run_id === openRun ? '' : row.run_id);
    });
    $('agent-run-more').onclick = loadTimeline;
    $('filters').addEventListener('submit',e=>{e.preventDefault(); page=1; load();});
    document.querySelectorAll('[data-days]').forEach(b=>b.addEventListener('click',()=>{range(Number(b.dataset.days));page=1;load();}));
    $('refresh').onclick = () => { load(); runUsage('ledger', loadUsage); loadRuns(); loadTimeline(); };
    $('prev').onclick = ()=>{if(page>1){page--;load();}};
    $('next').onclick = ()=>{page++;load();};
    $('records').addEventListener('click',e=>{const button=e.target.closest('[data-detail]');if(!button || !current)return; const record=current.records[Number(button.dataset.detail)]; $('detail-content').textContent=JSON.stringify(record,null,2);$('detail').showModal();});
    $('close-detail').onclick = ()=>$('detail').close();
    $('export').onclick = () => runExport('csv', exportCsv);
    range(7); load(); runUsage('ledger', loadUsage);
    let usageEvents;
    let usageRefreshTimer;
    function closeAgentEvents() {
        usageEvents?.close();
        usageEvents = undefined;
        clearTimeout(usageRefreshTimer);
        usageRefreshTimer = undefined;
        listRequest?.abort();
        timelineRequest?.abort();
        listRequest = timelineRequest = undefined;
        timelineDirty = false;
    }
    window.PageLifecycle.register({
        activate() {
            loadRuns();
            loadTimeline();
            if (!window.EventSource || usageEvents) return;
            usageEvents = new window.EventSource('/api/agent/runs/events/stream');
            usageEvents.onopen = () => {
                if (!listRequest) loadRuns();
                if (!timelineRequest) loadTimeline();
            };
            usageEvents.onmessage = event => {
                let data;
                try { data = JSON.parse(event.data); } catch { return; }
                const {source, type} = data || {};
                if (source !== 'run' && source !== 'party' && type !== 'resync_required') return;
                if (usageRefreshTimer !== undefined) return;
                usageRefreshTimer = setTimeout(() => {
                    usageRefreshTimer = undefined;
                    runUsage('ledger', loadUsage);
                    loadRuns();
                    loadTimeline();
                }, 1000);
            };
        },
        deactivate: closeAgentEvents,
        dispose: closeAgentEvents,
    });
    window.PageLifecycle.poll(()=>{if(current?.summary.running && !$('detail').open)return load();},10000);
})();
