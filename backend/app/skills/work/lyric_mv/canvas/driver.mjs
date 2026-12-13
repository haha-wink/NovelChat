/**
 * Node 侧渲染驱动：起无头 Chrome → CDP 逐帧调 window.renderAt(t) → 落盘 → ffmpeg。
 *
 * ## 为什么要自己写 CDP 而不是用 Playwright/Puppeteer
 *
 * 这台机器上两个都没装，装一个要多 100–300MB 和一次 Chromium 下载。而 Node 24
 * 自带 `WebSocket` 和 `fetch`，直接连 Chrome 的调试端口就能用——零依赖，
 * 而且比 Playwright 少一层，启动快 200ms。
 *
 * ## 多浏览器并行
 *
 * 一个 headless Chrome 是单线程画 canvas 的。开 N 个进程各渲一段，
 * 12 核机器上 4~6 个并行最划算（再多就是抢内存带宽）。
 *
 * 用法（被 render_canvas.py 调，也可以单独跑）：
 *   node driver.mjs --plan=plan.json --out=out.mp4 --audio=song.mp3 --fps=24
 */

import { spawn, spawnSync } from 'node:child_process'
import fs from 'node:fs'
import http from 'node:http'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))

// ---------------------------------------------------------------- 参数

function parseArgs(argv) {
  const out = {}
  for (const item of argv.slice(2)) {
    const m = item.match(/^--([^=]+)(?:=(.*))?$/)
    if (!m) continue
    out[m[1]] = m[2] === undefined ? true : m[2]
  }
  return out
}

const args = parseArgs(process.argv)

const CFG = {
  plan: args.plan || '',
  out: args.out || 'out.mp4',
  audio: args.audio || '',
  fps: Number(args.fps || 24),
  width: Number(args.width || 1280),
  height: Number(args.height || 720),
  workers: Number(args.workers || 4),
  chrome: args.chrome || '',
  ffmpeg: args.ffmpeg || '',
  crf: Number(args.crf || 20),
  preset: args.preset || 'medium',
  start: Number(args.start || 0),
  duration: Number(args.duration || 0),
  audioStart: Number(args['audio-start'] || 0),
  keepFrames: Boolean(args['keep-frames']),
  frameDir: args['frame-dir'] || '',
  shots: args.shots || 'v2',
  finish: args.finish || 'film',
  style: args.style || 'vangogh',
  quiet: Boolean(args.quiet),
}

function log(...parts) {
  if (!CFG.quiet) console.error(...parts)
}

// ---------------------------------------------------------------- 静态服务

const MIME = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json; charset=utf-8',
  '.png': 'image/png',
}

/**
 * 起一个只读的本地 HTTP 服务。
 *
 * 为什么不用 file://：ES module 在 file:// 下会被 CORS 拦掉
 * （`Failed to fetch dynamically imported module`），而 http 没这问题。
 */
function startServer(root) {
  const server = http.createServer((req, res) => {
    let rel = decodeURIComponent((req.url || '/').split('?')[0])
    if (rel === '/' || rel === '') rel = '/index.html'
    const file = path.join(root, rel)
    if (!file.startsWith(root)) {
      res.writeHead(403)
      res.end('forbidden')
      return
    }
    fs.readFile(file, (err, data) => {
      if (err) {
        res.writeHead(404)
        res.end('not found')
        return
      }
      res.writeHead(200, {
        'Content-Type': MIME[path.extname(file)] || 'application/octet-stream',
        // 开发期改 JS 必须立刻生效：不缓存 + 每次进程一个新 nonce 破 ES module 缓存
        'Cache-Control': 'no-store, no-cache, must-revalidate',
      })
      res.end(data)
    })
  })
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => resolve({ server, port: server.address().port }))
  })
}

// ---------------------------------------------------------------- Chrome

