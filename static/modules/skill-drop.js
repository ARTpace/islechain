/* 从系统拖入技能包（文件夹 / ZIP）并装进技能库。
 *
 * 目录结构靠 FileSystemEntry 递归读出来，摊平成「相对路径 + File」，
 * 再交给后端一次性解包安装——前端不解析压缩包，也不自己写盘。
 *
 * 对外只暴露一个入口：readDropped(transfer) → {name, files:[{path, file}]}
 */
(function () {
  'use strict';

  const MAX_ENTRIES = 500;
  const MAX_DEPTH = 16;
  // 这些目录是打包噪音，不参与技能内容
  const IGNORED_DIRS = ['.git', 'node_modules', '__pycache__', '.idea', '.vscode'];

  function entryOf(item) {
    try { return item && item.webkitGetAsEntry ? item.webkitGetAsEntry() : null; }
    catch (error) { return null; }
  }

  function fileOf(entry) {
    return new Promise((resolve, reject) => entry.file(resolve, reject));
  }

  // readEntries 一次最多给 100 条，要读到空批次为止
  function readChildren(reader) {
    return new Promise((resolve, reject) => {
      reader.readEntries(resolve, reject);
    });
  }

  async function walk(entry, prefix, out, depth) {
    if (depth > MAX_DEPTH || out.length >= MAX_ENTRIES) {
      throw new Error('技能文件夹层级过深或文件过多');
    }
    const name = entry.name || '';
    if (entry.isFile) {
      const file = await fileOf(entry);
      out.push({path: prefix + name, file});
      return;
    }
    if (!entry.isDirectory) return;
    const reader = entry.createReader();
    while (true) {
      const batch = await readChildren(reader);
      if (!batch.length) break;
      for (const child of batch) {
        if (IGNORED_DIRS.includes(child.name)) continue;
        await walk(child, prefix + name + '/', out, depth + 1);
      }
    }
  }

  /* 读取一次拖放。返回 {name, files}，name 取自文件夹名或压缩包名（后端会优先用 SKILL.md 里的名字）。 */
  async function readDropped(transfer) {
    const items = Array.from((transfer && transfer.items) || []);
    const entries = items.map(entryOf).filter(Boolean);
    if (!entries.length) {
      // 老浏览器拿不到 entry，退回普通文件列表
      const files = Array.from((transfer && transfer.files) || []).map(file => ({path: file.name || '', file}));
      const first = files.length ? (files[0].path || '') : '';
      return {name: first.replace(/\.[^.]+$/, ''), files};
    }
    const out = [];
    let name = '';
    for (const entry of entries) {
      const entryName = entry.name || '';
      if (entry.isDirectory) {
        if (!name) name = entryName;
        await walk(entry, '', out, 0);
      } else {
        const file = await fileOf(entry);
        if (!name) name = entryName.replace(/\.[^.]+$/, '');
        out.push({path: entryName, file});
      }
    }
    return {name, files: out};
  }

  /* 把读到的条目装进技能库，返回技能 id。 */
  async function install(transfer) {
    const dropped = await readDropped(transfer);
    if (!dropped.files.length) throw new Error('没有可安装的内容');
    const form = new FormData();
    form.append('name', dropped.name);
    form.append('paths', JSON.stringify(dropped.files.map(item => item.path)));
    for (const item of dropped.files) form.append('files', item.file, item.path);
    const response = await fetch('/api/packs/skills/drop', {method: 'POST', body: form});
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : '安装失败');
    return data.name;
  }

  window.SkillDrop = {readDropped, install};
})();
