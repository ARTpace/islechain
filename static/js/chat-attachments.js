/*
 * 对话附件（ChatAttachments）
 * ------------------------------------------------------------
 * 把「添加参考图」升级成「添加文件」：
 *  - 图片（png/jpg/webp/gif/bmp/avif/tiff/ico/heic）→ 后端统一转 JPEG/PNG（长边 1568），
 *    再交给 RefImageManager 走原有参考图链路（出图 / 识图都不变）
 *  - 文档（pdf/docx/xlsx/pptx/csv/md/txt/json/代码…）→ 后端抽正文，
 *    存成 doc chip，发消息时随 payload.documents 一起送
 *
 * 解析全在后端 /api/chat/attachments：前端不做格式判断，也不碰二进制。
 */
(function (global) {
  'use strict';

  var ACCEPT = [
    'image/*',
    '.pdf', '.docx', '.xlsx', '.xlsm', '.xls', '.pptx',
    '.txt', '.md', '.csv', '.tsv', '.json', '.yaml', '.yml', '.xml',
    '.html', '.htm', '.log', '.srt', '.vtt',
    '.py', '.js', '.ts', '.jsx', '.tsx', '.vue', '.go', '.rs', '.java',
    '.c', '.h', '.cpp', '.hpp', '.cs', '.php', '.rb', '.swift', '.kt',
    '.sql', '.sh', '.ps1', '.toml', '.ini', '.conf'
  ].join(',');

  var MAX_FILES = 10;
  var docs = [];          // { id, name, text, meta, chars }
  var inputEl = null;
  var barEl = null;
  var pending = 0;

  function toast(msg, type) {
    if (typeof global.toast === 'function') { global.toast(msg, type ? { type: type } : undefined); return; }
    if (global.UIKit && typeof global.UIKit.toast === 'function') { global.UIKit.toast(msg, { type: type || 'info' }); return; }
    console.log('[ChatAttachments]', msg);
  }

  function ensureInput() {
    if (inputEl) return inputEl;
    inputEl = document.createElement('input');
    inputEl.type = 'file';
    inputEl.id = 'chatAttachInput';
    inputEl.accept = ACCEPT;
    inputEl.multiple = true;
    inputEl.style.display = 'none';
    inputEl.addEventListener('change', function () {
      var input = this;
      var raw = Array.prototype.slice.call(this.files || []);
      if (!raw.length) return;
      // 先把内容读进内存再清 value：直接清 value 会让 Chromium 把 File 的底层 blob 置空，
      // 表现就是 fetch 卡住、附件永远「解析中」。
      Promise.all(raw.map(function (f) {
        if (typeof f.arrayBuffer !== 'function') return Promise.resolve(f);
        return f.arrayBuffer()
          .then(function (buf) { return new File([buf], f.name, { type: f.type || '', lastModified: f.lastModified || Date.now() }); })
          .catch(function () { return f; });
      })).then(function (files) { return upload(files); })
        .then(function () { input.value = ''; }, function () { input.value = ''; });
    });
    document.body.appendChild(inputEl);
    return inputEl;
  }

  function ensureBar() {
    if (barEl && document.body.contains(barEl)) return barEl;
    var dock = document.getElementById('composerDock');
    var composer = document.getElementById('generationComposer');
    if (!dock || !composer) return null;
    barEl = document.getElementById('chatDocBar');
    if (!barEl) {
      barEl = document.createElement('div');
      barEl.id = 'chatDocBar';
      barEl.className = 'chat-doc-bar';
      dock.insertBefore(barEl, composer);
    }
    return barEl;
  }

  function iconDoc() {
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
      + '<path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/></svg>';
  }

  function chipHtml(doc) {
    return '<span class="chat-doc" data-doc-id="' + doc.id + '" title="' + String(doc.name).replace(/"/g, '&quot;') + '">'
      + '<span class="chat-doc-icon">' + iconDoc() + '</span>'
      + '<span class="chat-doc-name">' + String(doc.name).replace(/</g, '&lt;') + '</span>'
      + (doc.meta ? '<span class="chat-doc-meta">' + String(doc.meta).replace(/</g, '&lt;') + '</span>' : '')
      + '<button type="button" class="chat-doc-x" data-doc-id="' + doc.id + '" title="移除" aria-label="移除">✕</button>'
      + '</span>';
  }

  function render() {
    var bar = ensureBar();
    if (!bar) return;
    var html = docs.map(chipHtml).join('');
    if (pending > 0) {
      html += '<span class="chat-doc is-pending"><span class="chat-doc-icon">' + iconDoc() + '</span>'
        + '<span class="chat-doc-name">解析中…</span></span>';
    }
    bar.innerHTML = html;
    bar.hidden = !html;
  }

  function remove(id) {
    var idx = docs.findIndex(function (d) { return d.id === id; });
    if (idx < 0) return;
    docs.splice(idx, 1);
    render();
  }

  function bindBarOnce() {
    if (!barEl || barEl._bound) return;
    barEl._bound = true;
    barEl.addEventListener('click', function (e) {
      var x = e.target.closest('.chat-doc-x');
      if (x) { e.preventDefault(); remove(x.getAttribute('data-doc-id')); }
    });
  }

  function dataUrlToFile(dataUrl, name, mime) {
    return fetch(dataUrl).then(function (r) { return r.blob(); }).then(function (blob) {
      return new File([blob], name, { type: blob.type || mime || 'image/png' });
    });
  }

  function upload(files) {
    if (files.length > MAX_FILES) {
      toast('一次最多 ' + MAX_FILES + ' 个文件，已取前 ' + MAX_FILES + ' 个', 'warn');
      files = files.slice(0, MAX_FILES);
    }
    var fd = new FormData();
    try {
      files.forEach(function (f) { fd.append('files', f, f.name); });
    } catch (err) {
      toast('读取文件失败，请重新选择', 'error');
      return Promise.resolve();
    }
    pending += 1;
    render();
    return fetch('/api/chat/attachments', { method: 'POST', body: fd, credentials: 'same-origin' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (data) {
        var items = (data && data.items) || [];
        var errors = [];
        var images = [];
        items.forEach(function (item) {
          if (item.kind === 'image' && item.data_url) { images.push(item); return; }
          if (item.kind === 'document' && item.text) {
            docs.push({
              id: 'doc_' + Date.now() + '_' + Math.random().toString(36).slice(2, 7),
              name: item.name || '附件',
              text: item.text,
              meta: item.meta || '',
              chars: item.chars || item.text.length
            });
            return;
          }
          errors.push((item.name || '文件') + '：' + (item.error || '解析失败'));
        });
        if (images.length) {
          var mgr = global._refImgMgr;
          if (!mgr && typeof global.initRefImageManager === 'function') {
            try { global.initRefImageManager(); } catch (_) {}
            mgr = global._refImgMgr;
          }
          Promise.all(images.map(function (item) {
            var mime = (String(item.data_url).match(/^data:([^;]+)/) || [])[1] || 'image/jpeg';
            return dataUrlToFile(item.data_url, item.name || 'image.jpg', mime).catch(function () { return null; });
          })).then(function (list) {
            var ok = list.filter(Boolean);
            if (mgr && typeof mgr.addFiles === 'function') mgr.addFiles(ok);
            else if (ok.length) errors.push('参考图组件未就绪，图片没有加进去');
          });
        }
        if (errors.length) toast(errors.slice(0, 3).join('\n'), 'error');
        var added = items.filter(function (i) { return i.kind === 'document'; }).length;
        if (added) toast('已加入 ' + added + ' 个文档附件', 'success');
      })
      .catch(function (err) {
        toast('附件解析失败：' + (err && err.message ? err.message : err), 'error');
      })
      .then(function () {
        pending = Math.max(0, pending - 1);
        render();
        bindBarOnce();
        document.dispatchEvent(new CustomEvent('chat-attachments-changed'));
      });
  }

  function collect() {
    return docs.map(function (d) { return { name: d.name, text: d.text, meta: d.meta }; });
  }

  function clear() {
    if (!docs.length && !pending) return;
    docs = [];
    render();
    document.dispatchEvent(new CustomEvent('chat-attachments-changed'));
  }

  // 在用户气泡里列出这一轮的文档（历史回放也走这里）
  function renderInto(bubble, list) {
    if (!bubble || !list || !list.length) return;
    var old = bubble.querySelector('.chat-docs');
    if (old) old.remove();
    var box = document.createElement('div');
    box.className = 'chat-docs';
    box.innerHTML = list.map(function (item) {
      return '<span class="chat-doc chat-doc-static"><span class="chat-doc-icon">' + iconDoc() + '</span>'
        + '<span class="chat-doc-name">' + String(item.name || '附件').replace(/</g, '&lt;') + '</span>'
        + (item.meta ? '<span class="chat-doc-meta">' + String(item.meta).replace(/</g, '&lt;') + '</span>' : '')
        + '</span>';
    }).join('');
    bubble.appendChild(box);
  }

  function open() {
    ensureInput().click();
  }

  // 接管原来的「添加参考图」按钮：文案与行为都升级成文件
  function bindLegacyButton() {
    var btn = document.getElementById('refImageBtn');
    if (!btn || btn._attachBound) return;
    btn._attachBound = true;
    btn.setAttribute('onclick', '');
    btn.removeAttribute('onclick');
    btn.title = '添加文件（图片 / PDF / Word / Excel / PPT / 文本）';
    btn.setAttribute('aria-label', '添加文件');
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      open();
    }, true);
  }

  function boot() {
    ensureInput();
    ensureBar();
    bindBarOnce();
    render();
    bindLegacyButton();
    // 按钮可能被上游模块重建，低频兜一下
    setInterval(bindLegacyButton, 2000);
  }

  global.ChatAttachments = {
    open: open,
    upload: upload,
    collect: collect,
    clear: clear,
    renderInto: renderInto,
    docs: function () { return docs.slice(); },
    busy: function () { return pending > 0; },
    accept: ACCEPT
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})(window);