function findChrome() {
  if (CFG.chrome && fs.existsSync(CFG.chrome)) return CFG.chrome
  const candidates = [
    path.join(HERE, '..', 'bin', 'chrome', 'chrome-headless-shell.exe'),
    path.join(HERE, '..', 'bin', 'chrome.exe'),
    path.join(HERE, '..', '..', 'work', 'animation', 'bin', 'chrome', 'chrome-headless-shell.exe'),
    'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
    'C:/Program Files/Google/Chrome/Application/chrome.exe',
    '/usr/bin/google-chrome',
    '/usr/bin/chromium',
  ]
  for (const item of candidates) {
    if (item && fs.existsSync(item)) return item
  }
  return ''
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

/** 起一个 headless Chrome，返回 { proc, port, ws }。 */
async function launchChrome(port, chromePath) {
  const proc = spawn(chromePath, [
    '--headless',
    '--disable-gpu',
    '--no-sandbox',
    '--hide-scrollbars',
    '--mute-audio',
    '--disable-dev-shm-usage',
    '--disable-extensions',
    '--disable-background-timer-throttling',
    '--disable-renderer-backgrounding',
    '--disable-backgrounding-occluded-windows',
    `--window-size=${CFG.width},${CFG.height}`,
    `--remote-debugging-port=${port}`,
    '--remote-allow-origins=*',
    'about:blank',
  ], { stdio: 'ignore' })

  let wsUrl = ''
  for (let i = 0; i < 120; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`)
      const info = await res.json()
      wsUrl = info.webSocketDebuggerUrl
      if (wsUrl) break
    } catch {
      /* 还没起来 */
    }
    await sleep(100)
  }
  if (!wsUrl) {
    proc.kill()
    throw new Error(`Chrome 起不来（端口 ${port}）`)
  }
  return { proc, port, wsUrl }
}

/** 一个最小的 CDP 会话。 */
class Session {
  constructor(wsUrl) {
    this.wsUrl = wsUrl
    this.id = 0
    this.pending = new Map()
  }

  async open() {
    this.ws = new WebSocket(this.wsUrl)
    await new Promise((resolve, reject) => {
      this.ws.onopen = resolve
      this.ws.onerror = reject
    })
    this.ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data)
      if (msg.id && this.pending.has(msg.id)) {
        this.pending.get(msg.id)(msg)
        this.pending.delete(msg.id)
      }
    }
    return this
  }

  send(method, params = {}, sessionId) {
    const id = ++this.id
    return new Promise((resolve) => {
      this.pending.set(id, resolve)
      this.ws.send(JSON.stringify({ id, method, params, sessionId }))
    })
  }

  async openPage(url) {
    const target = await this.send('Target.createTarget', { url: 'about:blank' })
    this.sessionId = (await this.send('Target.attachToTarget', {
      targetId: target.result.targetId,
      flatten: true,
    })).result.sessionId
    await this.send('Page.enable', {}, this.sessionId)
    await this.send('Runtime.enable', {}, this.sessionId)
    await this.send('Page.navigate', { url }, this.sessionId)
    return this.sessionId
  }

  async evaluate(expression, { awaitPromise = false, returnByValue = true } = {}) {
    const res = await this.send('Runtime.evaluate', {
      expression, awaitPromise, returnByValue,
    }, this.sessionId)
    if (res.result?.exceptionDetails) {
      const desc = res.result.exceptionDetails.exception?.description || res.result.exceptionDetails.text
      throw new Error(`页面里报错：${String(desc).slice(0, 400)}`)
    }
    return res.result?.result?.value
  }

  close() {
    try { this.ws.close() } catch { /* 忽略 */ }
  }
}

// ---------------------------------------------------------------- 编码

function runFfmpeg(framesDir, fps, outPath, audio, audioStart, duration) {
  const ff = CFG.ffmpeg && fs.existsSync(CFG.ffmpeg) ? CFG.ffmpeg : 'ffmpeg'
  const cmd = [
    '-y', '-hide_banner', '-loglevel', 'error',
    '-framerate', String(fps),
    '-i', path.join(framesDir, 'f%05d.png'),
  ]
  if (audio && fs.existsSync(audio)) {
    if (audioStart > 0) cmd.push('-ss', audioStart.toFixed(3))
    if (duration > 0) cmd.push('-t', duration.toFixed(3))
    cmd.push('-i', audio)
  }
  cmd.push(
    '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', String(CFG.crf),
    '-preset', CFG.preset, '-movflags', '+faststart',
    // 调色在这里做：canvas 里用 ctx.filter 调一次整幅要 319ms/帧，
    // ffmpeg 的 eq 是免费的
    '-vf', 'eq=contrast=1.10:brightness=0.02:saturation=1.08',
  )
  if (audio && fs.existsSync(audio)) cmd.push('-c:a', 'aac', '-b:a', '192k', '-shortest')
  cmd.push(outPath)

  const res = spawnSync(ff, cmd, { encoding: 'buffer' })
  if (res.status !== 0) {
    const detail = (res.stderr || Buffer.from('')).toString('utf8').slice(-800)
    throw new Error(`ffmpeg 失败（${res.status}）：${detail}`)
  }
}

// ---------------------------------------------------------------- 主流程

async function main() {
  const started = Date.now()
  const chromePath = findChrome()
  if (!chromePath) throw new Error('找不到 Chrome/Edge：用 --chrome= 指定，或放到 bin/chrome/')

  const planPayload = JSON.parse(fs.readFileSync(CFG.plan, 'utf8'))
  const plan = planPayload.plan || []
  const subs = planPayload.subs || []
  const total = planPayload.duration || 0
  if (!plan.length) throw new Error('分镜是空的')

  const duration = CFG.duration > 0 ? CFG.duration : (total - CFG.start)
  const totalFrames = Math.max(1, Math.round(duration * CFG.fps))

  const nonce = Date.now().toString(36)
  const { server, port: httpPort } = await startServer(HERE)
  log(`静态服务 :${httpPort}，Chrome：${path.basename(chromePath)}，`
    + `${totalFrames} 帧 @${CFG.fps}fps，${CFG.workers} 个浏览器并行`)

  const frameDir = CFG.frameDir || path.join(path.dirname(path.resolve(CFG.out)), 'frames')
  fs.rmSync(frameDir, { recursive: true, force: true })
  fs.mkdirSync(frameDir, { recursive: true })

  const workers = Math.max(1, Math.min(CFG.workers, 12))
  const per = Math.ceil(totalFrames / workers)
  let done = 0
  let lastReport = 0

  const tasks = []
  for (let w = 0; w < workers; w++) {
    const from = w * per
    const to = Math.min(totalFrames, from + per)
    if (from >= to) break
    tasks.push(runWorker(w, from, to))
  }

  async function runWorker(index, from, to) {
    const chromePort = 9500 + index * 7 + Math.floor(Math.random() * 5)
    const { proc, wsUrl } = await launchChrome(chromePort, chromePath)
    const session = await new Session(wsUrl).open()
    try {
      // 带 nonce：同一个进程里改 JS 重跑也能拿到新模块
      await session.openPage(`http://127.0.0.1:${httpPort}/index.html?v=${nonce}`)
      // 等模块加载完
      for (let i = 0; i < 200; i++) {
        const ready = await session.evaluate('Boolean(window.__ready)', { returnByValue: true })
        if (ready) break
        await sleep(50)
      }
      await session.evaluate(
        `window.setPlan(${JSON.stringify(plan)}, ${JSON.stringify(subs)}, `
        + `${JSON.stringify({ width: CFG.width, height: CFG.height, vignette: 0.2, grain: 1, shots: CFG.shots, finish: CFG.finish, style: CFG.style, fps: CFG.fps })})`,
        { returnByValue: true })

      // 注入节拍表：副歌加强 / 重拍反馈全靠它。没有就退化成「段落一样强」
      if (planPayload.beats) {
        const info = await session.evaluate(
          `window.setBeats(${JSON.stringify(planPayload.beats)})`,
          { returnByValue: true })
        if (index === 0) {
          log(`  节拍已注入：${JSON.stringify(info)}`)
        }
      }

      for (let i = from; i < to; i++) {
        const t = CFG.start + i / CFG.fps
        // 一次 evaluate 里：画 + 取 PNG（减少往返）
        const b64 = await session.evaluate(
          `(()=>{window.renderAt(${t});return window.grabPng()})()`,
          { returnByValue: true })
        fs.writeFileSync(path.join(frameDir, `f${String(i).padStart(5, '0')}.png`),
          Buffer.from(b64, 'base64'))
        done++
        const now = Date.now()
        if (now - lastReport > 1500 || done === totalFrames) {
          lastReport = now
          const elapsed = (now - started) / 1000
          const rate = done / elapsed
          const eta = (totalFrames - done) / Math.max(0.01, rate)
          log(`  帧 ${done}/${totalFrames}  ${rate.toFixed(1)} 帧/秒  剩 ${eta.toFixed(0)} 秒`)
        }
      }
    } finally {
      session.close()
      proc.kill()
    }
  }

  await Promise.all(tasks)
  const renderSeconds = (Date.now() - started) / 1000
  log(`画帧完成：${totalFrames} 帧 / ${renderSeconds.toFixed(1)} 秒`
    + `（${(renderSeconds / totalFrames * 1000).toFixed(0)}ms 一帧）`)

  const outPath = path.resolve(CFG.out)
  fs.mkdirSync(path.dirname(outPath), { recursive: true })
  log('ffmpeg 编码…')
  runFfmpeg(frameDir, CFG.fps, outPath, CFG.audio, CFG.audioStart, duration)

  if (!CFG.keepFrames) fs.rmSync(frameDir, { recursive: true, force: true })
  server.close()

  const stat = fs.statSync(outPath)
  const result = {
    ok: true,
    out: outPath,
    frames: totalFrames,
    seconds: Number(((Date.now() - started) / 1000).toFixed(1)),
    renderSeconds: Number(renderSeconds.toFixed(1)),
    bytes: stat.size,
  }
  console.log(JSON.stringify(result))
}

main().then(() => process.exit(0)).catch((err) => {
  console.log(JSON.stringify({ ok: false, error: String(err && err.message || err) }))
  process.exit(1)
})
