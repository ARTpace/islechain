import json, urllib.request
from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:7000"
TOKEN = "8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe"

INIT = """
(() => {
  const original = window.fetch;
  window.__sse = '';
  window.fetch = async function(...args) {
    const response = await original.apply(this, args);
    const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    if (url.includes('/api/chat/stream')) {
      const clone = response.clone();
      clone.text().then(text => { window.__sse += text; }).catch(() => {});
    }
    return response;
  };
})();
"""

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.add_init_script(INIT)
    page.goto(f"{BASE}/static/app/generation-workspace.html?chat=1&token={TOKEN}", wait_until="load")
    page.wait_for_timeout(2600)
    page.click("#chatNewBtn")
    page.wait_for_timeout(400)
    page.click("#prompt")
    page.keyboard.type('/browse https://www.iana.org/help/example-domains | 用一句话说明这一页讲什么')
    page.wait_for_timeout(500)
    page.keyboard.press("Enter")
    for _ in range(120):
        page.wait_for_timeout(1000)
        busy = page.evaluate("() => { const b = document.getElementById('mainGenBtn'); return b ? !!b.disabled : false; }")
        if not busy and page.evaluate("() => document.querySelectorAll('#chatThread .chat-row').length >= 2"):
            break
    page.wait_for_timeout(1500)
    raw = page.evaluate("() => window.__sse || ''")
    kinds = []
    for line in raw.splitlines():
        if line.startswith("data: "):
            try:
                event = json.loads(line[6:])
            except ValueError:
                continue
            kinds.append(event.get("type") + (":" + str(event.get("kind")) if event.get("kind") else "")
                         + (":" + str(event.get("name")) if event.get("name") else ""))
    card = page.evaluate("""() => { const c = document.querySelector('#chatThread .chat-browse-card');
        return c ? {state: c.dataset.state, host: c.querySelector('.chat-browse-host').textContent} : null; }""")
    rows = page.evaluate("() => [...document.querySelectorAll('#chatThread .chat-row')].map(r => (r.innerText || '').slice(0, 200))")
    print(json.dumps({"rows": rows, "sse_bytes": len(raw), "event_kinds": kinds, "card": card}, ensure_ascii=False, indent=2))
    browser.close()
