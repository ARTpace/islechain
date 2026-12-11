"""浏览器验收：API 设置首页「生图模型与 API 顺序」。

覆盖：模型展开 → 看到该模型下的每条 API → ↑↓ 调 API 顺序并落盘 → ★ 置顶 → 刷新保持 → 复原。
"""
import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = 'http://127.0.0.1:7000'
TOKEN = '8bd6c9fc-84e9-4f63-aab8-6fed6fee4cbe'
URL = BASE + '/static/setting/api-settings.html?v=model-channel-order-v1'
OUT = pathlib.Path(r'H:\AI-Tools\islechain\.cache\ui-check')
OUT.mkdir(parents=True, exist_ok=True)

MODEL = 'gpt-image-2'

problems = []


def check(name, cond, detail=''):
    print(('PASS  ' if cond else 'FAIL  ') + name + ((' - ' + str(detail)) if detail else ''))
    if not cond:
        problems.append(name)


def api_state(page):
    return page.request.get(BASE + '/api/image-models').json()


def api_prefs(page, payload):
    return page.request.put(
        BASE + '/api/image-models/prefs',
        data=json.dumps(payload),
        headers={'Content-Type': 'application/json'},
    )


def model_of(state, mid):
    return next((m for m in state['models'] if m['id'] == mid), None)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1440, 'height': 980}, locale='zh-CN')
    ctx.add_init_script("try { localStorage.setItem('xy_onboarding_v1','1'); } catch (e) {}")
    ctx.add_cookies([{'name': 'xy_auth_token', 'value': TOKEN, 'url': BASE}])
    page = ctx.new_page()
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))

    # 干净起点
    api_prefs(page, {'order': [], 'pins': {}, 'routes': {}, 'disabled': []})
    state = api_state(page)
    model = model_of(state, MODEL)
    check('目标模型有多条 API', model and model['channelCount'] >= 2, (model or {}).get('channelCount'))
    providers = [r['providerId'] for r in model['routes']]
    first_pid, second_pid = providers[0], providers[1]

    page.goto(URL, wait_until='domcontentloaded', timeout=45000)
    page.wait_for_selector('.provider-card', timeout=25000)
    page.wait_for_selector('.model-kind-card', timeout=15000)
    page.wait_for_timeout(600)

    kinds = page.evaluate(
        "() => Array.from(document.querySelectorAll('.model-kind-card')).map(c => ({"
        "kind: c.dataset.kind,"
        "name: (c.querySelector('.model-kind-name')||{}).textContent,"
        "meta: (c.querySelector('.model-order-meta')||{}).textContent,"
        "open: c.classList.contains('is-open'),"
        "rows: c.querySelectorAll('.model-order-row').length}))")
    check('五类卡片都在（生图/视频/文本/翻译/3D）',
          [k['kind'] for k in kinds] == ['image', 'video', 'chat', 'translate', '3d'], [k['kind'] for k in kinds])
    check('翻译卡片里有可排序的对话模型',
          any(k['kind'] == 'translate' for k in kinds))
    check('所有卡片默认都是收起态',
          not any(k['open'] for k in kinds), [(k['kind'], k['open']) for k in kinds])
    check('侧栏不再有单独的翻译设置',
          page.locator('#translateSideBtn, .translate-side-group').count() == 0)
    tcard = page.locator('.model-kind-card[data-kind="translate"]')
    tcard.locator('.model-kind-name').click()
    page.wait_for_timeout(400)
    check('翻译卡片展开后列出对话模型', tcard.locator('.model-order-row').count() >= 1,
          tcard.locator('.model-order-row').count())
    check('翻译卡片标题上有「引擎」入口', tcard.locator('[data-tr-open]').count() == 1)
    tcard.locator('.model-kind-name').click()
    page.wait_for_timeout(300)

    # 展开生图卡片
    page.locator('.model-kind-card[data-kind="image"] .model-kind-name').click()
    page.wait_for_timeout(300)
    image_rows = page.locator('.model-kind-card[data-kind="image"] .model-order-row').count()
    check('生图卡片展开后有模型行', image_rows >= 3, image_rows)

    # 展开视频卡片看是否有内容
    page.locator('.model-kind-card[data-kind="video"] .model-kind-head').click()
    page.wait_for_timeout(300)
    video_rows = page.locator('.model-kind-card[data-kind="video"] .model-order-row').count()
    check('视频卡片展开后有模型', video_rows >= 1, video_rows)
    page.locator('.model-kind-card[data-kind="video"] .model-kind-head').click()
    page.wait_for_timeout(200)

    # 模型开关：关掉第一个生图模型，写进 disabled，行变灰；再打开还原
    # 首行是哪个模型取决于渠道健康排序，不写死：直接取首行自己的 data-model 来断言
    first_row = page.locator('.model-kind-card[data-kind="image"] .model-order-row').first
    first_row_id = first_row.get_attribute('data-model')
    first_sw = first_row.locator('.model-switch')
    first_sw.click()
    page.wait_for_timeout(900)
    off_ids = api_state(page).get('disabled') or []
    check('关掉模型写入 disabled', off_ids == [first_row_id], (off_ids, first_row_id))
    check('关掉后该行变灰',
          page.locator('.model-kind-card[data-kind="image"] .model-order-row.is-off').count() == 1)
    page.locator('.model-kind-card[data-kind="image"] .model-order-row').first.locator('.model-switch').click()
    page.wait_for_timeout(900)
    check('再点一下恢复启用', (api_state(page).get('disabled') or []) == [])

    row = page.locator('.model-order-row').filter(has=page.locator('.model-order-name', has_text=__import__('re').compile(r'^GPT Image 2$'))).first
    row.locator('[data-toggle]').click()
    page.wait_for_timeout(300)
    ch_rows = page.evaluate(
        "() => Array.from(document.querySelectorAll('.model-order-row.is-open .model-channel-row')).map(r => ({"
        "name: (r.querySelector('.model-channel-name')||{}).textContent,"
        "sub: (r.querySelector('.model-channel-sub')||{}).textContent,"
        "pin: !!r.querySelector('.model-order-text.is-on')}))")
    check('展开后列出该模型的每条 API', len(ch_rows) == model['channelCount'], len(ch_rows))
    check('每条 API 带上游模型和可用状态',
          all('·' in str(r['sub']) for r in ch_rows), [r['sub'] for r in ch_rows])

    shot = OUT / 'api-model-channel-order.png'
    page.screenshot(path=str(shot), full_page=False)

    # 拖 API 行调顺序（UI 里已去掉「上移/下移」按钮，只能拖）
    def _drag(src_loc, dst_loc):
        sb = src_loc.bounding_box()
        db = dst_loc.bounding_box()
        sx, sy = sb['x'] + sb['width'] / 2, sb['y'] + sb['height'] / 2
        dx, dy = db['x'] + db['width'] / 2, db['y'] + db['height'] / 2
        page.mouse.move(sx, sy)
        page.mouse.down()
        for i in range(1, 13):
            page.mouse.move(sx + (dx - sx) * i / 12, sy + (dy - sy) * i / 12)
            page.wait_for_timeout(15)
        page.mouse.up()

    ch_loc0 = page.locator('.model-order-row.is-open .model-channel-row')
    _drag(ch_loc0.nth(0).locator('.model-order-grip'), ch_loc0.nth(1).locator('.model-order-grip'))
    page.wait_for_timeout(1200)
    state = api_state(page)
    model = model_of(state, MODEL)
    order_now = [r['providerId'] for r in model['routes']]
    check('拖 API 行后该模型的 API 顺序翻转', order_now[:2] == [second_pid, first_pid], order_now)
    check('routes 已写入偏好', state['routes'].get(MODEL, [])[:2] == [second_pid, first_pid],
          state['routes'].get(MODEL))
    check('首选渠道跟着换', (model.get('preferred') or {}).get('providerId') == second_pid,
          (model.get('preferred') or {}).get('providerId'))

    # 拖拽：真实鼠标把第 1 行拖到第 3 行上
    def mouse_drag(src_loc, dst_loc, shot=None):
        sb = src_loc.bounding_box()
        db = dst_loc.bounding_box()
        sx, sy = sb['x'] + sb['width'] / 2, sb['y'] + sb['height'] / 2
        dx, dy = db['x'] + db['width'] / 2, db['y'] + db['height'] / 2
        page.mouse.move(sx, sy)
        page.mouse.down()
        steps = 12
        for i in range(1, steps + 1):
            page.mouse.move(sx + (dx - sx) * i / steps, sy + (dy - sy) * i / steps)
            page.wait_for_timeout(15)
        ghost = page.locator('.drag-ghost').count()
        if shot:
            page.screenshot(path=str(shot), full_page=False)
        ghost_w = page.evaluate("() => { const g = document.querySelector('.drag-ghost'); return g ? g.getBoundingClientRect().width : 0; }")
        row_w = page.evaluate(
            "() => { const rows = document.querySelectorAll('.model-kind-card[data-kind=\"image\"] .model-order-row');"
            " return rows.length ? rows[0].getBoundingClientRect().width : 0; }")
        page.mouse.up()
        return ghost, ghost_w, row_w

    before = [m['id'] for m in api_state(page)['models']]
    rows = page.locator('.model-kind-card[data-kind="image"] .model-order-row')
    grip = lambda i: rows.nth(i).locator('.model-order-head .model-order-grip')
    ghost_count, ghost_w, row_w = mouse_drag(grip(0), grip(2), shot=OUT / 'model-drag-ghost.png')
    check('拖动时出现跟随浮层', ghost_count == 1, ghost_count)
    check('浮层尺寸和原卡片一致（不再缩放）', abs(ghost_w - row_w) <= 3, (round(ghost_w, 1), round(row_w, 1)))
    page.wait_for_timeout(1200)
    after = api_state(page)['order']
    expect = before[:]
    expect.insert(2, expect.pop(0))
    check('拖拽模型行可换序', after[:3] == expect[:3], (after[:3], expect[:3]))

    # 拖拽 API 行：同模型内第 1 条拖到第 2 条
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('.model-kind-card', timeout=20000)
    page.locator('.model-kind-card[data-kind="image"] .model-kind-name').click()
    page.wait_for_selector('.model-order-row', timeout=10000)
    page.locator('.model-order-row').filter(has=page.locator('.model-order-name', has_text=__import__('re').compile(r'^GPT Image 2$'))).first.locator('[data-toggle]').click()
    page.wait_for_timeout(400)
    ch_before = [r['providerId'] for r in model_of(api_state(page), MODEL)['routes']]
    ch_rows_loc = page.locator('.model-order-row.is-open .model-channel-row')
    mouse_drag(ch_rows_loc.nth(0).locator('.model-order-grip'), ch_rows_loc.nth(1).locator('.model-order-grip'))
    page.wait_for_timeout(1200)
    ch_after = [r['providerId'] for r in model_of(api_state(page), MODEL)['routes']]
    check('拖拽 API 行可换序', ch_after[:2] == [ch_before[1], ch_before[0]], ch_after)

    top_pid = ch_after[0]
    # ★ 置顶回第一条
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('.model-kind-card', timeout=20000)
    page.locator('.model-kind-card[data-kind="image"] .model-kind-name').click()
    page.wait_for_selector('.model-order-row', timeout=10000)
    row = page.locator('.model-order-row').filter(has=page.locator('.model-order-name', has_text=__import__('re').compile(r'^GPT Image 2$'))).first
    row.locator('[data-toggle]').click()
    page.wait_for_timeout(400)
    page.locator('.model-order-row.is-open .model-channel-row').first.locator('[data-ch-pin]').click()
    page.wait_for_timeout(1200)
    state = api_state(page)
    check('★ 置顶写入 pins', state['pins'].get(MODEL) == top_pid, state['pins'].get(MODEL))

    # 刷新后顺序与置顶都还在
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('.model-kind-card', timeout=20000)
    page.locator('.model-kind-card[data-kind="image"] .model-kind-name').click()
    page.wait_for_selector('.model-order-row', timeout=10000)
    row = page.locator('.model-order-row').filter(has=page.locator('.model-order-name', has_text=__import__('re').compile(r'^GPT Image 2$'))).first
    row.locator('[data-toggle]').click()
    page.wait_for_timeout(400)
    names = page.evaluate(
        "() => Array.from(document.querySelectorAll('.model-order-row.is-open .model-channel-row'))"
        ".map(r => r.querySelector('.model-channel-name').textContent)")
    labels = {r['providerId']: r['providerName'] for r in model_of(api_state(page), MODEL)['routes']}
    check('刷新后顺序保持', names and names[0] == labels[top_pid], names)
    pinned_on = page.evaluate(
        "() => Array.from(document.querySelectorAll('.model-order-row.is-open .model-channel-row'))"
        ".map(r => !!r.querySelector('.model-order-text.is-on'))")
    check('刷新后置顶星标保持', pinned_on and pinned_on[0] is True, pinned_on)

    # 干净收尾
    api_prefs(page, {'order': [], 'pins': {}, 'routes': {}, 'disabled': []})
    final = api_state(page)
    check('复原成功', final['pins'] == {} and final['routes'] == {} and final['order'] == [] and final.get('disabled') == [])
    check('没有 JS 报错', not errors, errors[:2])

    # 收起态的整段截图（默认就是这个样子，尽量少占空间）
    page.reload(wait_until='domcontentloaded')
    page.wait_for_selector('.model-kind-card', timeout=20000)
    page.wait_for_timeout(600)
    collapsed = OUT / 'api-model-kinds-collapsed.png'
    page.screenshot(path=str(collapsed), full_page=False)
    print('shot:', shot)
    print('shot:', collapsed)
    browser.close()

print('\n问题:', problems if problems else '无')
raise SystemExit(1 if problems else 0)
