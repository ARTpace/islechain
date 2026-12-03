/* The host registers this process in its owned job/group before sending argv. */
'use strict';
const {spawn} = require('node:child_process');
const {createInterface} = require('node:readline');

// Copied from agent-autoloop 9f3e4a8, plugins/codex/agent.ts and worker/agents.ts.
// MIT license: LICENSE.agent-autoloop.txt.
const tail = (text, length = 300) => {
  const cut = text.trim().slice(-length);
  // Where the window starts is an arbitrary unit of what it printed, so it can open on the second half of a character,
  // which no store or terminal can hold. Its end is never a first half: text that is text doesn't start with one.
  return /^[\udc00-\udfff]/.test(cut) ? cut.slice(1) : cut;
};
function readCodex(stdout, code, stderr) {
    const seen = {};
    for (const line of stdout.split("\n")) {
      let event;
      try {
        event = JSON.parse(line);
      } catch {
        continue;
      }
      // A login shell's profile prints here too, and `null` is valid JSON.
      if (!event) continue;
      if (event.type === "thread.started") seen.session = event.thread_id;
      else if (event.type === "turn.started") seen.started = true;
      else if (event.type === "item.completed" && event.item?.type === "agent_message") seen.text = event.item.text;
      else if (event.type === "turn.completed") {
        seen.completed = seen.finished = true;
        // A reconnect is announced as an error event and then got over — it fell back to another transport and carried
        // on — so it isn't how the turn ended. A finished run was redone twelve times over one of these.
        delete seen.error;
        const { input_tokens = 0, output_tokens = 0, cached_input_tokens = 0 } = event.usage ?? {};
        seen.sessionUsage = { input: input_tokens, output: output_tokens, cached: cached_input_tokens };
      } else if (event.type === "turn.failed") {
        seen.finished = true;
        seen.error = event.error?.message || "Codex 没跑完这一轮";
      } else if (event.type === "error") seen.error = event.message;
    }
    const { completed, ...reading } = seen;
    // Only a finished turn's last message is its answer; before that it's only as far as it had got.
    if (!completed) delete reading.text;
    if (code !== null && !completed && !reading.error) reading.error = tail(stderr) || "Codex 没有完成并留下实际结果";
    if (completed && !reading.text?.trim()) reading.error = "Codex 没有完成并留下实际结果";
    return reading;
  }

let input = '';
process.stdin.setEncoding('utf8');
process.stdin.on('data', chunk => {
  input += chunk;
  if (Buffer.byteLength(input) > 512 * 1024) process.exit(2);
});
process.stdin.on('end', () => {
  try {
    const {argv, stdin, codex} = JSON.parse(input);
    if (!Array.isArray(argv) || !argv.length || !argv.every(v => typeof v === 'string')) process.exit(2);
    const child = spawn(argv[0], argv.slice(1), {
      shell:false, windowsHide:true, stdio:['pipe',codex ? 'pipe' : 'inherit','inherit'],
    });
    child.on('error', () => process.exit(2));
    if (codex) {
      // Keep only the latest agent message and final protocol events for the upstream reader.
      const events = new Map();
      let exitCode = 1;
      child.stdout.on('data', chunk => process.stdout.write(chunk));
      const lines = createInterface({input: child.stdout, crlfDelay: Infinity});
      lines.on('line', line => {
        try {
          const event = JSON.parse(line);
          if (event?.type === 'item.completed' && event.item?.type === 'agent_message') {
            events.set('answer', line);
          } else if (['turn.completed', 'turn.failed', 'error'].includes(event?.type)) {
            events.delete('outcome');
            events.set('outcome', line);
          }
        } catch (_) { /* CLI output may contain plain text. */ }
      });
      child.on('exit', code => { exitCode = code ?? 1; });
      child.on('close', () => {
        const result = readCodex([...events.values()].join('\n'), exitCode, '');
        process.exitCode = exitCode || (result.error || !result.finished ? 1 : 0);
      });
    } else {
      child.on('exit', code => process.exit(code ?? 1));
    }
    child.stdin.on('error', () => {});
    child.stdin.end(typeof stdin === 'string' ? stdin : '');
  } catch (_) { process.exit(2); }
});
