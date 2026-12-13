// 用真实浏览器截工作流面板：验证「上成果 / 下修改意见」排布和意见框自适应。
//
// 复用 preview 工作区里的 puppeteer-core（backend/data/animation/_preview）。
const path = require('path')

const REPO = path.resolve(__dirname, '..')
const puppeteer = require(
  path.join(REPO, 'backend/data/animation/_preview/node_modules/puppeteer-core')
)
const CHROME = path.join(
  REPO, 'backend/app/skills/work/animation/bin/chrome/chrome-headless-shell.exe'
)

const PAGE_URL = process.argv[2] || 'http://localhost:5174/'
const OUT = process.argv[3] || path.join(REPO, 'panel-shot.png')

async function main() {
  const browser = await puppeteer.launch({
    executablePath: CHROME,
    headless: true,
    args: ['--no-sandbox', '--disable-gpu', '--window-size=1280,900'],
  })
  const page = await browser.newPage()
  await page.setViewport({ width: 1280, height: 900 })

  // 把工作流接口的 conversation_id 换成演示会话：不动用户的真实数据
  const DEMO_CONV = process.env.DEMO_CONV || 'conv_panel_demo'
  await page.setRequestInterception(true)
  page.on('request', (req) => {
    const url = req.url()
    if (url.includes('/api/workflow/') && url.includes('conversation_id=')) {
      const next = url.replace(/conversation_id=[^&]*/, `conversation_id=${DEMO_CONV}`)
      return req.continue({ url: next })
    }
    return req.continue()
  })

  const errors = []
  page.on('pageerror', (err) => errors.push(String(err)))
  page.on('console', (msg) => {
    if (msg.type() === 'error') errors.push(msg.text())
  })

  // 前端默认是聊天模式；先把模式设成 work 并指定演示会话，再打开页面
  await page.goto(PAGE_URL, { waitUntil: 'domcontentloaded', timeout: 60000 })
  await page.evaluate(() => {
    localStorage.setItem('novelchat.mode', 'work')
  })
  // 直接进群聊页：工作模式的面板只在这里出现
  const shelf = process.env.SHELF || 'shelf_c228c21f63274a33'
  await page.goto(new URL(`/group/${shelf}`, PAGE_URL).href,
    { waitUntil: 'networkidle2', timeout: 60000 })
  await new Promise((resolve) => setTimeout(resolve, 2500))
  // 前端会轮询工作流；等面板出现（最多 15s）
  try {
    await page.waitForSelector('.workflow-panel', { timeout: 15000 })
  } catch (err) {
    console.log('NO_PANEL')
    console.log('errors:', JSON.stringify(errors.slice(0, 5)))
    await page.screenshot({ path: OUT })
    await browser.close()
    return
  }

  const info = await page.evaluate(() => {
    const panel = document.querySelector('.workflow-panel')
    const body = panel.querySelector('.wf-text-body')
    const box = panel.querySelector('.wf-review textarea')
    const actions = panel.querySelector('.wf-actions')
    const rect = (el) => (el ? el.getBoundingClientRect() : null)
    const cs = box ? getComputedStyle(box) : null
    return {
      hasPanel: Boolean(panel),
      hasTextBody: Boolean(body),
      textLength: body ? body.textContent.trim().length : 0,
      textTop: rect(body)?.top ?? null,
      textBottom: rect(body)?.bottom ?? null,
      boxTop: rect(box)?.top ?? null,
      actionsTop: rect(actions)?.top ?? null,
      boxHeight: rect(box)?.height ?? null,
      boxOverflowY: cs?.overflowY ?? null,
      boxLineHeight: cs?.lineHeight ?? null,
      boxRows: box?.rows ?? null,
      order: body && box ? body.compareDocumentPosition(box) : null,
      stageTitle: panel.querySelector('.wf-stage.current .wf-name')?.textContent || '',
      summary: panel.querySelector('.wf-text-summary')?.textContent || '',
    }
  })
  console.log(JSON.stringify(info, null, 2))

  // 场景 1：默认 3 行
  await page.screenshot({ path: OUT })

  // 场景 2：输入 5 行文字 → 应变高
  const box = await page.$('.wf-review textarea')
  if (box) {
    await box.click()
    await box.type('第一行意见\n第二行意见\n第三行意见\n第四行意见\n第五行意见', { delay: 2 })
    const grown = await page.evaluate(() => {
      const el = document.querySelector('.wf-review textarea')
      const cs = getComputedStyle(el)
      return { height: el.getBoundingClientRect().height, overflowY: cs.overflowY,
               scrollHeight: el.scrollHeight }
    })
    console.log('GROWN', JSON.stringify(grown))
    await page.screenshot({ path: OUT.replace('.png', '-grown.png') })

    // 场景 3：输入 12 行 → 应封顶 7 行并出滚动条
    for (let i = 6; i <= 12; i += 1) {
      await box.type(`\n第${i}行意见`)
    }
    const capped = await page.evaluate(() => {
      const el = document.querySelector('.wf-review textarea')
      const cs = getComputedStyle(el)
      return { height: el.getBoundingClientRect().height, overflowY: cs.overflowY,
               scrollHeight: el.scrollHeight, lineHeight: cs.lineHeight }
    })
    console.log('CAPPED', JSON.stringify(capped))
    await page.screenshot({ path: OUT.replace('.png', '-capped.png') })

    // 场景 4：删到只剩一行 → 应缩回 3 行
    await page.evaluate(() => {
      const el = document.querySelector('.wf-review textarea')
      el.value = '一行'
      el.dispatchEvent(new Event('input', { bubbles: true }))
    })
    const shrunk = await page.evaluate(() => {
      const el = document.querySelector('.wf-review textarea')
      return { height: el.getBoundingClientRect().height,
               overflowY: getComputedStyle(el).overflowY }
    })
    console.log('SHRUNK', JSON.stringify(shrunk))
  } else {
    console.log('NO_TEXTAREA')
  }

  console.log('errors:', JSON.stringify(errors.slice(0, 5)))
  await browser.close()
}

main().catch((err) => {
  console.error('FATAL', err)
  process.exit(1)
})
