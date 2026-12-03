/* 人设库外嵌入口：别的界面要「选角色 / 组队」时不用各写一套，
   直接调 PersonaLibraryEmbed.open()，拿到用户选中的角色和小队。
   用法：
     const picked = await PersonaLibraryEmbed.open({ title: '选个角色来写提示词' });
     if (picked) { picked.persona.id … picked.party … } */
(function (root) {
  'use strict';

  const STYLE_ID = 'plib-embed-style';
  let recentDetail;
  const CSS = `
  .plib-scrim { position: fixed; inset: 0; z-index: 9200; display: grid; place-items: center;
    background: rgba(6, 9, 14, .62); backdrop-filter: blur(6px); }
  /* 不留标题栏：整块都给人设库，库自己那行标签/搜索已经在最上面了 */
  .plib-modal { position: relative; width: min(2400px, calc(100vw - 56px)); height: min(1600px, calc(100vh - 44px));
    display: grid; grid-template-rows: minmax(0, 1fr); overflow: hidden; border-radius: 18px;
    background: var(--ui-bg, #0d1117); border: 1px solid var(--ui-line, rgba(127,127,127,.25));
    box-shadow: 0 40px 90px rgba(0, 0, 0, .55); outline: none; }
  .plib-scrim--detail .plib-modal { width: min(2400px, calc(100vw - 24px)); height: min(1440px, calc(100vh - 24px)); }
  .plib-scrim[hidden] { display: none; }
  /* 关闭键浮在库右上角的空白处，不占内容高度，也不压住库里的「新建」 */
  .plib-x { position: absolute; top: 7px; right: 9px; z-index: 2; width: 30px; height: 30px;
    border: 1px solid var(--ui-line, rgba(127,127,127,.32)); border-radius: 50%;
    background: rgba(18, 22, 30, .55); color: var(--ui-muted, #8a8f98); font-size: 13px; line-height: 1;
    cursor: pointer; backdrop-filter: blur(6px); }
  .plib-x:hover { background: rgba(127,127,127,.3); color: var(--ui-text, #e6e8eb); }
  .plib-x:focus-visible { outline: 2px solid var(--ui-accent, #00f0ff); outline-offset: 1px; }
  .plib-scrim--detail .plib-x { display: none; }
  .plib-modal iframe { width: 100%; height: 100%; border: 0; background: var(--ui-bg, #0d1117); }
  `;

  function ensureStyle() {
    if (document.getElementById(STYLE_ID)) return;
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  /** 打开人设库；mode='pick' 时点「选这个角色」回传 persona+party，「设为对话用」回传 party，关掉返回 null */
  function open(options) {
    const opts = options || {};
    ensureStyle();
    return new Promise(resolve => {
      const cached = opts.personaId && recentDetail?.personaId === opts.personaId ? recentDetail.scrim : null;
      const scrim = cached || document.createElement('div');
      if (!cached) {
        scrim.className = 'plib-scrim';
        scrim.classList.toggle('plib-scrim--detail', Boolean(opts.personaId));
        scrim.innerHTML = '<div class="plib-modal" role="dialog" aria-label="人设库" tabindex="-1">'
          + '<button type="button" class="plib-x" aria-label="关闭" title="关闭（Esc）">✕</button>'
          + '<iframe title="人设库"></iframe></div>';
        const params = opts.personaId
          ? new URLSearchParams({ embed: '1', persona: opts.personaId, tab: 'prompt' })
          : new URLSearchParams({ embed: '1', mode: 'pick' });
        scrim.querySelector('iframe').src = '/static/app/skill-library.html?v=20261202persona2&' + params;
      }
      if (opts.personaId && !cached) {
        recentDetail?.scrim.remove();
        recentDetail = { personaId: opts.personaId, scrim };
      }
      const frame = scrim.querySelector('iframe');
      const previousFocus = document.activeElement;

      let done = false;
      const finish = value => {
        if (done) return;
        done = true;
        window.removeEventListener('message', onMessage);
        document.removeEventListener('keydown', onKey, true);
        if (recentDetail?.scrim === scrim) scrim.hidden = true;
        else scrim.remove();
        previousFocus?.focus();
        resolve(value || null);
      };
      const onMessage = event => {
        if (event.source !== frame.contentWindow || event.origin !== location.origin) return;
        const data = event.data || {};
        if (opts.personaId && data.type === 'persona-library:close-detail') finish(null);
        // pick＝选角色并带上当前小队；party＝只把小队设为对话用，角色不动
        if (!opts.personaId && (data.type === 'persona-library:pick' || data.type === 'persona-library:party')) finish(data);
      };
      const onKey = event => { if (event.key === 'Escape') { event.stopPropagation(); finish(null); } };

      scrim.querySelector('.plib-x').onclick = () => finish(null);
      scrim.onclick = event => { if (event.target === scrim) finish(null); };
      window.addEventListener('message', onMessage);
      document.addEventListener('keydown', onKey, true);
      if (!cached) document.body.appendChild(scrim);
      scrim.hidden = false;
      scrim.querySelector('.plib-modal').focus({ preventScroll: true });
    });
  }

  root.PersonaLibraryEmbed = { open: open };
})(window);
