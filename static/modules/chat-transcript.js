/* Message presentation only; no conversation or generation state. */
(() => {
    'use strict';
    // 心里话：模型按契约写在回复开头的 <mood>/<pulse>/<reflect>，后端已剥离，
    // 通过 inner 事件或消息的 inner 字段送过来。
    // 短句（1–2 行）按一行旁白显示，不折叠也不加标题；万一模型写长了才退回折叠块。
    const INNER_TITLES = {mood: 'MOOD', pulse: 'PULSE', reflect: '沉思'};
    // 一块气泡里的三段固定成：心里话 → 思考过程 → 正文。
    // 流式时三者到达顺序不固定，谁后到都会插在正文前，容易插成「心里话/正文/思考」；
    // 这里统一收口，顺序不对就重排。
    function orderParts(bubble) {
        const inner = bubble.querySelector('.chat-inner');
        const think = bubble.querySelector('.chat-think');
        const reply = bubble.querySelector('.chat-reply');
        const nodes = [inner, think, reply].filter(Boolean);
        if (nodes.length < 2) return;
        for (let i = 1; i < nodes.length; i += 1) {
            if (nodes[i].previousElementSibling !== nodes[i - 1]) {
                nodes.forEach(node => bubble.appendChild(node));
                return;
            }
        }
    }
    function paintInner(bubble, tag, text) {
        const shown = String(text || '')
            .replace(/\r\n?/g, '\n')
            .replace(/[ \t\u00a0\u3000]+$/gm, '')
            .replace(/\n{3,}/g, '\n\n')
            .trim()
            // 模型偶尔还是照旧习惯套一层括号；外面已经有引号了，剥掉
            .replace(/^[（(“"']+|[）)”"']+$/g, '')
            .trim();
        const key = String(tag || '').toLowerCase();
        const lines = shown ? shown.split('\n').filter(line => line.trim()) : [];
        const short = shown.length > 0 && shown.length <= 90 && lines.length <= 2;
        const form = short ? 'line' : 'fold';
        let box = bubble.querySelector('.chat-inner');
        if (!shown) {
            if (box) box.remove();
            return;
        }
        // 流式里先短后长会换形态；形态不一致就重建，别留下半截结构
        if (box && box.dataset.form !== form) { box.remove(); box = null; }
        if (!box) {
            if (form === 'line') {
                box = document.createElement('div');
                box.className = 'chat-inner';
                const body = document.createElement('div');
                body.className = 'chat-inner-body';
                box.append(body);
            } else {
                box = document.createElement('details');
                box.className = 'chat-inner';
                const head = document.createElement('summary');
                head.className = 'chat-inner-head';
                head.textContent = INNER_TITLES[key] || '内心独白';
                const body = document.createElement('div');
                body.className = 'chat-inner-body';
                box.append(head, body);
            }
            box.dataset.form = form;
            if (key) box.dataset.yuan = key;
            const think = bubble.querySelector('.chat-think');
            const replyEl = bubble.querySelector('.chat-reply');
            if (think) think.before(box);
            else bubble.insertBefore(box, replyEl || bubble.firstChild);
        }
        if (key) box.dataset.yuan = key;
        const body = box.querySelector('.chat-inner-body');
        if (body.textContent !== shown) body.textContent = shown;
        if (form === 'line') box.title = shown;
        orderParts(bubble);
    }
    function paintThinking(bubble, text) {
        const shown = String(text || '')
            .replace(/\r\n?/g, '\n')
            .replace(/[ \t\u00a0\u3000]+$/gm, '')
            .replace(/\n{3,}/g, '\n\n')
            .trim();
        let box = bubble.querySelector('.chat-think');
        // 旧版那条没有内容的「心里话」占位条清掉，避免和新独白块重复
        const stale = bubble.querySelector('.chat-think-voice');
        if (stale) stale.remove();
        if (!shown) {
            if (box) { box.remove(); }
            return;
        }
        if (!box) {
            const created = document.createElement('details');
            created.className = 'chat-think';
            const head = document.createElement('summary');
            head.className = 'chat-think-head';
            head.textContent = '思考过程';
            const thinkBody = document.createElement('div');
            thinkBody.className = 'chat-think-body';
            created.append(head, thinkBody);
            // 思考过程紧贴心里话下面，正文再往下
            const inner = bubble.querySelector('.chat-inner');
            const replyEl = bubble.querySelector('.chat-reply');
            if (inner) inner.after(created);
            else bubble.insertBefore(created, replyEl || bubble.firstChild);
            box = created;
        }
        const body = box.querySelector('.chat-think-body');
        if (body.textContent !== shown) {
            const stick = body.scrollHeight - body.scrollTop - body.clientHeight < 24;
            body.textContent = shown;
            if (box.open && stick) body.scrollTop = body.scrollHeight;
        }
        orderParts(bubble);
    }
    function formatChatTime(ts) {
        const date = new Date(Number(ts) || Date.now());
        if (Number.isNaN(date.getTime())) return '';
        const pad = n => String(n).padStart(2, '0');
        const hm = pad(date.getHours()) + ':' + pad(date.getMinutes());
        if (date.toDateString() === new Date().toDateString()) return hm;
        return (date.getMonth() + 1) + '-' + date.getDate() + ' ' + hm;
    }
    function stampChatTime(host, ts) {
        if (!host) return;
        let el = host.querySelector('.chat-time');
        if (!el) {
            el = document.createElement('div');
            el.className = 'chat-time';
            const foot = host.querySelector(':scope > .chat-user-foot, :scope > .chat-asst-foot') || host;
            const actions = foot.querySelector(':scope > .chat-user-actions');
            if (actions) foot.insertBefore(el, actions);
            else foot.appendChild(el);
        }
        const when = Number(ts) || Date.now();
        el.dataset.ts = String(when);
        el.textContent = formatChatTime(when);
    }
    function create({thread, previewSrc = value => value, onUser = () => {}, onAssistant = () => {}, onAppend = () => {}}) {
        function addUser(text, msgId, ts, attachments) {
            const empty = thread.querySelector('.chat-empty');
            if (empty) empty.remove();
            const row = document.createElement('div');
            row.className = 'chat-row user';
            if (msgId) row.dataset.msgId = msgId;
            const wrap = document.createElement('div');
            wrap.className = 'chat-bubble-wrap';
            const bubble = document.createElement('div');
            bubble.className = 'chat-user';
            const pics = (attachments || []).filter(item => item && item.url);
            if (pics.length) {
                const imgs = document.createElement('div');
                imgs.className = 'chat-imgs';
                pics.forEach((item, index) => {
                    const img = document.createElement('img');
                    img.loading = 'lazy';
                    img.decoding = 'async';
                    img.setAttribute('data-original-src', item.url);
                    img.src = previewSrc(item.url);
                    img.alt = item.name || '参考图';
                    const figure = document.createElement('div');
                    const number = document.createElement('span'); number.className = 'chat-ref-number'; number.textContent = '图 ' + (index + 1);
                    figure.append(img, number); imgs.appendChild(figure);
                });
                bubble.appendChild(imgs);
            }
            if (text) bubble.appendChild(document.createTextNode(text));
            wrap.appendChild(bubble);
            const foot = document.createElement('div');
            foot.className = 'chat-user-foot';
            wrap.appendChild(foot);
            row.appendChild(wrap);
            row._chatRefs = pics.map(item => ({ url: item.url, name: item.name || '' }));
            row.dataset.chatText = text || '';
            stampChatTime(foot, ts || Date.now());
            onUser(row);
            thread.appendChild(row);
            onAppend();
            return row;
        }
        function addAssistant(msgId, ts) {
            const empty = thread.querySelector('.chat-empty');
            if (empty) empty.remove();
            const row = document.createElement('div');
            row.className = 'chat-row';
            if (msgId) row.dataset.msgId = msgId;
            const stack = document.createElement('div');
            stack.className = 'chat-stack';
            const bubble = document.createElement('div');
            bubble.className = 'chat-asst';
            stack.appendChild(bubble);
            row.appendChild(stack);
            const foot = document.createElement('div');
            foot.className = 'chat-asst-foot';
            stack.appendChild(foot);
            stampChatTime(foot, ts || Date.now());
            thread.appendChild(row);
            onAssistant(bubble, '');
            onAppend();
            return bubble;
        }
        return {addUser, addAssistant};
    }
    function createReplyStream({paint, onUpdate = () => {}}) {
        let target = '', shown = '', timer = null, done;
        const tick = () => {
            timer = null;
            const remaining = target.slice(shown.length);
            const chars = Array.from(remaining);
            shown += chars.slice(0, Math.max(2, Math.ceil(chars.length / 10))).join('');
            paint(shown, true);
            onUpdate();
            if (shown !== target) timer = setTimeout(tick, 24);
            else if (done) { done(); done = null; }
        };
        return {
            push(text) {
                if (!text.startsWith(shown)) shown = '';
                target = text;
                if (timer === null && shown !== target) timer = setTimeout(tick, 24);
            },
            finish() {
                return shown === target ? Promise.resolve() : new Promise(resolve => { done = resolve; });
            },
            stop() {
                clearTimeout(timer); timer = null;
                if (done) { done(); done = null; }
            }
        };
    }
    function paintReply(bubble, parts, {render, onActions = () => {}}) {
        Array.from(bubble.childNodes).forEach(node => {
            if (node.nodeType === 3) node.remove();
        });
        let replyEl = bubble.querySelector('.chat-reply');
        if (!replyEl) {
            replyEl = document.createElement('div');
            replyEl.className = 'chat-reply';
            const anchor = bubble.querySelector('.chat-think') || bubble.querySelector('.chat-inner');
            if (anchor) anchor.after(replyEl);
            else bubble.insertBefore(replyEl, bubble.firstChild);
        }
        // 模型常在句间塞 3~5 个换行，pre-wrap 会把空行原样撑成大片空白；显示时彻底压掉空行，只保留单换行
        const shown = String(parts.reply || '')
            .replace(/\r\n?/g, '\n')
            .replace(/[ \t\u00a0\u3000]+$/gm, '')
            .trim();
        render(replyEl, shown);
        replyEl.style.display = shown ? '' : 'none';
        orderParts(bubble);
        onActions(bubble, parts.prompt);
    }
    window.ChatTranscript = {paintThinking, paintInner, formatChatTime, stampChatTime, create, createReplyStream, paintReply};
})();
