const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync('static/modules/settings.js', 'utf8');
const method = source.slice(source.indexOf('    async restartService() {'), source.indexOf('    createPanel() {'));
async function scenario(states, dropRestartResponse = false, waitAgain = false) {
    let time = 0, reloads = 0, alerts = [], polls = 0, posts = 0;
    const stages = [];
    const button = {style: {}};
    const context = {
        document: {querySelectorAll: () => [button], getElementById: () => null},
        Date: {now: () => time}, AbortSignal,
        setTimeout: resolve => { time += 500; resolve(); },
        location: {reload: () => { reloads++; }}, alert: value => alerts.push(value),
        sessionStorage: {setItem() {}},
        createServiceRestartView: () => ({
            update: text => stages.push(text),
            close() {},
            async failed(text) {
                alerts.push(text);
                if (waitAgain) { waitAgain = false; return true; }
                return false;
            }
        }),
        fetch: async url => {
            if (url === '/api/restart') {
                posts++;
                if (dropRestartResponse) throw new TypeError('Failed to fetch');
                return {ok: true};
            }
            if (!context.baselineRead) {
                context.baselineRead = true;
                return {ok: true, json: async () => ({boot_id: 'old'})};
            }
            polls++;
            const state = states.shift();
            if (!state) throw new Error('connection refused');
            return {ok: true, json: async () => state};
        }
    };
    const ui = vm.runInNewContext(`({${method}})`, context);
    await ui.restartService();
    assert.equal(button.disabled, reloads > 0);
    assert.equal(posts, 1);
    return {reloads, alerts, polls, stages};
}
(async () => {
    const recovered = await scenario([{ready: true, boot_id: 'old'}, null, null, {ready: true, boot_id: 'new'}]);
    assert.equal(recovered.polls, 4, 'must not reload while the old process still answers');
    assert.equal(recovered.reloads, 1, 'reload only when the new process is ready');
    assert.equal(recovered.alerts.length, 0);
    assert(recovered.stages.some(text => text.includes('重启成功')));
    const dropped = await scenario([null, {ready: true, boot_id: 'new'}], true);
    assert.equal(dropped.reloads, 1);
    assert.equal(dropped.alerts.length, 0);
    const timeout = await scenario([]);
    assert.equal(timeout.reloads, 0, 'never navigate into a connection refused page');
    assert.equal(timeout.alerts.length, 1);
    const extended = await scenario([...Array(180).fill(null), {ready: true, boot_id: 'new'}], false, true);
    assert.equal(extended.reloads, 1, 'continuing wait does not send another restart');
    assert(!source.includes('setTimeout(() => location.reload(), 2000)'), 'all restart entrypoints must use readiness');
    console.log('Restart readiness: old process, refused connections, recovery and timeout passed');
})().catch(error => { console.error(error); process.exitCode = 1; });
