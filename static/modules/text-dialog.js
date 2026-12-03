/* Shared single-field dialog: exact input, cancellation and focus semantics. */
(function () {
function ask(o, classes = {}) {
  o = o || {};
  return new Promise(function (resolve) {
    var opener = document.activeElement;
    var dlg = document.createElement('dialog');
    dlg.className = classes.dialog || 'ui-modal';

    var card = document.createElement('div');
    card.className = classes.card || 'ui-modal-card';

    var head = document.createElement('div');
    head.className = classes.head || 'ui-modal-head';
    head.textContent = o.title || '请输入';

    var body = document.createElement('div');
    body.className = classes.body || 'ui-modal-body';
    var input = document.createElement('input');
    input.className = classes.input || 'ui-input';
    input.type = 'text';
    input.style.width = '100%';
    input.value = (o.value == null) ? '' : String(o.value);
    if (o.placeholder) input.placeholder = o.placeholder;
    if (o.maxlength != null) input.maxLength = o.maxlength;
    body.appendChild(input);

    var foot = document.createElement('div');
    foot.className = classes.foot || 'ui-modal-foot';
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
    function close(v) {
      if (settled) return;
      settled = true;
      try { dlg.close(); } catch (e) {}
      if (dlg.parentNode) dlg.parentNode.removeChild(dlg);
      if (opener && typeof opener.focus === 'function') { try { opener.focus(); } catch (e) {} }
      resolve(v);
    }

    cancel.addEventListener('click', function () { close(null); });
    ok.addEventListener('click', function () { close(input.value); });
    dlg.addEventListener('cancel', function (e) { e.preventDefault(); close(null); });
    dlg.addEventListener('click', function (e) { if (e.target === dlg) close(null); });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); close(input.value); }
      else if (e.key === 'Escape') { e.preventDefault(); close(null); }
    });

    dlg.showModal();
    input.focus();
    try { input.select(); } catch (e) {}
  });
}
window.StudioTextDialog = {ask};
})();
