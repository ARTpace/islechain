/* 多角色协作：队长派工、队员执行、成品图与失败返工（对话生图） */
(function (root) {
  'use strict';
  const state = { partyId: '', runId: '', busy: false, partyName: '' };
  const pendingSubmissions = new Map();
  const runWatches = new WeakMap();
  const activeStatuses = ['queued', 'planning', 'running', 'waiting', 'cancelling'];

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, ch => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
  }
  function face(name) { return esc((String(name || '?').trim()[0] || '?')); }
  function hue(name) {
    let hash = 0;
    const text = String(name || '');
    for (let i = 0; i < text.length; i++) hash = (hash * 31 + text.charCodeAt(i)) % 360;
    return hash;
  }
  function miniAvatar(name) {
    return '<span class="mini-av" style="--h:' + hue(name) + '">' + face(name) + '</span>';
  }
  function label(status) {
    return { pending: '等待', running: '进行中', done: '完成', failed: '失败',
      skipped: '已跳过', cancelled: '已取消' }[status] || '等待';
  }

  function short(text, max) {
    const value = String(text || '').replace(/\s+/g, ' ').trim();
    return value.length > max ? value.slice(0, max) + '…' : value;
  }

  /* 流程条：一步一个胶囊，点一下就跳到这名队员的执行卡 */
  function flowStep(step, index) {
    const status = step.status || 'pending';
    return '<button type="button" class="flow-step ' + status + '" data-step="' + esc(step.id) + '"'
      + ' title="' + esc((index + 1) + '. ' + (step.title || '') + ' · ' + (step.ownerName || step.owner || '')) + '">'
      + '<span class="flow-no">' + (index + 1) + '</span>'
      + miniAvatar(step.ownerName || step.owner)
      + '<span class="flow-name">' + esc(step.title || '') + '</span>'
      + '<em class="flow-dot">' + (status === 'done' ? '✓' : status === 'failed' ? '!' : '') + '</em>'
      + '</button>';
  }

  function planHtml(steps, name) {
    const list = steps || [];
    if (!list.length) return '';
    const done = list.filter(item => item.status === 'done' || item.status === 'skipped').length;
    return '<div class="party-plan" data-party="' + esc(name || '') + '">'
      + '<div class="party-plan-head"><b>队长安排了 ' + list.length + ' 步</b>'
      + '<span class="party-wave" hidden></span>'
      + '<span class="party-progress"><i style="width:' + Math.round(done / Math.max(1, list.length) * 100) + '%"></i></span>'
      + '<small>' + done + ' / ' + list.length + '</small></div>'
      + '<div class="party-flow">' + list.map(flowStep).join('') + '</div></div>';
  }

  function paintPlan(host, steps, name) {
    host.querySelector('.party-plan')?.remove();
    host.insertAdjacentHTML('afterbegin', planHtml(steps, name));
    return host.querySelector('.party-plan');
  }

  function markStep(host, id, status) {
    const pill = host.querySelector('.flow-step[data-step="' + id + '"]');
    if (pill) {
      pill.classList.remove('pending', 'running', 'done', 'failed', 'skipped', 'cancelled');
      pill.classList.add(status);
      const dot = pill.querySelector('.flow-dot');
      if (dot) dot.textContent = status === 'done' ? '✓' : status === 'failed' ? '!' : '';
    }
    const flow = host.querySelector('.party-flow');
    if (!flow) return;
    const all = Array.from(flow.querySelectorAll('.flow-step'));
    const finished = all.filter(node => node.classList.contains('done') || node.classList.contains('skipped')).length;
    const bar = host.querySelector('.party-progress i');
    if (bar) bar.style.width = Math.round(finished / Math.max(1, all.length) * 100) + '%';
    const count = host.querySelector('.party-plan-head small');
    if (count) count.textContent = finished + ' / ' + all.length;
  }

  function stepNote(host, id, text) {
    const pill = host.querySelector('.flow-step[data-step="' + id + '"]');
    if (pill && text) pill.title = text;
  }

  /* 点流程条 → 滚到对应队员卡并闪一下，方便对上号 */
  function jumpToStep(host, id) {
    const card = host.querySelector('.member-run[data-step="' + id + '"]');
    if (!card) return;
    card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    card.classList.add('is-flash');
    setTimeout(() => card.classList.remove('is-flash'), 900);
  }

  function memberCard(host, step, ownerName) {
    let card = host.querySelector('.member-run[data-step="' + step.id + '"]');
    if (card) return card;
    card = document.createElement('div');
    card.className = 'member-run';
    card.dataset.step = step.id;
    card.innerHTML = '<div class="member-head">'
      + (step.index ? '<span class="member-no">' + step.index + '</span>' : '')
      + '<span class="col-av is-letter" style="--h:' + hue(ownerName || step.owner) + '">' + face(ownerName || step.owner) + '</span>'
      + '<b>' + esc(ownerName || step.owner) + '</b><span>' + esc(step.title || '') + '</span>'
      + '<button type="button" class="member-peek" data-peek="1" title="预览这位成员的会话">预览</button>'
      + '<span class="state"><span class="spinner"></span></span></div>'
      + '<div class="member-live" hidden></div>'
      + '<div class="member-body"></div><div class="member-tool"></div>'
      + '<div class="chat-artifacts" hidden></div>';
    host.appendChild(card);
    card.querySelector('[data-peek]')?.addEventListener('click', event => {
      event.stopPropagation();
      if (!state.runId || !window.ChatSubagentPreview) return;
      window.ChatSubagentPreview.open({ runId: state.runId, stepId: step.id });
    });
    return card;
  }

  function partyHeaders(headers) {
    return { ...(typeof headers === 'function' ? headers() : {}), 'X-Art-Runtime': '1' };
  }

  async function submissionStorageKey(key) {
    if (!crypto.subtle) return '';
    const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(key));
    return 'islechain:party-pending:' + Array.from(new Uint8Array(bytes), byte => byte.toString(16).padStart(2, '0')).join('');
  }

  async function approve(host, event, allow, headers) {
    const box = host.querySelector('.party-approval[data-approval="' + event.id + '"]');
    const buttons = box.querySelectorAll('[data-allow]');
    buttons.forEach(button => { button.disabled = true; });
    try {
      const response = await fetch('/api/party/approve', {
        method: 'POST', headers: partyHeaders(headers),
        body: JSON.stringify({ id: event.id, allow: !!allow, run_id: event.state ? event.runId : '' })
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || '提交授权失败');
      const approved = event.state ? result.decision : allow;
      box.innerHTML = '<div>' + (approved ? '已允许这次调用。' : '已拒绝这次调用。') + '</div>';
      if (event.state) watchRun(host, result, headers);
    } catch (error) {
      const note = box.querySelector('.approval-error');
      if (note) note.textContent = error.message || '提交授权失败';
      buttons.forEach(button => { button.disabled = false; });
    }
  }

  function approvalBox(host, event, headers) {
    if (host.querySelector('.party-approval[data-approval="' + event.id + '"]')) return;
    const box = document.createElement('div');
    box.className = 'party-approval';
    box.dataset.approval = event.id;
    if (event.state) box.dataset.persistentApproval = '1';
    box.innerHTML = '<div>队员要调用工具：<b>' + esc(event.tool || '') + '</b>'
      + (event.risk ? '（' + esc(event.risk) + '）' : '') + '，需要你授权。</div>'
      + (event.moves ? '<ul class="party-file-list">' + event.moves.map(move => '<li>'
        + esc(move.source || move.name) + ' → ' + esc(move.destination || move.group) + '</li>').join('') + '</ul>' : '')
      + (event.state && !event.moves && event.arguments ? '<pre>' + esc(JSON.stringify(event.arguments, null, 2)) + '</pre>' : '')
      + '<div class="acts"><button type="button" class="ui-btn ui-btn-primary ui-btn-sm" data-allow="1">'
      + (event.moves ? '确认移动' : '允许') + '</button>'
      + '<button type="button" class="ui-btn ui-btn-ghost ui-btn-sm" data-allow="0">拒绝</button></div>';
    const error = document.createElement('div');
    error.className = 'approval-error';
    error.setAttribute('role', 'status');
    box.appendChild(error);
    box.addEventListener('click', e => {
      const btn = e.target.closest('[data-allow]');
      if (!btn) return;
      approve(host, event, btn.dataset.allow === '1', headers);
    });
    host.appendChild(box);
  }

  function watchRun(host, run, headers, poll = true) {
    const previous = runWatches.get(host);
    clearTimeout(previous?.timer);
    const watch = { id: run.id, status: run.status };
    runWatches.set(host, watch);
    if (run.id && previous?.id === run.id && activeStatuses.includes(previous.status) && run.status === 'done') {
      root.UIKit?.toast?.('小队任务已完成', 'ok');
    }
    const receiptWasOpen = host.querySelector('.party-file-receipt')?.open;
    host.querySelector('.party-run-state')?.remove();
    const status = document.createElement('div');
    status.className = 'party-run-state party-summary';
    const labels = { queued: '排队中', planning: '队长正在分工', running: '执行中',
      waiting: '等待确认', done: '已完成', failed: '未完成', partial: '部分完成',
      cancelling: '正在取消', cancelled: '已取消', review_failed: '未通过验收' };
    const summary = run.summary || (run.steps || []).filter(step => step.result || step.error)
      .map(step => step.title + ' · ' + (step.error || step.result)).join('\n');
    const nextTime = run.not_before || run.scheduled_at;
    const timing = run.status === 'queued' && nextTime > Date.now()
      ? ' · ' + new Date(nextTime).toLocaleString() : '';
    const caption = document.createElement('div');
    caption.textContent = (labels[run.status] || run.status) + timing + (summary ? '\n' + summary : '');
    status.appendChild(caption);
    if (activeStatuses.includes(run.status) && run.status !== 'cancelling') {
      const cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'ui-btn ui-btn-ghost ui-btn-sm';
      cancel.textContent = '取消任务';
      cancel.disabled = !!host.cancelPending;
      cancel.onclick = async () => {
        host.cancelPending = cancel.disabled = true;
        try {
          const response = await fetch('/api/party/run/' + encodeURIComponent(run.id) + '/cancel', {
            method: 'POST', headers: partyHeaders(headers)
          });
          const result = await response.json();
          if (!response.ok) throw new Error(result.detail || '无法取消任务');
          host.cancelPending = false;
          watchRun(host, result, headers);
        } catch (error) {
          host.cancelPending = false;
          const current = host.querySelector('.party-run-state button');
          if (current) current.disabled = false;
          if (runWatches.get(host) === watch) caption.textContent += '\n' + error.message;
        }
      };
      status.appendChild(cancel);
    }
    if (run.file_receipt?.length && run.status !== 'waiting') {
      const receipt = document.createElement('details');
      receipt.className = 'party-file-receipt';
      receipt.open = receiptWasOpen || ['failed', 'cancelled'].includes(run.status);
      const files = { moved: '已移动', skipped: '已跳过', failed: '失败', pending: '未移动' };
      const counts = Object.entries(files).map(([key, label]) => {
        const count = run.file_receipt.filter(row => row.status === key).length;
        return count ? label + ' ' + count : '';
      }).filter(Boolean);
      receipt.innerHTML = '<summary>文件回执 · ' + counts.join(' · ') + '</summary><ul class="party-file-list">'
        + run.file_receipt.map(row => '<li>' + esc(files[row.status]) + ' · ' + esc(row.source) + ' → '
          + esc(row.destination) + (row.detail ? '（' + esc(row.detail) + '）' : '') + '</li>').join('') + '</ul>';
      status.appendChild(receipt);
    }
    host.appendChild(status);
    (run.steps || []).forEach(step => markStep(host, step.id, step.status));
    const openIds = new Set((run.approvals || []).map(item => item.id));
    host.querySelectorAll('[data-persistent-approval]').forEach(box => {
      if (!openIds.has(box.dataset.approval)) box.remove();
    });
    (run.approvals || []).forEach(item => approvalBox(host, item, headers));
    if (host.renderArtifact) {
      const shown = new Set([...host.parentElement.querySelectorAll('img')]
        .map(image => image.getAttribute('data-original-src') || image.getAttribute('src')));
      for (const item of run.artifacts || []) {
        if (item.url && !shown.has(item.url)) {
          host.renderArtifact(host.parentElement, item.url);
          shown.add(item.url);
        }
      }
    }
    if (!poll || !activeStatuses.includes(run.status)) return;
    const firstDelay = run.status === 'waiting' ? 15000
      : run.status === 'queued' ? Math.max(3000, Math.min(60000, (nextTime || 0) - Date.now())) : 3000;
    async function refresh(failures = 0) {
      if (!host.isConnected || runWatches.get(host) !== watch) return;
      try {
        const response = await fetch('/api/party/run/' + encodeURIComponent(run.id), { headers: partyHeaders(headers) });
        if ([401, 403, 404].includes(response.status)) {
          caption.textContent = '任务已不可访问';
          return;
        }
        if (!response.ok) throw new Error('无法读取任务状态');
        const updated = await response.json();
        if (host.isConnected && runWatches.get(host) === watch) {
          const planChanged = updated.steps?.length && host.querySelectorAll('.flow-step').length !== updated.steps.length;
          if (planChanged) {
            paintPlan(host, updated.steps, updated.party_name);
          }
          watchRun(host, updated, headers);
        }
      } catch {
        if (!host.isConnected || runWatches.get(host) !== watch) return;
        caption.textContent = '暂时无法读取最新状态，正在重新连接。';
        const delay = Math.min(60000, Math.max(firstDelay, 3000 * 2 ** Math.min(failures, 5)));
        watch.timer = setTimeout(() => refresh(failures + 1), delay);
      }
    }
    watch.timer = setTimeout(refresh, firstDelay);
  }

  function failBox(host, event, ctx, ui) {
    const retry = event.retry || {};
    const canSame = retry.same && retry.same.allowed !== false;
    const others = (retry.others || []).slice(0, 2)
      .map(item => '<button type="button" class="ui-btn ui-btn-ghost ui-btn-sm" data-retry="' + esc(item.id) + '">换 ' + esc(item.name) + '</button>')
      .join('');
    const box = document.createElement('div');
    box.className = 'party-fail';
    box.innerHTML = '<div>这一步没成：' + esc(event.error || '未知错误') + '</div><div class="acts">'
      + (canSame ? '<button type="button" class="ui-btn ui-btn-ghost ui-btn-sm" data-retry="">原人重派</button>' : '')
      + others
      + '<button type="button" class="ui-btn ui-btn-ghost ui-btn-sm" data-retry-skip="1">跳过这步</button></div>';
    box.addEventListener('click', e => {
      const btn = e.target.closest('[data-retry],[data-retry-skip]');
      if (!btn) return;
      box.remove();
      const skip = btn.hasAttribute('data-retry-skip');
      const owner = btn.dataset.retry || '';
      retryRun(ctx, ui, { run_id: ui.runId, step_id: event.step, owner: skip ? '' : owner, skip: skip });
    });
    host.appendChild(box);
  }

  function retryRun(ctx, ui, payload) {
    consume('/api/party/retry', payload, ctx, ui, true);
  }

  async function consume(url, payload, ctx, ui, isRetry) {
    const res = await fetch(url, { method: 'POST', headers: partyHeaders(ctx.headers), body: JSON.stringify(payload) });
    if (!res.ok) {
      let detail = '小队调度失败';
      try { detail = (await res.json()).detail || detail; } catch (e) { /* ignore */ }
      const error = new Error(detail);
      error.httpStatus = res.status;
      throw error;
    }
    if (isRetry) {
      ui.host.querySelectorAll('.member-run, .party-fail, .party-approval').forEach(node => node.remove());
      ui.host.querySelector('.party-plan')?.remove();
      paintPlan(ui.host, ui.steps || [], state.partyName);
    }
    for await (const event of root.ChatSession.readEvents(res, ui.signal)) {
      await handle(event, ui, ctx);
      if (typeof ctx.onTick === 'function') ctx.onTick();
    }
  }

  function decorateSpeaker(row, reply, source) {
    row.classList.add('member-run--chat');
    row.querySelector(':scope > .member-avatar')?.remove();
    row.querySelector(':scope > .member-head')?.remove();
    const canOpen = reply.owner && root.PersonaLibraryEmbed;
    const avatar = document.createElement(canOpen ? 'button' : 'span');
    avatar.className = 'member-avatar';
    if (canOpen) {
      avatar.type = 'button';
      avatar.onclick = () => root.PersonaLibraryEmbed.open({
        personaId: reply.owner,
        title: title.textContent
      });
    }
    const heading = document.createElement('div');
    heading.className = 'member-head';
    const title = document.createElement('b');
    heading.appendChild(title);
    // 名字后面挂职业，光看名字认不出这是干什么的
    const role = document.createElement('span');
    role.className = 'member-role';
    heading.appendChild(role);
    const paintAvatar = () => {
      const persona = source?.find();
      title.textContent = reply.name || persona?.name || root.ChatPartyPicker?.nameOf(reply.owner) || '助手';
      const occupation = reply.occupation || persona?.occupation || root.ChatPartyPicker?.occupationOf?.(reply.owner) || '';
      role.textContent = occupation;
      role.hidden = !occupation;
      if (canOpen) {
        avatar.title = '打开' + title.textContent + '的角色档案';
        avatar.setAttribute('aria-label', avatar.title);
      }
      avatar.innerHTML = root.ChatPartyPicker?.avatarOf(reply.owner, 'col-av', persona) || miniAvatar(title.textContent);
      avatar.querySelector('img')?.addEventListener('error', () => {
        avatar.innerHTML = miniAvatar(title.textContent);
      }, { once: true });
    };
    paintAvatar();
    const picker = root.__chatPartyPicker;
    const ready = source?.ready || (picker && !picker.state.loaded && picker.ready);
    ready?.then?.(() => { if (avatar.parentNode === row) paintAvatar(); });
    row.prepend(avatar, heading);
  }

  async function handle(event, ui, ctx) {
    const host = ui.host;
    const steps = ui.steps || [];
    const step = steps.find(item => item.id === event.step) || {};
    switch (event.type) {
      case 'meta': {
        ui.run = event.run;
        ui.runId = event.runId;
        ui.acknowledge?.();
        ui.steps = event.plan || [];
        state.runId = event.runId;
        state.partyName = event.party || state.partyName;
        if (event.conversationId && typeof ctx.onConversation === 'function') ctx.onConversation(event.conversationId);
        if (event.userMessage && ui.userRow) ctx.syncUser(ui.userRow, event.userMessage);
        if (host) paintPlan(host, ui.steps, state.partyName);
        if (host && event.run) {
          if (event.assistantId) ui.bubble.closest('.chat-row')?.setAttribute('data-msg-id', event.assistantId);
          watchRun(host, event.run, ctx.headers, false);
        }
        break;
      }
      case 'groupReply': {
        await ctx.animateMember(event.message, ctx.text, ctx.refs || []);
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'plan':
        ui.steps = event.plan || [];
        paintPlan(host, ui.steps, state.partyName);
        break;
      case 'stepStart': {
        markStep(host, event.step, 'running');
        stepNote(host, event.step, event.brief || '');
        const row = Object.assign({}, ui.steps.find(item => item.id === event.step) || {}, event);
        memberCard(host, row, ctx.memberName ? ctx.memberName(event.owner) : (event.ownerName || event.owner));
        if (event.kind === 'image') {
          const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
          const bar = document.createElement('div');
          bar.className = 'party-barline';
          bar.dataset.bar = event.step;
          bar.innerHTML = '<span>0 / ' + (event.images || 1) + '</span><span class="track"><i></i></span>';
          card.appendChild(bar);
        }
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'model': {
        const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
        if (!card) break;
        let tag = card.querySelector('.member-model');
        if (!tag) {
          tag = document.createElement('span');
          tag.className = 'member-model';
          const state_ = card.querySelector('.state');
          card.querySelector('.member-head').insertBefore(tag, state_ || null);
        }
        tag.textContent = (event.auto ? '自动 · ' : '') + (event.model || '');
        tag.title = event.auto ? '跟随当前对话模型' : '角色指定的模型';
        break;
      }
      case 'wave': {
        const chip = host.querySelector('.party-wave');
        const list = event.steps || [];
        if (chip && list.length) {
          chip.hidden = false;
          chip.textContent = list.length > 1 ? '并行 ' + list.length + ' 路' : '进行中';
        }
        break;
      }
      case 'delta': {
        const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
        if (!card) break;
        const live = card.querySelector('.member-live');
        if (!live) break;
        live.hidden = false;
        live.textContent = (live.textContent + (event.text || '')).slice(-600);
        live.scrollTop = live.scrollHeight;
        if (typeof ctx.onTick === 'function') ctx.onTick();
        break;
      }
      case 'interject': {
        const text = event.text || '';
        const chips = Array.from(host.querySelectorAll('.party-interject'));
        let chip = chips.find(node => node.dataset.text === text);
        if (!chip) {
          chip = document.createElement('div');
          chip.className = 'party-interject';
          chip.dataset.text = text;
          host.appendChild(chip);
        }
        chip.classList.toggle('is-applied', !!event.applied);
        chip.textContent = (event.applied ? '插话已并入当前步：' : '插话已收到，下一步生效：') + text;
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'reviewStart': {
        const card = host.querySelector('.party-review');
        if (!card) {
          const box = document.createElement('div');
          box.className = 'party-review is-waiting';
          box.innerHTML = '<div class="party-review-head">' + miniAvatar(event.ownerName || event.owner)
            + '<b>' + esc(event.ownerName || '评审') + '</b><span>复核成品中</span></div>';
          host.appendChild(box);
        }
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'review': {
        let box = host.querySelector('.party-review');
        if (!box) {
          box = document.createElement('div');
          box.className = 'party-review';
          host.appendChild(box);
        }
        const issues = (event.issues || []).map(item => '<li>' + esc(item) + '</li>').join('');
        box.classList.remove('is-waiting');
        box.classList.add(event.verdict === 'pass' ? 'is-pass' : 'is-rework');
        box.innerHTML = '<div class="party-review-head">' + miniAvatar(event.ownerName || event.owner)
          + '<b>' + esc(event.ownerName || '评审') + '</b><span>'
          + ({ rework: '要返工', pass: '验收通过' }[event.verdict] || '验收结果待核实') + '</span></div>'
          + (issues ? '<ul>' + issues + '</ul>' : '')
          + (event.fix ? '<div class="party-review-fix">返工要求：' + esc(event.fix) + '</div>' : '');
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'imageProgress': {
        const bar = host.querySelector('[data-bar="' + event.step + '"]');
        if (bar) {
          bar.querySelector('span').textContent = event.index + ' / ' + event.total;
          bar.querySelector('i').style.width = Math.round(event.index / Math.max(1, event.total) * 100) + '%';
        }
        break;
      }
      case 'artifact': {
        const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
        if (!card) break;
        const grid = card.querySelector('.chat-artifacts');
        grid.hidden = false;
        grid.querySelectorAll('.pending[data-slot="' + event.index + '"]').forEach(node => node.remove());
        const art = document.createElement('div');
        art.className = 'art';
        art.innerHTML = '<span class="no">' + String(event.index).padStart(2, '0') + '</span>';
        const img = document.createElement('img');
        img.loading = 'lazy';
        img.decoding = 'async';
        img.src = event.url;
        art.appendChild(img);
        grid.appendChild(art);
        if (typeof ctx.onImage === 'function') ctx.onImage(event.url, img);
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'tool':
      case 'progress': {
        const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
        if (!card) break;
        const line = card.querySelector('.member-tool');
        if (line) line.textContent = event.name || event.label || event.message || '正在调用工具…';
        break;
      }
      case 'stepDone': {
        markStep(host, event.step, 'done');
        stepNote(host, event.step, event.result || '完成');
        const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
        if (card) {
          card.classList.add('is-done');
          card.querySelector('.state').innerHTML = '完成';
          const live = card.querySelector('.member-live');
          if (live) live.hidden = true;
          const tool = card.querySelector('.member-tool');
          if (tool) tool.textContent = '';
          const body = card.querySelector('.member-body');
          if (body && event.result) {
            body.textContent = event.result;
            if (event.result.length > 90 && !card.querySelector('.member-toggle')) {
              const toggle = document.createElement('button');
              toggle.type = 'button';
              toggle.className = 'member-toggle';
              toggle.textContent = '展开全文';
              toggle.addEventListener('click', () => {
                const open = card.classList.toggle('is-open');
                toggle.textContent = open ? '收起' : '展开全文';
              });
              card.appendChild(toggle);
            }
          }
        }
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'stepFail': {
        markStep(host, event.step, 'failed');
        stepNote(host, event.step, '失败：' + (event.error || ''));
        const card = host.querySelector('.member-run[data-step="' + event.step + '"]');
        if (card) {
          card.classList.add('is-failed');
          card.querySelector('.state').innerHTML = '失败';
          const line = card.querySelector('.member-tool');
          if (line) line.textContent = '';
        }
        failBox(host, event, ctx, ui);
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      }
      case 'approval':
        approvalBox(host, event, ctx.headers);
        if (typeof ctx.scroll === 'function') ctx.scroll();
        break;
      case 'approvalTimeout': {
        const box = host.querySelector('.party-approval[data-approval="' + event.id + '"]');
        if (box) box.innerHTML = '<div>授权超时，这次调用已按拒绝处理。</div>';
        break;
      }
      case 'done': {
        ui.steps = event.steps || ui.steps;
        (event.steps || []).forEach(item => markStep(host, item.id, item.status));
        const chip = host.querySelector('.party-wave');
        if (chip) {
          chip.hidden = false;
          chip.textContent = { done: '已完成', review_failed: '未通过验收' }[event.status] || '部分完成';
          chip.classList.add(event.status === 'done' ? 'is-ok' : 'is-part');
        }
        host.querySelectorAll('.party-interject:not(.is-applied)').forEach(chip => {
          chip.classList.add('is-missed');
          chip.textContent = chip.textContent + '（这轮已结束，没赶上）';
        });
        if (event.summary) {
          const note = document.createElement('div');
          note.className = 'party-summary';
          note.textContent = event.summary;
          host.appendChild(note);
        }
        break;
      }
      case 'message': {
        if (ui.bubble && event.id) ui.bubble.closest('.chat-row')?.setAttribute('data-msg-id', event.id);
        if (host && event.run) {
          ui.run = event.run;
          ui.receivedResult = true;
          for (const note of host.querySelectorAll(':scope > .party-summary:not(.party-run-state)')) note.remove();
          watchRun(host, event.run, ctx.headers);
        }
        break;
      }
      case 'error': {
        const note = document.createElement('div');
        note.className = 'party-fail';
        note.textContent = event.error || '小队执行中断';
        (host || ctx.addAssistant()).appendChild(note);
        break;
      }
      default: break;
    }
  }

  async function interject(text) {
    const value = String(text || '').trim();
    const active = state.active;
    if (!value || !active || !state.runId) return false;
    const headers = typeof active.ctx.headers === 'function'
      ? active.ctx.headers : () => ({ 'Content-Type': 'application/json' });
    try {
      const res = await fetch('/api/party/interject', {
        method: 'POST', headers: headers(),
        body: JSON.stringify({ run_id: state.runId, message: value }),
      });
      if (!res.ok) {
        let detail = '插话没送进去';
        try { detail = (await res.json()).detail || detail; } catch (e) { /* ignore */ }
        throw new Error(detail);
      }
      return true;
    } catch (error) {
      const note = document.createElement('div');
      note.className = 'party-fail';
      note.textContent = error.message || '插话没送进去';
      active.host.appendChild(note);
      return false;
    }
  }

  function bindFlow(host) {
    host.addEventListener('click', event => {
      const pill = event.target.closest('.flow-step');
      if (!pill) return;
      jumpToStep(host, pill.dataset.step);
    });
  }

  async function send(ctx) {
    if (state.busy || !state.partyId) {
      ctx.release?.();
      return false;
    }
    state.busy = true;
    const controller = new AbortController();
    const dispatch = /^\/派工\s+\S/.test(ctx.text);
    const payload = {
      party_id: state.partyId,
      message: ctx.text.replace(/^\/派工\s+/, ''),
      dispatch,
      conversation_id: ctx.conversationId() || '',
      reference_images: (ctx.refs || []).map(item => ({ url: item.url })),
      provider: ctx.provider || '',
      model: ctx.model || '',
      image_model: ctx.imageModel || '',
      size: ctx.size || '1024x1024',
      quality: ctx.quality || 'medium',
    };
    const key = dispatch ? JSON.stringify([ctx.owner || '', payload]) : '';
    const old = key && pendingSubmissions.get(key);
    const saved = old?.host?.isConnected ? old : null;
    const userRow = saved?.userRow || ctx.addUser(ctx.text, null, null, ctx.refs || []);
    const bubble = saved?.bubble || (dispatch ? ctx.addAssistant() : null);
    const host = saved?.host || (dispatch ? document.createElement('div') : null);
    if (host && !saved) {
      bubble.textContent = '';
      host.className = 'party-run';
      host.renderArtifact = ctx.renderArtifact;
      bubble.appendChild(host);
      bindFlow(host);
    }
    document.getElementById('chatCollabPick')?.classList.add('is-busy');
    const ui = { host, bubble, userRow, runId: '', steps: [], signal: controller.signal };
    state.active = host ? { ctx, host } : null;
    if (dispatch) {
      const storageKey = await submissionStorageKey(key).catch(() => '');
      let stored = '';
      if (storageKey) {
        try { stored = root.sessionStorage.getItem(storageKey); } catch { /* Storage may be disabled. */ }
      }
      payload.request_id = old?.requestId || stored || Array.from(crypto.getRandomValues(new Uint8Array(16)),
        value => value.toString(16).padStart(2, '0')).join('');
      pendingSubmissions.set(key, { requestId: payload.request_id, userRow, bubble, host });
      if (storageKey) {
        try { root.sessionStorage.setItem(storageKey, payload.request_id); } catch { /* Keep the in-page retry. */ }
      }
      ui.acknowledge = () => {
        pendingSubmissions.delete(key);
        if (storageKey) {
          try { root.sessionStorage.removeItem(storageKey); } catch { /* Storage may be disabled. */ }
        }
      };
    }

    async function submit() {
      host?.querySelector('.party-submit-error')?.remove();
      await consume('/api/party/stream', payload, ctx, ui, false);
      if (dispatch && !ui.runId) throw new Error('未收到派工回执');
      if (dispatch && ui.run && !ui.receivedResult) watchRun(host, ui.run, ctx.headers);
      if (typeof ctx.onDone === 'function') ctx.onDone(ui.runId);
    }

    function showFailure(error) {
      if (ui.run) {
        watchRun(host, ui.run, ctx.headers);
        return;
      }
      const status = error.httpStatus;
      const retry = dispatch && (!status || status >= 500 || [408, 429].includes(status));
      if (dispatch && !retry) ui.acknowledge();
      const note = document.createElement('div');
      note.className = 'party-fail party-submit-error';
      note.textContent = retry ? '暂未收到派工回执，可以找回本次任务。' : (error.message || '小队调度失败');
      if (retry) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'ui-btn ui-btn-ghost ui-btn-sm';
        button.textContent = '找回任务';
        button.onclick = reconnect;
        note.appendChild(button);
      }
      (host || ctx.addAssistant()).appendChild(note);
    }

    async function reconnect() {
      if (state.busy || !host.isConnected || pendingSubmissions.get(key)?.requestId !== payload.request_id) return;
      state.busy = true;
      state.active = { ctx, host };
      try {
        await submit();
      } catch (error) {
        showFailure(error);
      } finally {
        state.busy = false;
        state.active = null;
        state.runId = '';
      }
    }

    try {
      await submit();
    } catch (error) {
      showFailure(error);
    } finally {
      state.busy = false;
      state.active = null;
      state.runId = '';
      document.getElementById('chatCollabPick')?.classList.remove('is-busy');
      if (typeof ctx.release === 'function') ctx.release();
    }
    return true;
  }

  function renderSaved(bubble, msg, renderText, renderArtifact) {
    const party = msg && msg.party;
    if (!bubble || !party) return false;
    if (Array.isArray(party.replies)) {
      const original = bubble.querySelector('.chat-reply');
      if (original) original.hidden = true;
      const host = document.createElement('div');
      host.className = 'party-run';
      party.replies.forEach(reply => {
        const card = document.createElement('div');
        card.className = 'member-run';
        const body = document.createElement('div');
        body.className = 'member-body';
        renderText(body, reply.text);
        card.appendChild(body);
        decorateSpeaker(card, reply);
        host.appendChild(card);
      });
      bubble.appendChild(host);
      return true;
    }
    if (!party.steps) return false;
    if (bubble.querySelector('.party-run')) return true;
    const host = document.createElement('div');
    host.className = 'party-run';
    host.renderArtifact = renderArtifact;
    host.innerHTML = planHtml(party.steps, party.party_name);
    (party.steps || []).forEach(step => markStep(host, step.id, step.status));
    bindFlow(host);
    const review = party.review || {};
    if (review.verdict) {
      const box = document.createElement('div');
      box.className = 'party-review ' + (review.verdict === 'pass' ? 'is-pass' : 'is-rework');
      box.innerHTML = '<div class="party-review-head">' + miniAvatar(review.ownerName || review.owner)
        + '<b>' + esc(review.ownerName || '评审') + '</b><span>'
        + ({ rework: '要返工', pass: '验收通过' }[review.verdict] || '验收结果待核实') + '</span></div>'
        + (review.issues && review.issues.length
          ? '<ul>' + review.issues.map(item => '<li>' + esc(item) + '</li>').join('') + '</ul>' : '');
      host.appendChild(box);
    }
    bubble.appendChild(host);
    if (party.run_id && (party.approvals?.length || activeStatuses.includes(party.status)
        || party.file_receipt?.length || ['cancelled', 'review_failed'].includes(party.status))) {
      queueMicrotask(() => {
        if (host.isConnected) watchRun(host, { ...party, id: party.run_id }, root.chatHeaders);
      });
    }
    return true;
  }

  root.ChatPartyRun = {
    send: send,
    interject: interject,
    renderSaved: renderSaved,
    decorateSpeaker,
    setParty(id, name) { state.partyId = id || ''; state.partyName = name || ''; },
    getParty() { return state.partyId; },
    name() { return state.partyName; },
    busy() { return state.busy; },
  };
})(window);
