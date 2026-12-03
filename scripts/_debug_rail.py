import json, urllib.request
from playwright.sync_api import sync_playwright
TOKEN='8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'; BASE='http://127.0.0.1:7000'
def api(path, method='GET', payload=None):
    data=json.dumps(payload).encode() if payload is not None else None
    req=urllib.request.Request(BASE+path+('&' if '?' in path else '?')+'token='+TOKEN, data=data, method=method,
        headers={'Content-Type':'application/json','Origin':BASE,'Referer':BASE+'/static/canvas.html'})
    with urllib.request.urlopen(req, timeout=15) as r: return json.loads(r.read().decode())
cid=api('/api/canvases','POST',{'title':'调试3','project':'default'})['canvas']['id']
msgs=[{'id':'m%d'%i,'role':'user' if i%2==0 else 'assistant','text':'画布 第%d条'%i,'status':'completed'} for i in range(8)]
sess={'messages':msgs,'draft':'','model':'','serverIds':[],'summary':None,'autoCompact':True}
try:
    with sync_playwright() as p:
        b=p.chromium.launch(headless=True); c=b.new_context(viewport={'width':1500,'height':950})
        c.add_cookies([{'name':'xy_auth_token','value':TOKEN,'url':BASE}])
        c.add_init_script("localStorage.setItem('xy_auth_token', %s);"%json.dumps(TOKEN))
        c.add_init_script("localStorage.setItem('art-canvas-agent-chat-v1:%s', %s);"%(cid, json.dumps(json.dumps(sess))))
        pg=c.new_page(); pg.goto(BASE+'/static/canvas.html?id='+cid, wait_until='networkidle'); pg.wait_for_timeout(1200)
        pg.locator('#canvasAgentToggle').click(); pg.wait_for_timeout(700)
        pg.keyboard.press('Control+f'); pg.wait_for_timeout(300)
        pg.locator('.ca-find-input').fill('画布'); pg.wait_for_timeout(300)
        print('marks', pg.locator('mark.ca-hit').count(), 'count', pg.locator('.ca-find-count').inner_text())
        pg.locator('.ca-find-input').press('Escape'); pg.wait_for_timeout(300)
        print(pg.evaluate("""() => {const rail=document.querySelector('.ca-rail');
           const t=document.querySelectorAll('.ca-rail-tick')[1];
           const b=t.getBoundingClientRect();
           return {hidden:rail.hidden, railDisplay:getComputedStyle(rail).display, tick:{x:b.x,y:b.y,w:b.width,h:b.height},
                   marks:document.querySelectorAll('mark.ca-hit').length, msgs:document.querySelectorAll('.canvas-agent-message').length};}"""))
        t=pg.locator('.ca-rail-tick').nth(1)
        print('visible?', t.is_visible())
        try: t.click(timeout=4000); print('click ok')
        except Exception as e: print('click fail', str(e)[:200])
        b.close()
finally:
    api('/api/canvases/'+cid,'DELETE')
