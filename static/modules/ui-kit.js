/* =====================================================================
   ui-kit.js — 共享 UI 原语的行为层（配合 static/css/ui-kit.css）
   ---------------------------------------------------------------------
   window.UIKit 暴露 7 个原语的渲染/绑定能力，无第三方依赖：
     UIKit.toolbar(o) -> html      UIKit.card(o)    -> html
     UIKit.toast(msg, o)           UIKit.confirm(o) -> Promise<boolean>
     UIKit.progress(el, state)     UIKit.dropzone(el, o) -> api
     UIKit.empty(el, o)
   约定：业务脚本照旧按 id / 元素引用工作；本文件不改 DOM id，不接管页面状态。
   ===================================================================== */
(function () {
  'use strict';

  var kit = { version: '1.0.0' };

  function esc(value) {
    return String(value == null ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  /* ---------------- 1. 工具条（渲染为 HTML 字符串） ---------------- */
  kit.toolbar = function (o) {
    o = o || {};
    var sub = o.sub ? '<p class="ui-toolbar-sub">' + esc(o.sub) + '</p>' : '';
    return '<header class="ui-toolbar">'
      + '<div>'
      + '<h2 class="ui-toolbar-title">' + esc(o.title) + '</h2>'
      + sub
      + '</div>'
      + '<div class="ui-toolbar-actions">' + (o.actions || '') + '</div>'
      + '</header>';
  };

  /* ---------------- 2. 卡片（渲染为 HTML 字符串） -------------------- */
  kit.card = function (o) {
    o = o || {};
    var head = o.head
      ? '<div class="ui-card-head">'
        + '<h3 class="ui-card-title">' + esc(o.head) + '</h3>'
        + (o.extra ? '<div class="ui-card-extra">' + o.extra + '</div>' : '')
        + '</div>'
      : '';
    var bodyCls = 'ui-card-body' + (o.flush ? ' ui-card-body--flush' : '');
    var foot = o.foot ? '<div class="ui-card-foot">' + o.foot + '</div>' : '';
    return '<section class="ui-card' + (o.edge ? ' ui-edged' : '') + '">'
      + head
      + '<div class="' + bodyCls + '">' + (o.body || '') + '</div>'
      + foot
      + '</section>';
  };

  /* ---------------- 3. Toast ---------------------------------------- */
  function toastHost() {
    var host = document.querySelector('.ui-toast-host');
    if (!host) {
      host = document.createElement('div');
      host.className = 'ui-toast-host';
      document.body.appendChild(host);
    }
    return host;
  }

  kit.toast = function (msg, o) {
    o = o || {};
    var type = o.type || 'info';
    var host = toastHost();
    var el = document.createElement('div');
    el.className = 'ui-toast'
      + (type === 'ok' ? ' ui-toast--ok' : '')
      + (type === 'error' ? ' ui-toast--error' : '');
    el.setAttribute('role', 'status');
    el.textContent = String(msg == null ? '' : msg);
    host.appendChild(el);

    var timer = null;
    function dismiss() {
      if (el.__kitOut) return;
      el.__kitOut = true;
      if (timer) clearTimeout(timer);
      el.classList.add('ui-toast--out');
      setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
        if (host && !host.children.length && host.parentNode) host.parentNode.removeChild(host);
      }, 200);
    }

    /* 带动作的提示：撤销 / 重试 / 查看。文案左、按钮右，点完自动收起 */
    var act = o.action;
    if (act && act.label) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ui-toast-action';
      btn.textContent = String(act.label);
      btn.addEventListener('click', function () {
        dismiss();
        if (typeof act.onClick === 'function') act.onClick();
      });
      el.appendChild(btn);
    }

    var dflt = act && act.label ? 4800 : 2400;
    var ms = Number(o.timeout) > 0 ? Number(o.timeout) : dflt;
    timer = setTimeout(dismiss, ms);
    el.close = dismiss;
    return el;
  };

  /* ---------------- 4. 模态 / 确认框 --------------------------------- */
  /* 是否触摸端：真实设备看指针类型，原型页/预览看 data-device 模拟 */
  function uiIsTouch() {
    if (document.body) {
      var d = document.body.getAttribute('data-device');
      if (d === 'tablet' || d === 'phone') return true;
    }
    if (window.matchMedia && window.matchMedia('(pointer: coarse)').matches) return true;
    return window.innerWidth < 720;
  }

  /* ---------------- 4b. 底部抽屉 ------------------------------------
     UIKit.sheet({ title, body, actions:[{label, value, kind}] })
       -> { el, close(value), result: Promise }
     手机：从底部升起、圆角只在上沿、按钮竖排占满宽、避让安全区。
     平板横屏 / 桌面：同一份 DOM 自动变成居中卡片（纯 CSS，见 §20）。
     ------------------------------------------------------------- */
  kit.sheet = function (o) {
    o = o || {};
    var opener = document.activeElement;      /* 关闭后把焦点还给它 */
    var scrim = document.createElement('div');
    scrim.className = 'ui-sheet-scrim';

    var el = document.createElement('div');
    el.className = 'ui-sheet';
    el.setAttribute('role', 'dialog');
    el.setAttribute('aria-modal', 'true');
    if (o.title) el.setAttribute('aria-label', o.title);

    var grip = document.createElement('div');
    grip.className = 'ui-sheet-grip';
    el.appendChild(grip);

    if (o.title !== null && o.title !== undefined) {
      var head = document.createElement('div');
      head.className = 'ui-sheet-head';
      var headText = document.createElement('span');
      headText.textContent = o.title || '';
      head.appendChild(headText);
      var xBtn = document.createElement('button');
      xBtn.type = 'button';
      xBtn.className = 'ui-sheet-close';
      xBtn.setAttribute('aria-label', '关闭');
      xBtn.textContent = '✕';
      xBtn.addEventListener('click', function () { close(false); });
      head.appendChild(xBtn);
      el.appendChild(head);
    }
    if (o.body) {
      var body = document.createElement('div');
      body.className = 'ui-sheet-body';
      if (typeof o.body === 'string' && /</.test(o.body)) body.innerHTML = o.body;
      else body.textContent = o.body;
      el.appendChild(body);
    }

    var foot = document.createElement('div');
    foot.className = 'ui-sheet-foot';
    var resolver = null;
    var result = new Promise(function (res) { resolver = res; });
    var buttons = [];

    function close(value) {
      if (el.__closed) return;
      el.__closed = true;
      el.classList.remove('is-open');
      scrim.classList.remove('is-open');
      document.removeEventListener('keydown', onKey, true);
      document.body.style.overflow = el.__prevOverflow || '';
      if (opener && opener.focus && document.contains(opener)) {
        try { opener.focus(); } catch (e) { }
      }
      setTimeout(function () {
        if (el.parentNode) el.parentNode.removeChild(el);
        if (scrim.parentNode) scrim.parentNode.removeChild(scrim);
      }, 220);
      if (resolver) resolver(value);
    }
    function onKey(e) {
      if (e.key === 'Escape') { e.preventDefault(); close(false); }
    }

    (o.actions || [{ label: '关闭', value: true }]).forEach(function (a) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'ui-btn' + (a.kind === 'primary' ? ' ui-btn-primary'
        : (a.kind === 'danger' ? ' ui-btn-danger' : ' ui-btn-ghost'));
      b.textContent = a.label || '';
      b.addEventListener('click', function () { close(a.value === undefined ? true : a.value); });
      foot.appendChild(b);
      buttons.push(b);
    });
    if (foot.childNodes.length) el.appendChild(foot);

    el.__prevOverflow = document.body.style.overflow;
    document.body.appendChild(scrim);
    document.body.appendChild(el);
    document.body.style.overflow = 'hidden';
    scrim.addEventListener('click', function () { close(false); });
    document.addEventListener('keydown', onKey, true);

    /* 强制一次回流让初始 transform 生效，再上 is-open —— 不用 rAF（后台标签页会被暂停） */
    void el.offsetWidth;
    el.classList.add('is-open');
    scrim.classList.add('is-open');
    var first = el.querySelector('.ui-btn-primary') || buttons[0];
    if (first) first.focus();

    return { el: el, close: close, result: result };
  };

  kit.confirm = function (o) {
    o = o || {};
    /* 触摸端不用居中弹窗：改成底部抽屉，按钮竖排、拇指够得着 */
    if (uiIsTouch()) {
      return kit.sheet({
        title: o.title || '确认操作',
        body: o.body || '',
        actions: [
          { label: o.cancelText || '取消', value: false, kind: 'ghost' },
          { label: o.okText || '确定', value: true, kind: 'primary' }
        ]
      }).result.then(function (v) { return v === true; });
    }
    return new Promise(function (resolve) {
      var dlg = document.createElement('dialog');
      dlg.className = 'ui-modal';

      var card = document.createElement('div');
      card.className = 'ui-modal-card';

      var head = document.createElement('div');
      head.className = 'ui-modal-head';
      head.textContent = o.title || '确认操作';

      var body = document.createElement('div');
      body.className = 'ui-modal-body';
      body.textContent = o.body || '';

      var foot = document.createElement('div');
      foot.className = 'ui-modal-foot';

      var cancel = document.createElement('button');
      cancel.type = 'button';
      cancel.className = 'ui-btn ui-btn-ghost';
      cancel.textContent = o.cancelText || '取消';

      var ok = document.createElement('button');
      ok.type = 'button';
      ok.className = 'ui-btn ui-btn-primary';
      ok.textContent = o.okText || '确定';

      foot.appendChild(cancel);
      foot.appendChild(ok);
      card.appendChild(head);
      card.appendChild(body);
      card.appendChild(foot);
      dlg.appendChild(card);
      document.body.appendChild(dlg);

      var settled = false;
      function close(value) {
        if (settled) return;
        settled = true;
        try { dlg.close(); } catch (e) {}
        if (dlg.parentNode) dlg.parentNode.removeChild(dlg);
        resolve(value);
      }

      cancel.addEventListener('click', function () { close(false); });
      ok.addEventListener('click', function () { close(true); });
      dlg.addEventListener('cancel', function (e) { e.preventDefault(); close(false); });
      dlg.addEventListener('click', function (e) { if (e.target === dlg) close(false); });

      dlg.showModal();
      ok.focus();
    });
  };

  /* ---------------- 5. 进度 / 状态区 --------------------------------- */
  kit.progress = function (target, state) {
    if (!target) return null;
    state = state || {};
    target.classList.add('ui-progress');
    if (!target.querySelector('.ui-progress-track')) {
      target.innerHTML = '<div class="ui-progress-track"><div class="ui-progress-bar"></div></div>'
        + '<div class="ui-progress-label"><span data-role="label"></span><span data-role="value"></span></div>';
    }
    var bar = target.querySelector('.ui-progress-bar');
    var labelEl = target.querySelector('[data-role="label"]');
    var valueEl = target.querySelector('[data-role="value"]');
    var pct = Number(state.percent);
    if (!isFinite(pct)) pct = 0;
    pct = Math.max(0, Math.min(100, pct));
    if (bar) bar.style.width = pct + '%';
    target.dataset.state = state.state || 'running';
    if (labelEl) labelEl.textContent = state.label || '';
    if (valueEl) {
      var text = state.value != null
        ? state.value
        : (state.state === 'error' ? '失败' : (state.state === 'done' ? '完成' : pct + '%'));
      valueEl.textContent = text;
    }
    return target;
  };

  /* ---------------- 6. 上传区 --------------------------------------- */
  kit.dropzone = function (target, o) {
    if (!target) return null;
    o = o || {};
    target.classList.add('ui-dropzone');

    var input = target.querySelector('input[type="file"]');
    if (!input) {
      input = document.createElement('input');
      input.type = 'file';
      input.accept = o.accept || 'image/*';
      if (o.multiple) input.multiple = true;
      target.appendChild(input);
    }

    var preview = target.querySelector('.ui-dropzone-preview');
    if (!preview) {
      preview = document.createElement('img');
      preview.className = 'ui-dropzone-preview';
      preview.alt = '已选图片预览';
      target.insertBefore(preview, target.firstChild);
    }

    var clearBtn = target.querySelector('.ui-dropzone-clear');
    if (!clearBtn) {
      clearBtn = document.createElement('button');
      clearBtn.type = 'button';
      clearBtn.className = 'ui-dropzone-clear';
      clearBtn.title = '清除';
      clearBtn.setAttribute('aria-label', '清除已选文件');
      clearBtn.textContent = '×';
      target.appendChild(clearBtn);
    }

    var objectUrl = null;

    var api = {
      el: target,
      input: input,
      file: function () { return input.files && input.files[0] || null; },
      setPreview: function (src) {
        if (!src) return api.clear();
        preview.src = src;
        target.classList.add('has-preview');
        return api;
      },
      clear: function () {
        input.value = '';
        preview.removeAttribute('src');
        target.classList.remove('has-preview');
        if (objectUrl) {
          try { URL.revokeObjectURL(objectUrl); } catch (e) {}
          objectUrl = null;
        }
        if (o.onClear) o.onClear();
        return api;
      }
    };

    function accepted(file) {
      var accept = (input.accept || '').toLowerCase();
      if (!accept) return true;
      var type = (file.type || '').toLowerCase();
      var name = (file.name || '').toLowerCase();
      return accept.split(',').some(function (rule) {
        rule = rule.trim();
        if (!rule) return false;
        if (rule.indexOf('.') === 0) return name.slice(-rule.length) === rule;
        if (rule.slice(-1) === '*') return type.indexOf(rule.slice(0, -1)) === 0;
        return type === rule;
      });
    }

    function take(file) {
      if (!file) return;
      if (!accepted(file)) {
        kit.toast('文件类型不支持：' + (file.type || file.name || '未知'), 'error');
        return;
      }
      if (objectUrl) {
        try { URL.revokeObjectURL(objectUrl); } catch (e) {}
        objectUrl = null;
      }
      if (/^image\//.test(file.type || '')) {
        objectUrl = URL.createObjectURL(file);
        api.setPreview(objectUrl);
      } else {
        target.classList.remove('has-preview');
      }
      if (o.onFile) o.onFile(file, api);
    }

    target.addEventListener('click', function (e) {
      if (e.target.closest('.ui-dropzone-clear')) return;
      input.click();
    });
    target.addEventListener('dragover', function (e) {
      e.preventDefault();
      target.classList.add('is-dragover', 'dragover');
    });
    target.addEventListener('dragleave', function () {
      target.classList.remove('is-dragover', 'dragover');
    });
    target.addEventListener('drop', function (e) {
      e.preventDefault();
      target.classList.remove('is-dragover', 'dragover');
      var dt = e.dataTransfer;
      if (dt && dt.files && dt.files[0]) take(dt.files[0]);
    });
    input.addEventListener('change', function () {
      if (input.files && input.files[0]) take(input.files[0]);
    });
    clearBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      api.clear();
    });

    return api;
  };

  /* ---------------- 7. 空态 ----------------------------------------- */
  kit.empty = function (target, o) {
    if (!target) return null;
    o = o || {};
    target.classList.add('ui-empty');
    target.textContent = '';
    if (o.icon) {
      var icon = document.createElement('div');
      icon.className = 'ui-empty-icon';
      icon.textContent = o.icon;
      target.appendChild(icon);
    }
    var title = document.createElement('div');
    title.className = 'ui-empty-title';
    title.textContent = o.title || '暂无内容';
    target.appendChild(title);
    if (o.hint) {
      var hint = document.createElement('div');
      hint.className = 'ui-empty-hint';
      hint.textContent = o.hint;
      target.appendChild(hint);
    }
    return target;
  };

  /* 滑杆：值 → --p，驱动轨道填充 */
  var rangeBindings = new WeakMap();
  kit.range = function (input, opts) {
    var el = typeof input === 'string' ? document.querySelector(input) : input;
    if (!el) return null;
    if (rangeBindings.has(el)) rangeBindings.get(el).destroy();
    var o = opts || {};
    var sync = function () {
      var min = o.min != null ? Number(o.min) : (el.min === '' ? 0 : Number(el.min));
      var max = o.max != null ? Number(o.max) : (el.max === '' ? 100 : Number(el.max));
      if (!isFinite(min)) min = 0;
      if (!isFinite(max)) max = 100;
      var v = parseFloat(el.value) || 0;
      var p = max === min ? 0 : Math.max(0, Math.min(100, (v - min) / (max - min) * 100));
      el.style.setProperty('--p', p + '%');
      if (o.output) {
        var output = typeof o.output === 'string' ? document.getElementById(o.output) : o.output;
        var text = o.format ? o.format(v) : el.value;
        if (output) output.textContent = text;
        el.setAttribute('aria-valuetext', text);
      }
      if (o.onInput) o.onInput(v);
    };
    el.addEventListener('input', sync);
    sync();
    var destroyed = false;
    var api = { el: el, sync: sync, destroy: function () {
      if (destroyed) return;
      destroyed = true; el.removeEventListener('input', sync); rangeBindings.delete(el);
    }};
    rangeBindings.set(el, api);
    return api;
  };

  /* 数字步进：data-step="-1" / "1" 的按钮 + 中间 input */
  kit.stepper = function (root, opts) {
    var el = typeof root === 'string' ? document.querySelector(root) : root;
    if (!el) return null;
    var input = el.querySelector('input');
    if (!input) return null;
    var o = opts || {};
    var min = o.min != null ? o.min : (isNaN(parseFloat(input.min)) ? -Infinity : parseFloat(input.min));
    var max = o.max != null ? o.max : (isNaN(parseFloat(input.max)) ? Infinity : parseFloat(input.max));
    var step = o.step != null ? o.step : (parseFloat(input.step) || 1);
    var clamp = function (v) {
      if (isNaN(v)) v = min === -Infinity ? 0 : min;
      v = Math.min(max, Math.max(min, v));
      return Math.round(v * 1000) / 1000;
    };
    var commit = function (v) {
      input.value = clamp(v);
      input.dispatchEvent(new Event('input', { bubbles: true }));
      return input.value;
    };
    Array.prototype.forEach.call(el.querySelectorAll('[data-step]'), function (btn) {
      btn.addEventListener('click', function () {
        commit((parseFloat(input.value) || 0) + parseFloat(btn.dataset.step) * step);
      });
    });
    input.addEventListener('change', function () { input.value = clamp(parseFloat(input.value)); });
    commit(input.value);
    return { el: el, set: commit };
  };

  /* 滑条 + 参数框：双向同步，边界钳制，按 step 取整，精度随 step */
  kit.sliderField = function (root, opts) {
    var el = typeof root === 'string' ? document.querySelector(root) : root;
    if (!el) return null;
    var range = el.querySelector('.ui-range');
    var num = el.querySelector('.ui-slider-input');
    if (!range || !num) return null;
    var o = opts || {};
    var min = o.min != null ? o.min : (parseFloat(range.min) || 0);
    var max = o.max != null ? o.max : (parseFloat(range.max) || 100);
    var step = o.step != null ? o.step : (parseFloat(range.step) || 1);
    var decimals = o.decimals != null ? o.decimals
      : (String(step).indexOf('.') > -1 ? String(step).split('.')[1].length : 0);
    var roundStep = function (v) {
      var n = Math.round((v - min) / step) * step + min;
      return Math.round(n * 10000) / 10000;
    };
    var clamp = function (v) {
      if (isNaN(v)) v = min;
      v = Math.min(max, Math.max(min, v));
      return roundStep(v);
    };
    var fmt = function (v) { return Number(v).toFixed(decimals); };
    var paint = function (v) {
      var p = max === min ? 0 : (v - min) / (max - min) * 100;
      range.value = v;
      range.style.setProperty('--p', p + '%');
      num.value = fmt(v);
      if (o.onInput) o.onInput(v);
    };
    range.addEventListener('input', function () { paint(clamp(parseFloat(range.value) || min)); });
    num.addEventListener('change', function () { paint(clamp(parseFloat(num.value))); });
    num.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); paint(clamp(parseFloat(num.value))); num.blur(); }
    });
    paint(clamp(parseFloat(range.value)));
    return { el: el, set: function (v) { paint(clamp(v)); } };
  };

  /* 前后对比：range 驱动 --split */
  kit.compare = function (root) {
    var el = typeof root === 'string' ? document.querySelector(root) : root;
    if (!el) return null;
    var input = el.querySelector('.ui-compare-input');
    if (!input) return null;
    var sync = function () {
      el.style.setProperty('--split', (parseFloat(input.value) || 50) + '%');
    };
    input.addEventListener('input', sync);
    sync();
    return { el: el, sync: sync };
  };

  // One lifecycle for existing menu DOM and UIKit.menu; no business state or skin.
  var menuSurfaces = new WeakMap(), activeMenuSurface = null;
  kit.menuSurface = function (el, options) {
    if (menuSurfaces.has(el)) return menuSurfaces.get(el);
    var o = options || {}, opened = false, opener = null, destroyed = false;
    var selector = o.items || 'button, [role="menuitem"]';
    function items() {
      return Array.from(el.querySelectorAll(selector)).filter(function (item) {
        return !item.disabled && item.getAttribute('aria-disabled') !== 'true' && !item.hidden && item.getClientRects().length;
      });
    }
    function show(on) {
      if (o.show) o.show(on);
      else el.hidden = !on;
    }
    function close(restore) {
      if (!opened) return;
      opened = false;
      document.removeEventListener('pointerdown', outside, true);
      document.removeEventListener('keydown', keydown, true);
      window.removeEventListener('resize', resized);
      if (activeMenuSurface === api) activeMenuSurface = null;
      var previous = opener; opener = null;
      if (previous) previous.setAttribute('aria-expanded', 'false');
      var ownsFocus = el.contains(document.activeElement);
      show(false);
      if (restore !== false && ownsFocus && previous && previous.isConnected) previous.focus();
      if (o.onClose) o.onClose();
    }
    function outside(e) {
      if (!el.contains(e.target) && !(opener && opener.contains(e.target))) close(false);
    }
    function resized() { close(); }
    function keydown(e) {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); return; }
      if (e.key === 'Tab') { close(); return; }
      if (!el.contains(document.activeElement) && document.activeElement !== opener) return;
      var list = items(), index = list.indexOf(document.activeElement), target;
      if (e.key === 'ArrowDown') target = list[(index + 1) % list.length];
      else if (e.key === 'ArrowUp') target = list[(index - 1 + list.length) % list.length];
      else if (e.key === 'Home') target = list[0];
      else if (e.key === 'End') target = list[list.length - 1];
      else if ((e.key === 'Enter' || e.key === ' ') && document.activeElement.tagName !== 'BUTTON') {
        e.preventDefault(); document.activeElement.click(); return;
      }
      if (target) { e.preventDefault(); target.focus(); }
    }
    function picked(e) {
      var item = e.target.closest(selector);
      if (item && el.contains(item) && !item.disabled && o.closeOnSelect !== false) close();
    }
    function focusAfterTransition(e) {
      if (e.target !== el || !opened || document.activeElement !== opener) return;
      var list = items();
      var selected = list.find(function (item) { return item.matches('.is-active, .active, [aria-checked="true"]'); }) || list[0];
      if (selected) selected.focus();
    }
    function open(at, trigger) {
      if (destroyed) return api;
      if (activeMenuSurface && activeMenuSurface !== api) activeMenuSurface.close(false);
      opener = trigger || document.activeElement;
      if (opener === document.body || el.contains(opener)) opener = null;
      opened = true; activeMenuSurface = api; show(true);
      el.setAttribute('role', 'menu');
      if (opener) {
        opener.setAttribute('aria-haspopup', 'menu'); opener.setAttribute('aria-expanded', 'true');
        if (opener.tabIndex < 0 && !opener.hasAttribute('tabindex')) opener.setAttribute('tabindex', '-1');
      }
      if (at) {
        var rect = opener && opener.getBoundingClientRect();
        var x = at.x, y = at.y;
        el.style.position = 'fixed';
        el.style.maxHeight = Math.max(1, window.innerHeight - 16) + 'px';
        el.style.maxWidth = Math.max(1, window.innerWidth - 16) + 'px';
        el.style.overflowY = 'auto';
        if (at.align === 'end' && rect) x = rect.right - el.offsetWidth;
        if (at.anchor && rect && y + el.offsetHeight > window.innerHeight - 8) y = rect.top - el.offsetHeight - (at.gap || 4);
        el.style.left = Math.max(8, Math.min(x, window.innerWidth - el.offsetWidth - 8)) + 'px';
        el.style.top = Math.max(8, Math.min(y, window.innerHeight - el.offsetHeight - 8)) + 'px';
      }
      var list = items();
      list.forEach(function (item) { item.setAttribute('role', 'menuitem'); if (item.tagName !== 'BUTTON') item.tabIndex = -1; });
      var selected = list.find(function (item) { return item.matches('.is-active, .active, [aria-checked="true"]'); }) || list[0];
      if (selected) selected.focus();
      document.addEventListener('pointerdown', outside, true);
      document.addEventListener('keydown', keydown, true);
      window.addEventListener('resize', resized);
      return api;
    }
    function destroy() {
      if (destroyed) return;
      destroyed = true; close();
      el.removeEventListener('click', picked);
      el.removeEventListener('transitionend', focusAfterTransition);
      menuSurfaces.delete(el);
    }
    var api = {open:open, close:close, destroy:destroy, get isOpen() { return opened; }};
    el.addEventListener('click', picked);
    el.addEventListener('transitionend', focusAfterTransition);
    menuSurfaces.set(el, api);
    return api;
  };

  /* 上下文菜单：点开 / 点外关闭 / Esc 关闭 */
  kit.ctxmenu = function (trigger, pop, opts) {
    var t = typeof trigger === 'string' ? document.querySelector(trigger) : trigger;
    var p = typeof pop === 'string' ? document.querySelector(pop) : pop;
    if (!t || !p) return null;
    if (p.__uiContextMenu) return p.__uiContextMenu;
    var o = opts || {};
    var surface = kit.menuSurface(p, {items: '.ui-ctxmenu-item'});
    function toggle(e) { e.stopPropagation(); surface.isOpen ? surface.close() : surface.open(null, t); }
    function pick(e) {
      var item = e.target.closest('.ui-ctxmenu-item');
      if (item && p.contains(item) && !item.disabled && o.onPick) o.onPick(item.dataset.action, item);
    }
    t.setAttribute('aria-expanded', 'false');
    t.addEventListener('click', toggle);
    p.addEventListener('click', pick);
    return p.__uiContextMenu = {
      open: function () { surface.open(null, t); }, close: surface.close,
      destroy: function () { surface.destroy(); t.removeEventListener('click', toggle); p.removeEventListener('click', pick); delete p.__uiContextMenu; }
    };
  };

  /* 日志区：append / clear */
  kit.log = function (root) {
    var el = typeof root === 'string' ? document.querySelector(root) : root;
    if (!el) return null;
    var body = el.querySelector('.ui-log-body');
    if (!body) return null;
    return {
      el: el,
      append: function (text, level) {
        var line = document.createElement('div');
        if (level) line.className = 'ui-log-line--' + level;
        line.textContent = text;
        body.appendChild(line);
        body.scrollTop = body.scrollHeight;
        return line;
      },
      clear: function () { body.textContent = ''; }
    };
  };

  /* ---------------- 13.1 节点壳接口（给业务脚本用的稳定抓手） -------------
     UIKit.nodeShell(el) 把「一个节点的 DOM」包成固定接口，业务脚本不要再
     直接 querySelector('.node-head > div') / '.node-title'：
       shell.actions      右侧操作区（缺就建一个），marker / 状态 / 按钮都塞这里
       shell.addAction(el)           追加操作
       shell.addOverlay(el)          挂浮层（调色板之类），相对整个 head 定位
       shell.titleText()             取节点标题文字
       shell.status(text, state)     写状态点
       shell.head / shell.title      需要精细操作时的原始元素
     同时兼容两套 DOM：新壳 .ui-node-head/.ui-node-title/.ui-node-actions，
     老壳 .node-head + .node-title + 尾部 flex 容器（迁移期两套都要能跑）。
     ------------------------------------------------------------- */
  kit.nodeShell = function (el) {
    if (!el || el.nodeType !== 1) return null;
    if (el.__uiNodeShell) return el.__uiNodeShell;
    var head = el.querySelector('.ui-node-head') || el.querySelector('.node-head');
    if (!head) return null;
    var titleEl = head.querySelector('.ui-node-title') || head.querySelector('.node-title');
    var actions = head.querySelector('.ui-node-actions') || head.querySelector('[data-node-actions]');
    if (!actions) {
      var others = Array.prototype.filter.call(head.children, function (c) {
        return c !== titleEl && c.tagName === 'DIV';
      });
      actions = others.filter(function (c) { return c.querySelector('button'); })[0] || others[0];
      if (!actions) {
        actions = document.createElement('div');
        head.appendChild(actions);
      }
      // 只打数据标记，不加 .ui-node-actions 类：老壳的间距是行内样式写死的，别去改它的版式
      actions.setAttribute('data-node-actions', '1');
    }
    var api = {
      el: el,
      head: head,
      title: titleEl,
      actions: actions,
      isUIKit: el.classList.contains('ui-node'),
      titleText: function () { return (titleEl ? titleEl.textContent : '').replace(/\s+/g, ' ').trim(); },
      addAction: function (child, prepend) {
        if (!child) return child;
        if (prepend) actions.insertBefore(child, actions.firstChild);
        else actions.appendChild(child);
        return child;
      },
      addOverlay: function (child) {
        if (!child) return child;
        head.appendChild(child);
        return child;
      },
      status: function (text, state) {
        var s = el.querySelector('.ui-node-status');
        if (!s) {
          s = document.createElement('span');
          s.innerHTML = '<span class="dot"></span>';
          actions.insertBefore(s, actions.firstChild);
        }
        s.className = 'ui-node-status is-' + (state || 'queued');
        var dot = s.querySelector('.dot');
        if (!dot) { dot = document.createElement('span'); dot.className = 'dot'; s.insertBefore(dot, s.firstChild); }
        while (dot.nextSibling) s.removeChild(dot.nextSibling);
        s.appendChild(document.createTextNode(text || ''));
        return s;
      }
    };
    el.__uiNodeShell = api;
    return api;
  };

  /* ---------------- 13. 画布节点壳 --------------------------------
     UIKit.node({ title, icon, status:{text,state}, actions:[{label,icon,title,onClick,danger}],
                  ports:{in,out}, resize, variant:'media'|'group'|'', body, foot })
     只产出「壳」；节点体由调用方塞进返回元素的 .ui-node-body。
     ------------------------------------------------------------- */
  kit.node = function (o) {
    o = o || {};
    var el = document.createElement('div');
    el.className = 'ui-node' + (o.variant ? ' ui-node--' + o.variant : '');

    var head = document.createElement('div');
    head.className = 'ui-node-head';

    var title = document.createElement('span');
    title.className = 'ui-node-title';
    if (o.icon) {
      var ic = document.createElement('i');
      ic.textContent = o.icon;
      title.appendChild(ic);
    }
    var nameSpan = document.createElement('span');
    nameSpan.textContent = o.title || '节点';
    title.appendChild(nameSpan);
    head.appendChild(title);

    var actions = document.createElement('div');
    actions.className = 'ui-node-actions';
    if (o.status && o.status.text) {
      var st = document.createElement('span');
      st.className = 'ui-node-status is-' + (o.status.state || 'queued');
      var dot = document.createElement('span');
      dot.className = 'dot';
      st.appendChild(dot);
      st.appendChild(document.createTextNode(o.status.text));
      actions.appendChild(st);
    }
    (o.actions || []).forEach(function (a) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'ui-node-act' + (a.danger ? ' is-danger' : '');
      b.title = a.title || a.label || '';
      if (a.title || a.label) b.setAttribute('aria-label', a.title || a.label);
      b.textContent = a.icon || a.label || '';
      if (a.onClick) b.addEventListener('click', function (e) { e.stopPropagation(); a.onClick(e, el); });
      actions.appendChild(b);
    });
    if (actions.childNodes.length) head.appendChild(actions);
    el.appendChild(head);

    var body = document.createElement('div');
    body.className = 'ui-node-body';
    if (o.body) {
      if (typeof o.body === 'string') body.innerHTML = o.body;
      else body.appendChild(o.body);
    }
    el.appendChild(body);

    if (o.foot) {
      var foot = document.createElement('div');
      foot.className = 'ui-node-foot';
      if (typeof o.foot === 'string') foot.innerHTML = o.foot;
      else foot.appendChild(o.foot);
      el.appendChild(foot);
    }

    var ports = o.ports || {};
    ['in', 'out'].forEach(function (k) {
      if (!ports[k]) return;
      var p = document.createElement('div');
      p.className = 'ui-node-port ui-node-port--' + k + (ports[k] === 'connected' ? ' is-connected' : '');
      p.dataset.port = k;
      el.appendChild(p);
    });

    if (o.resize) {
      var rz = document.createElement('div');
      rz.className = 'ui-node-resize';
      rz.dataset.resize = '1';
      el.appendChild(rz);
    }

    el.select = function (on) { el.classList.toggle('is-selected', !!on); };
    el.setStatus = function (text, state) { kit.nodeShell(el).status(text, state); };
    el.shell = kit.nodeShell(el);
    return el;
  };

  /* ---------------- 14. 图标按钮 / 弹出菜单 / 对话气泡 --------------- */
  kit.iconBtn = function (o) {
    o = o || {};
    var cls = 'ui-icon-btn' + (o.size ? ' ui-icon-btn--' + o.size : '')
      + (o.boxed ? ' ui-icon-btn--boxed' : '') + (o.danger ? ' is-danger' : '') + (o.className ? ' ' + o.className : '');
    return '<button type="button" class="' + cls + '"'
      + (o.title ? ' title="' + esc(o.title) + '" aria-label="' + esc(o.title) + '"' : '')
      + (o.disabled ? ' disabled' : '') + '>' + (o.icon || '⋯') + '</button>';
  };

  /* 菜单：items 里 {label, icon, active, danger, disabled, sep, onClick}；
     默认浮在页面上（position:fixed），创建时是隐藏的，open(x,y) / close() 控制。 */
  kit.menu = function (o) {
    o = o || {};
    var el = document.createElement('div');
    el.className = 'ui-menu';
    el.setAttribute('role', 'menu');
    if (o.head) {
      var h = document.createElement('div');
      h.className = 'ui-menu-head';
      h.textContent = o.head;
      el.appendChild(h);
    }
    (o.items || []).forEach(function (item) {
      if (item.sep) {
        var sp = document.createElement('div');
        sp.className = 'ui-menu-sep';
        el.appendChild(sp);
        return;
      }
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'ui-menu-item' + (item.active ? ' is-active' : '') + (item.danger ? ' is-danger' : '');
      b.setAttribute('role', 'menuitem');
      if (item.active) b.setAttribute('aria-checked', 'true');
      if (item.disabled) b.disabled = true;
      if (item.icon) {
        var i = document.createElement('i');
        i.textContent = item.icon;
        b.appendChild(i);
      }
      b.appendChild(document.createTextNode(item.label || ''));
      var chk = document.createElement('span');
      chk.className = 'ui-menu-check';
      chk.textContent = '✓';
      b.appendChild(chk);
      if (item.onClick) b.addEventListener('click', function (e) { e.stopPropagation(); el.close(); item.onClick(e); });
      el.appendChild(b);
    });
    el.hidden = true;
    el.style.position = 'fixed';
    el.style.zIndex = '9999';

    var surface = kit.menuSurface(el, {items: '.ui-menu-item'});
    el.open = function (at, opener) { surface.open(at, opener); return el; };
    el.close = function () { surface.close(); return el; };
    el.destroy = function () { surface.destroy(); el.remove(); };

    return el;
  };

  kit.bubble = function (o) {
    o = o || {};
    var row = '<div class="ui-bubble-row' + (o.me ? ' ui-bubble-row--me' : '') + '">';
    if (o.meta) row += '<span class="ui-bubble-meta">' + esc(o.meta) + '</span>';
    row += '<div class="ui-bubble' + (o.me ? ' ui-bubble--me' : '') + (o.code ? ' ui-bubble--code' : '') + '">'
      + esc(o.text || '') + '</div></div>';
    return row;
  };

  /* ---------------- 15. 分段 / 标签页：键盘可切 --------------------
     UIKit.tabs(el, { onChange })：el = .ui-tabs 或 .ui-seg
     ←→ / ↑↓ 移动并切换、Home/End 跳首尾、Enter/空格 确认；aria-selected + 罗浮 tabindex
     ------------------------------------------------------------- */
  kit.tabs = function (el, o) {
    o = o || {};
    if (!el) return null;
    var items = Array.prototype.slice.call(el.querySelectorAll('.ui-tab, .ui-seg > button'));
    if (!items.length) return null;

    el.setAttribute('role', 'tablist');
    items.forEach(function (b) {
      b.setAttribute('role', 'tab');
      if (b.tagName === 'BUTTON' && !b.type) b.type = 'button';
    });

    function sync() {
      var hasFocusable = false;
      items.forEach(function (b) {
        var on = b.classList.contains('active');
        b.setAttribute('aria-selected', on ? 'true' : 'false');
        b.tabIndex = on ? 0 : -1;
        if (on) hasFocusable = true;
      });
      if (!hasFocusable) items[0].tabIndex = 0;
    }

    function activate(b, focus) {
      items.forEach(function (x) { x.classList.remove('active'); x.setAttribute('aria-selected', 'false'); });
      b.classList.add('active');
      sync();
      if (focus) b.focus();
      if (typeof o.onChange === 'function') o.onChange(b, items.indexOf(b));
    }

    items.forEach(function (b, i) {
      if (b.disabled) return;
      b.addEventListener('click', function () { activate(b, false); });
      b.addEventListener('keydown', function (e) {
        var k = e.key, n = -1;
        if (k === 'ArrowRight' || k === 'ArrowDown') n = (i + 1) % items.length;
        else if (k === 'ArrowLeft' || k === 'ArrowUp') n = (i - 1 + items.length) % items.length;
        else if (k === 'Home') n = 0;
        else if (k === 'End') n = items.length - 1;
        else if (k === ' ' || k === 'Enter') { e.preventDefault(); activate(b, true); return; }
        if (n < 0) return;
        e.preventDefault();
        activate(items[n], true);
      });
    });

    sync();
    el.__kitTabs = { activate: activate, items: items };
    return el;
  };

  /* ---------------- 16. 开关：role=switch + 空格切换 ----------------
     UIKit.switch(el)：el = .ui-switch（里面包一个 checkbox）
     焦点落在壳上（隐藏 input 无法聚焦），aria-checked 与 checked 同步
     ------------------------------------------------------------- */
  kit.switch = function (el, o) {
    o = o || {};
    if (!el) return null;
    var input = el.querySelector('input');
    if (!input) return null;

    el.setAttribute('role', 'switch');
    el.tabIndex = input.disabled ? -1 : 0;
    input.tabIndex = -1;

    function sync() {
      el.setAttribute('aria-checked', input.checked ? 'true' : 'false');
      el.classList.toggle('is-disabled', !!input.disabled);
      el.tabIndex = input.disabled ? -1 : 0;
      if (input.disabled) el.setAttribute('aria-disabled', 'true');
      else el.removeAttribute('aria-disabled');
    }

    function toggle() {
      if (input.disabled) return;
      input.checked = !input.checked;
      input.dispatchEvent(new Event('change', { bubbles: true }));
    }

    el.addEventListener('click', function (e) {
      if (e.target === input) return;      // 点在 input 上会自己走 change
      toggle();
    });
    el.addEventListener('keydown', function (e) {
      if (e.key === ' ' || e.key === 'Enter') { e.preventDefault(); toggle(); }
    });
    input.addEventListener('change', function () {
      sync();
      if (typeof o.onChange === 'function') o.onChange(input.checked);
    });

    sync();
    el.__kitSwitch = { input: input, toggle: toggle, sync: sync };
    return el;
  };

  /* ---------------- 17. 加载态按钮：宽度不变、阻止重复提交 ----------------
     UIKit.busy(btn, true, '生成中') -> 进入 pending；UIKit.busy(btn, false) -> 复原
     ------------------------------------------------------------- */
  kit.busy = function (el, on, label) {
    if (!el) return null;
    if (on) {
      if (!el.hasAttribute("aria-busy")) el.__busyAria = el.getAttribute("aria-label");
      el.setAttribute("aria-busy", "true");
      el.setAttribute("aria-label", label || "处理中");
      el.disabled = true;
      el.classList.add("is-loading");
    } else {
      el.removeAttribute("aria-busy");
      el.disabled = false;
      el.classList.remove("is-loading");
      if (el.__busyAria === null || el.__busyAria === undefined) el.removeAttribute("aria-label");
      else el.setAttribute("aria-label", el.__busyAria);
      el.__busyAria = undefined;
    }
    return el;
  };

  /* ---------------- 18. 文件名中间截断（词条 middle-truncation） ----------
     UIKit.middleName('角色立绘_v3_final_BEN2_output.webp')
       -> <span class="ui-fn-a">角色立绘_v3_final_…</span><span class="ui-fn-b">output.webp</span>
     头段可缩、末尾省略；尾段不缩，保住扩展名（没有扩展名时保住最后 keep 个字）。
     短名字原样返回纯文本，不会出现多余的省略号。
     ------------------------------------------------------------------- */
  kit.middleName = function (text, o) {
    o = o || {};
    var s = String(text == null ? '' : text);
    var keep = o.keep || 10;                 // 尾段最长保留
    var min = o.min || keep + 6;             // 短于这个长度就不截
    if (s.length <= min) return esc(s);

    var dot = s.lastIndexOf('.');
    var ext = (dot > 0 && s.length - dot <= 12) ? s.slice(dot) : '';
    var tail = ext || s.slice(-6);
    if (tail.length * 2 >= s.length) tail = s.slice(-keep);
    var head = s.slice(0, s.length - tail.length);
    if (!head) return esc(s);

    return '<span class="ui-fn-a">' + esc(head) + '</span>'
      + '<span class="ui-fn-b">' + esc(tail) + '</span>';
  };

  /* ---------------- 19. 表格空态 / 加载态（empty-state + skeleton） -------
     UIKit.tableState(tbody, { state: 'rows' | 'loading' | 'empty' })
       第一格数据会存下来，state:'rows' 原样还回去。
     空态要求（词条 empty-state）：说清这里会有什么 + 下一步能做什么。
     ------------------------------------------------------------------- */
  kit.tableState = function (tbody, o) {
    o = o || {};
    if (!tbody) return null;
    var state = o.state || 'rows';

    if (!tbody.__kitRows) tbody.__kitRows = tbody.innerHTML;

    if (state === 'rows') {
      tbody.innerHTML = tbody.__kitRows;
      tbody.removeAttribute('aria-busy');
      tbody.classList.remove('is-empty');
      return tbody;
    }

    var table = tbody.closest('table');
    var cols = o.cols || (table && table.querySelectorAll('thead th').length) || 3;

    if (state === 'loading') {
      var html = '';
      for (var i = 0; i < (o.rows || 3); i++) {
        html += '<tr class="ui-table-sk" aria-hidden="true">';
        for (var c = 0; c < cols; c++) {
          html += '<td><span class="ui-sk" style="width:'
            + (44 + ((i + c) % 3) * 16) + '%"></span></td>';
        }
        html += '</tr>';
      }
      tbody.innerHTML = html;
      tbody.setAttribute('aria-busy', 'true');
      tbody.classList.remove('is-empty');
      return tbody;
    }

    tbody.innerHTML = '<tr class="ui-table-empty"><td colspan="' + cols + '">'
      + '<div class="ui-table-empty-box">'
      + '<span class="ui-table-empty-icon" aria-hidden="true"></span>'
      + '<div class="ui-table-empty-title">' + esc(o.title || '这里还没有任务') + '</div>'
      + '<div class="ui-table-empty-hint">'
      + esc(o.hint || '跑一次抠图或扩图，完成后会在这里列出耗时和状态。')
      + '</div>'
      + (o.action || '')
      + '</div></td></tr>';
    tbody.setAttribute('aria-busy', 'false');
    tbody.classList.add('is-empty');
    return tbody;
  };

  /* ---------------- 20. 图标过渡（spring + directional-motion） -----------
     UIKit.swapIcon(btn, '<svg …>')  旧图标缩退 → 新图标转进来（各自 ±90°）
     只动画图标本身，按钮宽度不动，避免整排按钮跟着抖。
     ------------------------------------------------------------------- */
  kit.swapIcon = function (host, nextHtml, o) {
    o = o || {};
    if (!host) return null;
    var dur = o.duration || 130;
    var ico = null;
    for (var i = 0; i < host.children.length; i++) {
      if (host.children[i].classList && host.children[i].classList.contains('ui-ico')) {
        ico = host.children[i];
        break;
      }
    }
    if (!ico) {
      ico = document.createElement('span');
      ico.className = 'ui-ico' + (o.large ? ' ui-ico--lg' : '');
      ico.innerHTML = nextHtml || '';
      host.insertBefore(ico, host.firstChild);
      return ico;
    }
    if (ico.__swapping) {          // 动画还在跑：记下最新目标，跑完接着换，不丢状态
      ico.__pending = nextHtml;
      return ico;
    }
    ico.__swapping = true;

    function apply(html) {
      ico.innerHTML = html || '';
      ico.classList.remove('is-out');
      ico.classList.add('is-in');
      void ico.offsetWidth;        // 强制回流，让下面这一帧有起点
      ico.classList.remove('is-in');
    }

    function run(html) {
      ico.classList.add('is-out');
      setTimeout(function () {
        apply(html);
        if (ico.__pending !== undefined && ico.__pending !== html) {
          var nx = ico.__pending;
          ico.__pending = undefined;
          run(nx);
          return;
        }
        ico.__pending = undefined;
        ico.__swapping = false;
      }, dur);
    }

    run(nextHtml);
    return ico;
  };

  /* 图标在两套之间切换：UIKit.iconToggle(btn, { onHtml, offHtml, on }) */
  kit.iconToggle = function (btn, o) {
    o = o || {};
    if (!btn) return null;
    var on = !!o.on;
    function paint(html, animate) {
      if (animate) kit.swapIcon(btn, html);
      else {
        var ico = btn.querySelector('.ui-ico');
        if (ico) ico.innerHTML = html;
        else kit.swapIcon(btn, html);
      }
      btn.classList.toggle('is-on', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    }
    paint(on ? o.onHtml : o.offHtml, false);
    var api = {
      get on() { return on; },
      set: function (v, animate) {
        on = !!v;
        paint(on ? o.onHtml : o.offHtml, animate !== false);
        if (typeof o.onChange === 'function') o.onChange(on);
        return api;
      }
    };
    btn.addEventListener('click', function () { api.set(!on); });
    return api;
  };

  /* 文案两态但盒子不动：UIKit.swapLabel(el, '收藏', '已收藏')
     两个标签叠在同一个网格格里，宽度取最宽的那个，切换只改可见性。 */
  kit.swapLabel = function (el, a, b) {
    if (!el) return null;
    el.classList.add('ui-swap-label');
    el.innerHTML = '<span>' + esc(a) + '</span><span>' + esc(b) + '</span>';
    var kids = el.children;
    var api = {
      set: function (on) {
        kids[0].hidden = !!on;
        kids[1].hidden = !on;
        return api;
      },
      get on() { return kids[0].hidden === true; }
    };
    api.set(false);
    return api;
  };

  /* ---------------- 21. 两段式确认（approval-gate） ----------------------
     UIKit.twoStep(btn, { label: '确认', timeout: 3000, onConfirm })
       第一次点：按钮进入待确认态（变红 + 倒计时条），不执行任何事
       第二次点：执行 onConfirm；3 秒不动或按 Esc：自动取消
     轻量、可逆、不打断上下文——这类操作不该弹窗。
     ------------------------------------------------------------------- */
  kit.twoStep = function (btn, o) {
    o = o || {};
    if (!btn) return null;
    var armed = false, timer = null;
    var original = btn.innerHTML;
    var ms = o.timeout || 3000;
    /* 进场就把盒子尺寸记下来：arm / 复原全程按这个尺寸钉死，
       文案换了、图标换了都不许改宽高，避免整排按钮错位。 */
    var box = null;

    function measure() {
      if (o.lockSize === false) return;
      box = { w: btn.offsetWidth, h: btn.offsetHeight };
    }

    function applyBox() {
      if (!box) return;
      btn.style.width = box.w + 'px';
      btn.style.height = box.h + 'px';
      btn.style.paddingLeft = '0';
      btn.style.paddingRight = '0';
      btn.style.overflow = 'hidden';
      btn.style.flex = '0 0 auto';
      btn.style.whiteSpace = 'nowrap';
    }

    function clearBox() {
      btn.style.width = '';
      btn.style.height = '';
      btn.style.paddingLeft = '';
      btn.style.paddingRight = '';
      btn.style.overflow = '';
      btn.style.flex = '';
      btn.style.whiteSpace = '';
    }

    function reset() {
      armed = false;
      clearTimeout(timer);
      btn.classList.remove('is-armed');
      btn.innerHTML = original;
      clearBox();
      btn.removeAttribute('aria-live');
      if (btn.__kitTitle !== undefined) {
        if (btn.__kitTitle === null) btn.removeAttribute('title');
        else btn.setAttribute('title', btn.__kitTitle);
        btn.__kitTitle = undefined;
      }
      if (typeof o.onCancel === 'function') o.onCancel(btn);
    }

    function arm() {
      armed = true;
      if (!box) measure();
      applyBox();
      btn.style.setProperty('--ui-armed-ms', ms + 'ms');
      if (btn.__kitTitle === undefined) btn.__kitTitle = btn.getAttribute('title');
      var ico = btn.querySelector('.ui-ico');
      btn.classList.add('is-armed');
      btn.innerHTML = (ico ? ico.outerHTML : '') + (o.label || '确认');
      btn.setAttribute('aria-live', 'polite');
      btn.setAttribute('title', o.hint || '再点一次确认，' + Math.round(ms / 1000) + ' 秒后自动取消');
      timer = setTimeout(reset, ms);
    }

    if (o.lockSize !== false) {
      measure();
    }

    btn.addEventListener('click', function (e) {
      if (btn.disabled || btn.getAttribute('aria-disabled') === 'true') return;
      if (!armed) {
        e.preventDefault();
        arm();
        return;
      }
      e.preventDefault();
      reset();
      if (typeof o.onConfirm === 'function') o.onConfirm(btn);
    });
    btn.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && armed) { e.stopPropagation(); reset(); }
    });
    btn.addEventListener('blur', function () { if (armed) reset(); });

    return { reset: reset, isArmed: function () { return armed; } };
  };

  window.UIKit = kit;

  /* ---------------- 25. 内容卡：单选 / 多选状态 -------------------------
     UIKit.cardGroup(root, { multi:false, onChange(sel, card, on) })
       点卡片切换选中；单选自动互斥；多选可叠加。
       Enter / Space 也能切，方向键在卡间移动焦点。
     状态全部走 aria-selected，样式只换 transform / inset 阴影 / 角标，
     不改 border-width 与 padding，所以选中前后卡片宽高一致。
     ------------------------------------------------------------------- */
  kit.selectCard = function (card, on) {
    if (!card) return null;
    card.setAttribute('aria-selected', on ? 'true' : 'false');
    return card;
  };

  kit.cardGroup = function (root, o) {
    o = o || {};
    if (!root) return null;
    var cards = [].slice.call(root.querySelectorAll('.ui-media-card'));
    var multi = !!o.multi;

    if (root.getAttribute('role') === null) root.setAttribute('role', 'listbox');
    if (multi) {
      root.classList.add('is-multi');
      root.setAttribute('aria-multiselectable', 'true');
    }

    cards.forEach(function (card) {
      card.setAttribute('role', 'option');
      if (!card.hasAttribute('aria-selected')) card.setAttribute('aria-selected', 'false');
      if (card.getAttribute('aria-disabled') === 'true') {
        card.tabIndex = -1;
        card.setAttribute('aria-disabled', 'true');
      } else if (!card.hasAttribute('tabindex')) {
        card.tabIndex = 0;
      }
    });

    function selected() {
      return cards.filter(function (c) { return c.getAttribute('aria-selected') === 'true'; });
    }

    function pick(card) {
      if (!card || card.getAttribute('aria-disabled') === 'true') return;
      var on = card.getAttribute('aria-selected') !== 'true';
      if (!multi && on) {
        cards.forEach(function (c) { if (c !== card) c.setAttribute('aria-selected', 'false'); });
      }
      card.setAttribute('aria-selected', on ? 'true' : 'false');
      if (typeof o.onChange === 'function') o.onChange(selected(), card, on);
    }

    cards.forEach(function (card, i) {
      card.addEventListener('click', function (e) {
        /* 浮层里的下载 / 改封面 这类按钮不该顺手切换选中 */
        if (e.target.closest('.ui-media-card-actions')) return;
        pick(card);
      });
      card.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ' || e.key === 'Spacebar') {
          e.preventDefault();
          pick(card);
        } else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          e.preventDefault();
          var next = cards[i + (e.key === 'ArrowRight' ? 1 : -1)];
          if (next) next.focus();
        }
      });
    });

    return {
      selected: selected,
      pick: pick,
      set: function (list) {
        cards.forEach(function (c) {
          c.setAttribute('aria-selected', list && list.indexOf(c) >= 0 ? 'true' : 'false');
        });
        return selected();
      }
    };
  };

  window.UIKit = kit;
})();
