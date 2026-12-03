const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const vm = require('node:vm');

class Element {
  constructor() {
    this.children = [];
    this.nodes = new Map();
    this.isConnected = true;
    this.style = {};
    this.value = '';
  }
  querySelector(name) {
    if (!this.nodes.has(name)) this.nodes.set(name, new Element());
    return this.nodes.get(name);
  }
  closest(name) { return this.querySelector(name); }
  append(node) {
    node.parent = this;
    this.children.push(node);
    node.isConnected = true;
  }
  remove() {
    if (this.parent) this.parent.children.splice(this.parent.children.indexOf(this), 1);
    this.isConnected = false;
  }
}

async function scenario() {
  const page = readFileSync('static/app/skill-library.html', 'utf8');
  const start = page.indexOf('function renderRoleSchedules(');
  const end = page.indexOf('\nfunction openRoleProfile(', start);
  assert.ok(start > 0 && end > start);

  const tab = new Element();
  const form = tab.querySelector('form');
  const fields = Object.fromEntries(['trigger', 'cron', 'task'].map(name => [name, new Element()]));
  form.elements = {namedItem: name => fields[name]};
  const items = [];
  const mutations = [];
  let poll, stopped;
  let confirmed = false;
  const scope = vm.createContext({
    document: {createElement: () => new Element()},
    UIKit: {confirm: async () => confirmed},
    PageLifecycle: {poll(callback) { poll = callback; return () => { stopped = true; }; }},
    async api(url, method = 'GET', body) {
      if (method === 'GET') return {items: items.map(item => ({...item}))};
      mutations.push({url, method, body: body && JSON.parse(JSON.stringify(body))});
      if (method === 'POST') items.push({...body, id: String(items.length + 1), enabled: true, status: 'pending'});
      if (method === 'PATCH') items[0].enabled = body.enabled;
      if (method === 'DELETE') items.shift();
    },
  });
  vm.runInContext(page.slice(start, end), scope);
  scope.renderRoleSchedules(tab, {id: 'custom:role'});
  const submit = {preventDefault() {}};
  const settle = () => new Promise(resolve => setImmediate(resolve));
  await settle();

  fields.trigger.value = 'desk';
  fields.trigger.onchange();
  assert.equal(fields.cron.required, false);
  assert.equal(fields.cron.closest('[data-cron]').style.display, 'none');
  fields.task.value = '概括正文';
  form.onsubmit(submit);
  await settle();
  const endpoint = '/api/packs/personas/custom%3Arole/schedules';
  assert.deepEqual(mutations[0], {url: endpoint, method: 'POST', body: {task: '概括正文', desk_trigger: true}});

  const list = tab.querySelector('.setup-sheet');
  const card = list.children[0];
  const inbox = card.children[0];
  const note = inbox.querySelector('textarea');
  note.value = '本轮资料';
  await poll();
  assert.equal(list.children[0], card);
  assert.equal(note.value, '本轮资料');
  inbox.onsubmit(submit);
  await settle();
  assert.deepEqual(mutations[1], {url: endpoint + '/1/jian', method: 'PUT', body: {text: '本轮资料'}});
  assert.equal(note.value, '');

  items[0].result = '读完了';
  await poll();
  assert.equal(card.querySelector('.mini-msg').textContent, '读完了');
  await card.querySelector('[data-toggle]').onclick();
  assert.deepEqual(mutations[2], {url: endpoint + '/1', method: 'PATCH', body: {enabled: false}});
  assert.equal(card.querySelector('[data-toggle]').textContent, '启用');
  await card.querySelector('[data-delete]').onclick();
  assert.equal(mutations.length, 3);
  confirmed = true;
  await card.querySelector('[data-delete]').onclick();
  assert.equal(mutations[3].method, 'DELETE');

  fields.trigger.value = 'cron';
  fields.trigger.onchange();
  assert.equal(fields.cron.required, true);
  fields.cron.value = '0 9 * * 1-5';
  fields.task.value = '整理周报';
  form.onsubmit(submit);
  await settle();
  assert.equal(mutations[4].body.cron, '0 9 * * 1-5');
  assert.match(mutations[4].body.start, /[+-]\d{2}:\d{2}$/);
  list.isConnected = false;
  await poll();
  assert.equal(stopped, true);
}

scenario().catch(error => { console.error(error); process.exitCode = 1; });
