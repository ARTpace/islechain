const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

(async () => {
    const timers = new Map(), docEvents = {};
    let id = 0;
    const window = {
        document: {hidden: false, querySelectorAll: () => [], addEventListener(name, fn) {docEvents[name]=fn;}, removeEventListener(name) {delete docEvents[name];}},
        addEventListener() {}, removeEventListener() {},
        setTimeout(fn) { timers.set(++id, fn); return id; },
        clearTimeout(id) { timers.delete(id); }
    };
    vm.runInNewContext(fs.readFileSync('static/modules/page-lifecycle.js', 'utf8'), {window});
    let calls = 0, release;
    const stop = window.PageLifecycle.poll(() => { calls++; return new Promise(resolve => release = resolve); }, 10);
    async function tick() {
        const [key, fn] = timers.entries().next().value;
        timers.delete(key);
        return fn();
    }
    window.document.hidden = true;
    await tick();
    assert.equal(calls, 0, 'hidden documents skip presentation refresh');
    assert.equal(timers.size, 0, 'hidden documents stop waking presentation timers');
    window.document.hidden = false;
    docEvents.visibilitychange();
    docEvents.visibilitychange();
    assert.equal(timers.size, 1, 'visibility restores exactly one timer');
    const running = tick();
    assert.equal(calls, 1);
    assert.equal(timers.size, 0, 'slow requests cannot overlap');
    window.PageLifecycle.setActive(false);
    release(); await running;
    assert.equal(timers.size, 0, 'completion must not resume an inactive frame');
    window.PageLifecycle.setActive(true);
    assert.equal(timers.size, 1);
    window.document.hidden = true;
    docEvents.visibilitychange();
    assert.equal(timers.size, 0, 'hiding cancels a scheduled presentation tick immediately');
    stop();
    window.document.hidden = false;
    docEvents.visibilitychange();
    assert.equal(timers.size, 0);

    const settingsFrame = {id: 'frame-api-settings', hidden: false,
        classList: {contains: name => name === 'settings-embedded'}};
    for (const visible of [true, false]) {
        const owner = {_settingsUI: {panelVisible: visible}, PageLifecycle: {active: true}};
        const child = {...window, frameElement: settingsFrame, parent: owner};
        delete child.PageLifecycle;
        vm.runInNewContext(fs.readFileSync('static/modules/page-lifecycle.js', 'utf8'), {window: child});
        assert.equal(child.PageLifecycle.active, visible, 'embedded settings follow panel visibility');
    }

    const doc = {hidden: false};
    const galleryWindow = {GalleryDisplay: {Base: {}}, PageLifecycle: {active: false}};
    vm.runInNewContext(fs.readFileSync('static/modules/gallery/auto-scan.js', 'utf8'), {window: galleryWindow, document: doc});
    const scan = galleryWindow.GalleryDisplay.AutoScan;
    let scans = 0;
    scan.scanNewImages = () => ++scans;
    scan._scanIfVisible();
    assert.equal(scans, 0, 'cached inactive galleries do not scan disk');
    galleryWindow.PageLifecycle.active = true;
    doc.hidden = true;
    scan._scanIfVisible();
    assert.equal(scans, 0);
    doc.hidden = false;
    scan._scanIfVisible();
    assert.equal(scans, 1);
    galleryWindow.PageLifecycle.active = false;
    scan.scanNewImages();
    assert.equal(scans, 2, 'explicit imports remain available');
    const bundle = fs.readFileSync('static/modules/gallery/bundle.js', 'utf8');
    const bundledScan = bundle.split(';/* ---- auto-scan.js ---- */')[1].split(';/* ---- toolbar-extras.js ---- */')[0];
    assert.equal(bundledScan.trim(), fs.readFileSync('static/modules/gallery/auto-scan.js', 'utf8').trim());

    const html = fs.readFileSync('static/index.html', 'utf8').replace(/<!--[\s\S]*?-->/g, '');
    const pages = [...new Set([...html.matchAll(/data-src="(\/static\/[^"?]+\.html)/g)].map(match => match[1]))];
    for (const path of pages) assert.match(fs.readFileSync('.' + path, 'utf8'), /\/static\/modules\/page-lifecycle\.js/, path);
    console.log(`Background refresh, explicit import and lifecycle coverage passed (${pages.length} local pages)`);
})().catch(error => { console.error(error); process.exitCode = 1; });
