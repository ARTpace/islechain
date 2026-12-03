import json, urllib.request
from playwright.sync_api import sync_playwright
TOKEN='8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'; BASE='http://127.0.0.1:7000'
def api(path, method='GET', payload=None):
    data=json.dumps(payload).encode() if payload is not None else None
    req=urllib.request.Request(BASE+path+('&' if '?' in path else '?')+'token='+TOKEN, data=data, method=method,
        headers={'Content-Type':'application/json','Origin':BASE,'Referer':BASE+'/static/canvas.html'})
    with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read().decode())
cid=api('/api/canvases','POST',{'title':'404 探测','project':'default'})['canvas']['id']
try:
    with sync_playwright() as p:
        b=p.chromium.launch(headless=True); c=b.new_context(viewport={'width':1500,'height':950})
        c.add_cookies([{'name':'xy_auth_token','value':TOKEN,'url':BASE}])
        c.add_init_script("localStorage.setItem('xy_auth_token', %s);"%json.dumps(TOKEN))
        pg=c.new_page(); bad=[]
        pg.on('response', lambda r: bad.append((r.status, r.url)) if r.status>=400 else None)
        pg.goto(BASE+'/static/canvas.html?id='+cid, wait_until='networkidle'); pg.wait_for_timeout(1500)
        pg.locator('#canvasAgentToggle').click(); pg.wait_for_timeout(800)
        for s,u in bad: print(s,u)
        print('--- ledger')
        bad.clear()
        pg.goto(BASE+'/static/app/usage-ledger.html', wait_until='networkidle'); pg.wait_for_timeout(1200)
        for s,u in bad: print(s,u)
        b.close()
finally:
    api('/api/canvases/'+cid,'DELETE')
