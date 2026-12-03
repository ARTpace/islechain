"""浏览器验收：本轮改动卡片 —— 「已编辑 文件 +N -M」+ 撤销 + 查看变更。

不走模型：用 checkpoints 直接造一轮真实的文件改动（快照 + 落盘），
再用页面自己的 ChatFileEdits.attach 渲染，撤销走真实的 /api/packs/workspace/undo。
"""
import pathlib
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import main as app_main  # noqa: F401  （初始化数据目录，与运行中的服务同一套）
from core import checkpoints
from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/app/generation-workspace.html?chat=1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
DEMO = pathlib.Path(r'H:\AI-Tools\islechain\.cache\fel-demo')
OWNER = 'admin'   # = main.safe_user_id(admin token 对应的账号)，服务端按这个 owner 找快照
OUT.mkdir(parents=True, exist_ok=True)

problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


# ── 造一轮改动：改一个已有文件 + 新建一个文件 ──
if DEMO.exists():
    shutil.rmtree(DEMO)
DEMO.mkdir(parents=True)
plan = DEMO / '方案.md'
plan.write_text('# 角色记忆方案\n\n- 每个角色共用一份记忆\n', encoding='utf-8')

run_id = checkpoints.new_turn_id()
token = checkpoints.bind_turn(run_id)
try:
    checkpoints.snapshot(plan, '方案.md', 'fs_edit', owner=OWNER, base=DEMO)
    plan.write_text('# 角色记忆方案\n\n- 每个角色共用一份记忆\n- 一个查看入口\n- 出图与视频按任务范围过滤\n', encoding='utf-8')
    notes = DEMO / '笔记.md'
    checkpoints.snapshot(notes, '笔记.md', 'fs_write', owner=OWNER, base=DEMO)
    notes.write_text('# 笔记\n待办：补测试\n', encoding='utf-8')
finally:
    checkpoints.unbind_turn(token)

items = checkpoints.turn(owner=OWNER, run_id=run_id)['items']
by_path = {item['path']: item for item in items}
check('后端 turn 返回两个文件', len(items) == 2, [item['path'] for item in items])
plan_item = by_path.get('方案.md') or {}
check('方案.md 行数统计正确', plan_item.get('added') == 2 and plan_item.get('removed') == 0,
      '+%s -%s' % (plan_item.get('added'), plan_item.get('removed')))
