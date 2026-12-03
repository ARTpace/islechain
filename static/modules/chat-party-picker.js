/* 输入栏左下角「协作」：这里只留队伍状态 + 一个入口。
   选人、编队、改模型 / 技能 / 提示词的界面整体复用整个人设库
   （PersonaLibraryEmbed → skill-library.html?embed=1&mode=pick），
   以前这里自己画了一套小队栏、角色卡和右侧设定，两边越改越不像，现在只留一份。
   留在本模块的才是运行时：当前角色、当前小队、成员顺序和名字头像查询。 */
(function (root) {
  'use strict';
  const state = {
    persona: '', party: '', personae: [], parties: [], loaded: false,
    team: { id: '', name: '', captain: '', members: [] },
  };
  const STORE_PERSONA = 'islechain.chat.persona';
  const STORE_PARTY = 'islechain.chat.party';
  const MAX_MEMBERS = 6;

  function idOf(item) { return (item && (item.id || item.name)) || ''; }
  function readStore(key) { try { return localStorage.getItem(key) || ''; } catch (e) { return ''; } }
  function writeStore(key, value) { try { localStorage.setItem(key, value || ''); } catch (e) { /* 隐私模式下不持久化 */ } }
  function headersOf(headers) { return typeof headers === 'function' ? headers() : (headers || {}); }

  function row(id) { return state.personae.find(item => idOf(item) === id) || null; }
  function personaName(id) { const item = row(id); return item ? (item.name || item.displayName || id) : ''; }
  function partyOf(id) { return state.parties.find(item => item.id === id) || null; }

  function esc(value) {
    return String(value == null ? '' : value).replace(/[&<>"']/g, ch => (
      { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
    ));
  }
  function hue(value) {
    let hash = 0;
    const text = String(value || '');
    for (let i = 0; i < text.length; i++) hash = (hash * 47 + text.charCodeAt(i) * 13 + 17) % 360;
    return hash;
  }

  /* 小圆头像：立绘头身图 → 缩略图 → 代码画的像素头 → 首字兜底，四层总有一样能用 */
  function faceHtml(id) {
    const item = row(id);
    if (!item) return '';
    const name = item.name || item.displayName || id;
    const letter = String(name || '?').trim()[0] || '?';
    const src = item.head || item.thumbnail || item.avatar || '';
    if (src) {
      // 图和首字都带上：图挂了就直接退回首字，别在按钮里留个破图标
      return '<span class="chip-av has-img" data-letter="' + esc(letter) + '" style="--h:' + hue(id) + '">'
        + '<img src="' + esc(src) + '" alt="" loading="lazy"></span>';
    }
    const pixel = item.look && root.PersonaLook?.avatar(item.look);
    if (pixel) return '<span class="chip-av is-pixel">' + pixel + '</span>';
    return '<span class="chip-av is-letter" style="--h:' + hue(id) + '">' + esc(letter) + '</span>';
  }

  /* 单人一枚头像；小队最多露两张，更多人靠右边的数字角标说清楚 */
  function facesHtml(party) {
    if (party) return (party.members || []).slice(0, 2).map(faceHtml).filter(Boolean).join('');
    return state.persona ? faceHtml(state.persona) : '';
  }

  /* 人设库回传的小队可能只有 id 没有成员：没有成员就当单人对答，别把空队挂到对话上 */
  function teamOf(party) {
    const members = ((party && party.members) || []).map(String).filter(Boolean).slice(0, MAX_MEMBERS);
    if (!members.length) return { id: '', name: '', captain: '', members: [] };
    return { id: String(party.id || ''), name: party.name || '', captain: party.captain || '', members: members };
  }

  function paint(ui) {
    const party = partyOf(state.party);
    if (ui.btn) {
      const people = party ? (party.members || []).length : 0;
      const label = party ? (party.name || '小队') : (state.persona ? (personaName(state.persona) || '已选角色') : '单人对答');
      // 结构只建一次：每次重刷 innerHTML 会掐掉动效，字也会闪
      let who = ui.btn.querySelector('.who');
      let lbl = ui.btn.querySelector('.lbl');
      let cnt = ui.btn.querySelector('.cnt');
      if (!who || !lbl || !cnt) {
        ui.btn.innerHTML = '<span class="who"><span class="dot"></span></span><span class="lbl"></span><i class="cnt" hidden></i>';
        who = ui.btn.querySelector('.who');
        lbl = ui.btn.querySelector('.lbl');
        cnt = ui.btn.querySelector('.cnt');
      }
      // 选了谁就把谁的头像摆前面，没选还是那个小圆点
      const whoHtml = facesHtml(party) || '<span class="dot"></span>';
      if (who.innerHTML !== whoHtml) {
        who.innerHTML = whoHtml;
        // 头像图挂了就退回这个角色的首字，别留破图
        if (typeof who.querySelectorAll === 'function') {
          who.querySelectorAll('img').forEach(img => {
            img.addEventListener('error', () => {
              const box = img.parentNode;
              if (!box) return;
              box.classList.remove('has-img');
              box.classList.add('is-letter');
              box.textContent = box.dataset.letter || '?';
            }, { once: true });
          });
        }
      }
      if (cnt) {
        cnt.hidden = !people;
        cnt.textContent = people ? String(people) : '';
      }
      if (lbl.textContent !== label) {
        lbl.textContent = label;
        // 换人 / 换队那一下轻弹一下，不然只是把字换掉，看不出发生了什么；
        // 首次渲染是页面加载，不弹，免得一进页面就晃
        if (ui.painted) {
          ui.btn.classList.remove('is-fresh');
          void ui.btn.offsetWidth;
          ui.btn.classList.add('is-fresh');
          clearTimeout(ui.freshTimer);
          ui.freshTimer = setTimeout(() => ui.btn.classList.remove('is-fresh'), 620);
        }
      }
      ui.painted = true;
      ui.btn.classList.toggle('is-on', !!(party || state.persona));
      ui.btn.title = party
        ? '当前小队：' + label + (people ? '（' + people + ' 人）' : '')
        : (state.persona ? '当前角色：' + label : '点这里选人、编队、改设定');
    }
    root.chatActivePersonaId = state.persona;
    root.ChatPartyRun?.setParty(state.party, party ? party.name : '');
    if (typeof ui.onChange === 'function') ui.onChange({ persona: state.persona, party: state.party });
  }

  function choose(ui, patch) {
    Object.assign(state, patch);
    writeStore(STORE_PERSONA, state.persona);
    writeStore(STORE_PARTY, state.party);
    paint(ui);
  }

  async function load(headers, force) {
    if (state.loaded && !force) return state.personae;
    try {
      const h = headersOf(headers);
      const [personaRes, partyRes] = await Promise.all([
        fetch('/api/packs/personas', { headers: h }),
        fetch('/api/packs/parties', { headers: h }),
      ]);
      if (personaRes.ok) state.personae = ((await personaRes.json()).personas || []).filter(item => item && !item.hidden);
      if (partyRes.ok) state.parties = (await partyRes.json()).parties || [];
      // 刚在库里设好的小队可能还没进列表，别让按钮掉回角色名
      if (state.team.id && !partyOf(state.team.id)) state.parties.push(state.team);
      state.loaded = true;
    } catch (e) { /* 离线时保留上一次的列表，按钮退回 id */ }
    return state.personae;
  }

  /* 库里选的：{ type:'persona-library:pick', persona:{id,name,category}, party:{id,name,captain,members} } */
  function applyPick(ui, picked) {
    const personaId = idOf(picked.persona);
    const team = teamOf(picked.party);
    // 从队伍退回单人等于换一次对话对象，先让页面判断要不要收尾当前这轮
    const guard = typeof ui.beforeSoloSelect === 'function' ? ui.beforeSoloSelect : root.chatBeforeSoloSelect;
    if (!team.id && typeof guard === 'function' && guard(personaId) === false) return;
    // 先把名字挂进列表，按钮文案不用等接口回来才对齐
    if (personaId && !row(personaId) && picked.persona) state.personae.push(picked.persona);
    if (team.id && !partyOf(team.id)) state.parties.push(team);
    state.team = team;
    choose(ui, { persona: personaId, party: team.id });
    // 库里可能顺手改了成员或设定，重新拉一遍让按钮、头像、名字都对得上
    load(ui.headers, true).then(() => paint(ui));
  }

  async function open(ui) {
    const embed = root.PersonaLibraryEmbed;
    if (!embed || typeof embed.open !== 'function') return;
    await load(ui.headers);
    ui.btn?.setAttribute('aria-expanded', 'true');
    let picked = null;
    try {
      picked = await embed.open({ title: '选角色 / 组队' });
    } catch (error) {
      picked = null;
    } finally {
      ui.btn?.setAttribute('aria-expanded', 'false');
    }
    if (picked && picked.type === 'persona-library:pick') applyPick(ui, picked);
    // 「设为对话用」只换队伍，角色保持当前这个
    else if (picked && picked.type === 'persona-library:party') applyPick(ui, { persona: { id: state.persona }, party: picked.party });
    else paint(ui);
  }

  function mount(options) {
    const ui = Object.assign({}, options);
    state.persona = readStore(STORE_PERSONA);
    state.party = readStore(STORE_PARTY);
    root.chatActivePersonaId = state.persona;
    if (typeof root.chatHeaders !== 'function') {
      root.chatHeaders = () => headersOf(options.headers);
    }
    root.chatPersonaSelect = function (id) { choose(ui, { persona: String(id || '') }); };
    ui.btn?.addEventListener('click', () => { open(ui); });
    const ready = load(options.headers).then(() => paint(ui));
    paint(ui);
    // #wb 直接开人设库：方便截图验收，不影响正常点击
    if ((root.location.hash || '') === '#wb') setTimeout(() => open(ui), 300);
    root.chatSyncPartyFromConversation = async function (conv) {
      const lastUser = (conv?.messages || []).findLast(item => item.role === 'user');
      const bound = lastUser && lastUser.mode !== 'party' ? '' : (conv?.party_id || '');
      if (!bound) {
        const persona = conv?.persona_id || '';
        if (state.party || state.persona !== persona) choose(ui, { party: '', persona });
        return;
      }
      if (bound === state.party) return;
      if (!state.loaded) await load(options.headers);
      if (!state.parties.some(item => item.id === bound)) {
        state.parties.push({ id: bound, name: conv.party_name || '已绑定小队', members: [] });
      }
      choose(ui, { party: bound });
    };
    return {
      state: state,
      ready: ready,
      paint: () => paint(ui),
      reload: () => load(options.headers, true).then(() => paint(ui)),
    };
  }

  root.ChatPartyPicker = {
    mount: mount,
    state: state,
    nameOf: personaName,
    occupationOf(id) { const item = row(id); return item ? (item.occupation || '') : ''; },
    avatarOf(id, cls, item = row(id)) {
      if (!item) return '';
      if ((item.avatar_style || item.avatarStyle) === 'portrait' && item.head) {
        const thumb = String(item.head).replace(/[&<>"']/g, ch => (
          { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]
        ));
        return '<span class="' + cls + ' has-img"><img src="' + thumb + '" alt="" loading="lazy"></span>';
      }
      const pixel = item.look && root.PersonaLook?.avatar(item.look);
      return pixel ? '<span class="' + cls + '">' + pixel + '</span>' : '';
    },
  };
})(window);
