// 对话页「协作」入口的纯逻辑测试：界面在 persona-library-embed 里，
// 这个模块只负责把库里回传的选择接成队伍状态，不需要浏览器与服务。
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

function makeBtn() {
  const nodes = {
    '.lbl': { textContent: '' },
    '.cnt': { textContent: '', hidden: true },
    '.who': { innerHTML: '<span class="dot"></span>' },
  };
  const classes = new Set();
  const btn = {
    innerHTML: '', title: '', dataset: {}, attrs: {},
    classList: {
      toggle(cls, on) { if (on) classes.add(cls); else classes.delete(cls); },
      add(cls) { classes.add(cls); },
      remove(cls) { classes.delete(cls); },
      contains(cls) { return classes.has(cls); },
    },
    querySelector: sel => nodes[sel] || null,
    addEventListener(type, fn) { btn.click = fn; },
    setAttribute(key, value) { btn.attrs[key] = value; },
  };
  Object.defineProperty(btn, 'lbl', { get: () => nodes['.lbl'].textContent });
  Object.defineProperty(btn, 'count', { get: () => nodes['.cnt'] });
  Object.defineProperty(btn, 'who', { get: () => nodes['.who'] });
  return btn;
}

// 一次点击 = 挂载按钮 → 人设库回传 → 状态落库，逐步确认
(async () => {
  const calls = [];
  const store = {};
  let pick = null;
  let guardAnswer = true;

  const window = {
    location: { hash: '' },
    // vm 的沙箱里没有计时器，浏览器里是现成的
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    clearTimeout: id => clearTimeout(id),    localStorage: {
      getItem: key => (key in store ? store[key] : null),
      setItem: (key, value) => { store[key] = String(value); },
    },
    fetch: async url => ({
      ok: true,
      json: async () => (url.includes('/parties')
        ? { parties: [{ id: 't1', name: '三人队', captain: 'p1', members: ['p1', 'p2'] }] }
        : { personas: [{ id: 'p1', name: '阿尔法', look: { preset: 'pixel' } }, { id: 'p2', name: '贝塔' }] }),
    }),
    PersonaLibraryEmbed: { open: async () => pick },
    ChatPartyRun: { setParty: (id, name) => calls.push([id, name]) },
    PersonaLook: { avatar: () => '<svg></svg>' },
  };
  // 浏览器里 window 就是全局对象，vm 里手动补上这一层
  window.window = window;
  vm.runInNewContext(fs.readFileSync('static/modules/chat-party-picker.js', 'utf8'), window);
  const chatPicker = window.ChatPartyPicker;

  const btn = makeBtn();
  const mounted = chatPicker.mount({
    btn,
    headers: () => ({}),
    beforeSoloSelect: () => guardAnswer,
    onChange: info => calls.push(['onChange', info.persona, info.party]),
  });
  const click = async () => {
    btn.click();
    await new Promise(resolve => setTimeout(resolve, 20));
  };

  await mounted.ready;
  assert.equal(btn.lbl, '单人对答', '没选人时按钮显示单人对答');
  assert.equal(window.chatActivePersonaId, '', '没选人时不给对话注入角色');

  // 库里点「选这个角色」：角色和小队一起回来
  pick = { type: 'persona-library:pick', persona: { id: 'p2', name: '贝塔' }, party: { id: 't1', name: '三人队', captain: 'p1', members: ['p1', 'p2'] } };
  await click();
  assert.equal(mounted.state.persona, 'p2');
  assert.equal(mounted.state.party, 't1');
  assert.equal(JSON.stringify(mounted.state.team.members), '["p1","p2"]', '成员顺序原样保留，队长不动');
  assert.equal(store['islechain.chat.party'], 't1', '小队要写进本地存储，刷新后还在');
  assert.ok(calls.some(item => item[0] === 't1' && item[1] === '三人队'), '跑图模块要拿到小队和名字');
  assert.equal(btn.lbl, '三人队', '按钮换成小队名');
  assert.equal(btn.count.hidden, false, '队伍模式要露出人数角标');
  assert.equal(btn.count.textContent, '2');
  assert.equal((btn.who.innerHTML.match(/chip-av/g) || []).length, 2, '两名队员各露一枚小头像');
  assert.ok(btn.classList.contains('is-fresh'), '换队那一下要有轻弹动效');
  assert.equal(btn.attrs['aria-expanded'], 'false', '关掉弹窗后 aria-expanded 归位');

  // 库里点「设为对话用的小队」：只换队伍，角色不动
  pick = { type: 'persona-library:party', party: { id: 't9', name: '外勤组', members: ['p1'] } };
  await click();
  assert.equal(mounted.state.party, 't9');
  assert.equal(mounted.state.persona, 'p2', '设队不该顺手把人换掉');
  assert.equal(btn.lbl, '外勤组');

  // 空成员的队伍＝单人对答；页面说不能切时保持原样
  guardAnswer = false;
  pick = { type: 'persona-library:pick', persona: { id: 'p1', name: '阿尔法' }, party: { id: 't9', name: '外勤组', members: [] } };
  await click();
  assert.equal(mounted.state.party, 't9', '被页面拦下时小队不动');
  assert.equal(mounted.state.persona, 'p2', '被页面拦下时角色不动');

  // 关掉弹窗（null 回传）不改状态
  pick = null;
  await click();
  assert.equal(mounted.state.party, 't9');
  assert.equal(mounted.state.persona, 'p2');

  // 允许之后退回单人
  guardAnswer = true;
  pick = { type: 'persona-library:pick', persona: { id: 'p1', name: '阿尔法' }, party: { id: '', members: [] } };
  await click();
  assert.equal(mounted.state.party, '', '退成单人时小队清空');
  assert.equal(mounted.state.persona, 'p1');
  assert.equal(store['islechain.chat.party'], '', '本地存储同步清空');
  assert.equal(btn.lbl, '阿尔法', '按钮换成角色名');
  assert.equal(btn.count.hidden, true, '单人模式收掉人数角标');
  assert.ok(btn.who.innerHTML.includes('svg'), '单人时露出这个角色的像素头像');

  // 名字与头像查询：跑图卡片按 id 回填
  assert.equal(chatPicker.nameOf('p1'), '阿尔法');
  assert.equal(chatPicker.nameOf('没有的角色'), '');
  assert.ok(chatPicker.avatarOf('p1', 'col-av').includes('svg'), '像素形象走 PersonaLook');
  assert.equal(chatPicker.avatarOf('没有的角色', 'col-av'), '');

  // 会话回填：绑过小队就跟着切过去，单人会话清掉队伍
  await window.chatSyncPartyFromConversation({ party_id: 't1', party_name: '三人队' });
  assert.equal(mounted.state.party, 't1');
  await window.chatSyncPartyFromConversation({ persona_id: 'p2', messages: [{ role: 'user', mode: 'chat' }] });
  assert.equal(mounted.state.party, '', '单人会话不该继续带着上一支队伍');
  assert.equal(mounted.state.persona, 'p2');

  console.log('chat-party-picker ok');
})().catch(error => { console.error(error); process.exitCode = 1; });