check('方案.md 带 diff 片段', bool(plan_item.get('hunks')), len(plan_item.get('hunks') or []))
check('笔记.md 新文件全算新增', (by_path.get('笔记.md') or {}).get('added') == 2)
check('两个文件都还能撤销', all(item['undone'] is False for item in items))

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 950}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('#chatThread', timeout=20000)
    page.wait_for_timeout(7000)   # 等画廊扫描跑完，后面的接口才不排队

    check('卡片模块已加载', page.evaluate('() => !!window.ChatFileEdits'))

    # 页面自己的接口拉数据 + 自己的渲染函数挂卡片，等价于 SSE file_edits 到达时的处理
    mounted = page.evaluate(
        """async (runId) => {
            const thread = document.getElementById('chatThread');
            thread.innerHTML = '';
            const row = document.createElement('div');
            row.className = 'chat-row';
            row.innerHTML = '<div class="chat-stack"><div class="chat-asst">方案已经改好了，记忆还是每个角色共用一份。</div>'
                + '<div class="chat-asst-foot">刚刚</div></div>';
            thread.appendChild(row);
            const res = await fetch('/api/packs/workspace/turn?run_id=' + encodeURIComponent(runId),
                {credentials: 'same-origin'});
            const data = await res.json();
            const card = window.ChatFileEdits.attach(row, data);
            return {ok: res.ok, items: (data.items || []).length, mounted: !!card,
                    rows: row.querySelectorAll('.fel-row').length,
                    text: card ? card.innerText : ''};
        }""",
        run_id,
    )
    check('接口 + 渲染都成功', mounted['ok'] and mounted['mounted'] and mounted['rows'] == 2, mounted)

    text = mounted['text'] or ''
    check('卡片写着「已编辑」', '已编辑' in text, text.replace('\n', ' ')[:120])
    check('显示文件名', '方案.md' in text and '笔记.md' in text)
    check('显示 +2 增行', '+2' in text)
    check('有撤销和查看变更按钮',
          page.locator('.chat-file-edits [data-fel-act="undo"]').count() == 2
          and page.locator('.chat-file-edits [data-fel-act="diff"]').count() == 2)
    check('多文件时有全部撤销', page.locator('.chat-file-edits [data-fel-act="undo-all"]').count() == 1)

    geo = page.evaluate(
        """() => {
            const card = document.querySelector('.chat-file-edits');
            const row = card.querySelector('.fel-row');
            const thread = document.getElementById('chatThread');
            const foot = card.parentElement.querySelector('.chat-asst-foot');
            const cardRect = card.getBoundingClientRect();
            const rowRect = row.getBoundingClientRect();
            const threadRect = thread.getBoundingClientRect();
            const buttons = [...row.querySelectorAll('.fel-btn')].map(b => b.getBoundingClientRect());
            const add = card.querySelector('.fel-add');
            return {
                cardWidth: Math.round(cardRect.width),
                threadWidth: Math.round(threadRect.width),
                rowHeight: Math.round(rowRect.height),
                insideThread: cardRect.left >= threadRect.left - 1 && cardRect.right <= threadRect.right + 1,
                buttonsInside: buttons.every(b => b.right <= cardRect.right + 1 && b.height > 10),
                aboveFoot: !foot || cardRect.bottom <= foot.getBoundingClientRect().top + 1,
                addColor: add ? getComputedStyle(add).color : '',
            };
        }"""
    )
    check('卡片不超出对话列', geo['insideThread'] and geo['cardWidth'] <= geo['threadWidth'], geo)
    check('一行放得下按钮', geo['buttonsInside'] and geo['rowHeight'] <= 72, geo['rowHeight'])
    check('卡片在时间戳上方', geo['aboveFoot'])
    check('增行是绿色', 'rgb(79, 191, 122)' in (geo['addColor'] or ''), geo['addColor'])
    page.screenshot(path=str(OUT / 'file-edits-card.png'))

    # 查看变更：展开该文件的 diff
    plan_row = page.locator('.chat-file-edits .fel-row[data-path="方案.md"]')
    plan_row.locator('[data-fel-act="diff"]').click()
    page.wait_for_timeout(300)
    check('变更面板展开', page.locator('.chat-file-edits .fel-diff').count() == 1)
    adds = page.locator('.chat-file-edits .fel-diff .fel-line.fel-add').count()
    check('变更面板有新增行', adds >= 2, adds)
    check('差异面板显示路径', '方案.md' in (page.locator('.chat-file-edits .fel-diff').inner_text() or ''))
    page.screenshot(path=str(OUT / 'file-edits-diff.png'))

    # 撤销单个文件 → 行置灰、文件回到改动前
    plan_row.locator('[data-fel-act="undo"]').click()
    page.wait_for_timeout(900)
    undone_row = page.locator('.chat-file-edits .fel-row[data-path="方案.md"]')
    check('撤销后该行标记已撤销', 'is-undone' in (undone_row.get_attribute('class') or ''))
    check('撤销后按钮禁用', undone_row.locator('[data-fel-act="undo"]').is_disabled())
    restored = plan.read_text(encoding='utf-8')
    check('文件内容已还原', restored == '# 角色记忆方案\n\n- 每个角色共用一份记忆\n', restored.replace('\n', '|'))
    still = by_path and notes.exists()
    check('另一个文件没被连带回滚', still and notes.read_text(encoding='utf-8').startswith('# 笔记'))
    page.screenshot(path=str(OUT / 'file-edits-undone.png'))

    # 全部撤销 → 本轮新建的文件被删掉
    page.locator('.chat-file-edits [data-fel-act="undo-all"]').click()
    page.wait_for_timeout(900)
    check('新建文件被撤销删除', not notes.exists())
    state = page.evaluate(
        """async (runId) => {
            const res = await fetch('/api/packs/workspace/turn?run_id=' + encodeURIComponent(runId),
                {credentials: 'same-origin'});
            const data = await res.json();
            return (data.items || []).map(item => ({path: item.path, undone: item.undone}));
        }""",
        run_id,
    )
    check('接口回的状态都是已撤销', state and all(item['undone'] for item in state), state)
    check('页面无 JS 报错', not errors, errors[:2])

    browser.close()

print('\n' + ('全部通过' if not problems else '失败：' + '、'.join(problems)))
raise SystemExit(0 if not problems else 1)
