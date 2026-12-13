/**
 * 镜头库（Canvas 版）：一个函数 = 一个镜头（事件），签名统一 ``fn(c, t, p)``。
 *
 * ``t`` 是**全片时间**（秒），``p`` 里带 ``start`` / ``dur`` / ``local`` / ``variant``
 * 和镜头参数。每个函数必须是 t 的纯函数——并行、乱序渲染都靠这个。
 *
 * 和 lib/shots.py 的镜头一一对应，构图/情绪/事件都照抄，只换画法。
 */

const V = typeof location !== 'undefined' ? (location.search || '') : ''
const {
  mix, shade, warm, rgb, hash01, hashRange, clamp, smooth, ramp,
  rectPoints, ellipsePoints, arcPoints, hillPoints, INK, INK_SOFT, CREAM,
} = await import(`./paint.js${V}`)
const { mood } = await import(`./palette.js${V}`)
const S = await import(`./scenes.js${V}`)

// ======================================================================
// 通用小件
// ======================================================================

const pal = (p) => mood(p.mood || 'memory')

/**
 * 景别推近：把已经画好的整幅画面放大到 focus 点。
 *
 * 用在「镜头内快切」上：同一个镜头按 subIndex 换 scale，
 * 观众看到的是景别在跳（远→中→近→特写），而不是一张图挂到底。
 *
 * 为什么用画布缩放而不是重新布局：重排一次要重画所有元素（贵），
 * 缩放只复制一次位图（便宜），而且构图关系天然保持。
 */
function pushIn(c, scale, focusX = 0.5, focusY = 0.6) {
  if (!(scale > 1.001)) return
  const snapshot = document.createElement('canvas')
  snapshot.width = c.w
  snapshot.height = c.h
  snapshot.getContext('2d').drawImage(c.canvas, 0, 0)
  const ctx = c.ctx
  ctx.save()
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.clearRect(0, 0, c.w, c.h)
  const fx = c.w * focusX
  const fy = c.h * focusY
  ctx.translate(fx, fy)
  ctx.scale(scale, scale)
  ctx.translate(-fx, -fy)
  ctx.drawImage(snapshot, 0, 0)
  ctx.restore()
}

/** 按 subIndex 取景别倍率：副歌 4 档循环，主歌 2 档。 */
function subScale(p, levels = [1.0, 1.5, 2.1, 2.9]) {
  const index = Math.floor(p.subIndex || 0)
  return levels[index % levels.length]
}

function push(c, t, p, amount = 0) {
  const dur = Math.max(0.1, Number(p.dur) || 1)
  const local = Number(p.local) || 0
  return smooth(ramp(local, 0, dur * (1 + amount)))
}

/** 同一个镜头重复出现时的「变体量」：0..1，由镜头序号决定。 */
function vary(p) {
  const index = Math.floor(Number(p.variant) || 0)
  return (index * 0.6180339887) % 1
}

/** 变体决定人物站左边还是右边。 */
function side(p) {
  return vary(p) < 0.5 ? -1 : 1
}

/** 空气中的光尘：慢慢上浮，画面上立刻有「活着」的感觉。 */
function motes(c, t, opts = {}) {
  const {
    count = 26, color = [255, 246, 214], area = [0, 120, c.w, 620],
    seed = 'mote', alpha = 0.55, drift = 22,
  } = opts
  const [x0, y0, x1, y1] = area
  const ctx = c.ctx
  ctx.save()
  ctx.fillStyle = rgb(color)
  for (let i = 0; i < count; i++) {
    const bx = hashRange(`${seed}${i}x`, x0, x1)
    const by = hashRange(`${seed}${i}y`, y0, y1)
    const speed = hashRange(`${seed}${i}v`, 6, 26)
    const sway = Math.sin(t * hashRange(`${seed}${i}s`, 0.4, 1.2)
      + hash01(`${seed}${i}p`) * 6.28) * drift
    const y = y0 + ((by - y0 - t * speed) % (y1 - y0) + (y1 - y0)) % (y1 - y0)
    const r = hashRange(`${seed}${i}r`, 1, 2.8)
    const a = alpha * (0.45 + 0.55 * Math.sin(t * 0.8 + i))
    ctx.globalAlpha = clamp(a * 0.7)
    ctx.beginPath()
    ctx.arc(bx + sway, y, r, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
  for (let i = 0; i < count; i += 3) {
    const bx = hashRange(`${seed}${i}x`, x0, x1)
    const by = hashRange(`${seed}${i}y`, y0, y1)
    const speed = hashRange(`${seed}${i}v`, 6, 26)
    const sway = Math.sin(t * hashRange(`${seed}${i}s`, 0.4, 1.2)
      + hash01(`${seed}${i}p`) * 6.28) * drift
    const y = y0 + ((by - y0 - t * speed) % (y1 - y0) + (y1 - y0)) % (y1 - y0)
    c.glow(bx + sway, y, 10, color, { strength: 0.12 })
  }
}

/** 把注意力压到中心（特写镜头用）。 */
function vignetteFocus(c, center, radius, strength = 0.45) {
  if (strength <= 0.01) return
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), [24, 20, 32], {
    alpha: strength * 0.55, blur: c.h * 0.14,
  })
  c.glow(center[0], center[1], radius, [255, 250, 236], { strength: strength * 0.55 })
}

/** 背景光斑（特写/夜景用）。 */
function bokeh(c, t, opts = {}) {
  const {
    count = 14, color = [255, 236, 190], seed = 'bokeh',
    area = [0, 0, c.w, c.h], alpha = 0.35,
  } = opts
  const [x0, y0, x1, y1] = area
  for (let i = 0; i < count; i++) {
    const bx = hashRange(`${seed}${i}x`, x0, x1)
    const by = hashRange(`${seed}${i}y`, y0, y1)
    const r = hashRange(`${seed}${i}r`, 18, 64)
    const pulse = 0.6 + 0.4 * Math.sin(t * hashRange(`${seed}${i}v`, 0.3, 0.9) + i)
    c.glow(bx + Math.sin(t * 0.3 + i) * 12, by, r, color, { strength: alpha * pulse })
  }
}

// ======================================================================
// 室内布景
// ======================================================================

/** 一间屋子：后墙 + 窗 + 桌面。窗玻璃压到中调，别白到没主体。 */
function room(c, pal, opts = {}) {
  const { t = 0, horizon = 0.7, window: withWindow = true, seed = 'room', light = 1 } = opts
  const wallTop = mix(shade(pal.sky[1], 0.3), [150, 132, 116], 0.35)
  const wallLow = mix(shade(pal.ground, 0.18), [128, 104, 86], 0.3)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), wallTop, {
    alpha: 0.88, blur: 6, edge: 0, seed: `${seed}wall`,
  })
  c.poly(rectPoints(-40, c.h * 0.42, c.w + 40, c.h + 40), wallLow, {
    alpha: 0.64, blur: 8, edge: 0, seed: `${seed}wall2`,
  })

  if (withWindow) {
    const wx0 = c.w * 0.56
    const wy0 = c.h * 0.12
    const wx1 = c.w * 0.9
    const wy1 = c.h * 0.54
    const frame = shade(wallTop, 0.32)
    c.poly(rectPoints(wx0 - 12, wy0 - 12, wx1 + 12, wy1 + 12), frame, {
      alpha: 0.72, blur: 2, edge: 0.3, seed: `${seed}frame`,
    })
    c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(pal.sky[2], CREAM, 0.02), {
      alpha: 0.96, blur: 3, edge: 0.18, seed: `${seed}glass`,
    })
    c.poly(rectPoints(wx0, wy1 - (wy1 - wy0) * 0.3, wx1, wy1),
      mix(pal.hill, pal.sky[2], 0.3), {
        alpha: 0.66, blur: 6, edge: 0, seed: `${seed}out`,
      })
    c.poly(rectPoints(wx0, wy1 - (wy1 - wy0) * 0.15, wx1, wy1),
      mix(pal.hill2, pal.sky[2], 0.22), {
        alpha: 0.58, blur: 5, edge: 0, seed: `${seed}out2`,
      })
    for (const k of [0.36, 0.68]) {
      c.poly(rectPoints(wx0 + (wx1 - wx0) * k - 4, wy0, wx0 + (wx1 - wx0) * k + 4, wy1), frame, {
        alpha: 0.8, blur: 1.5, edge: 0.25, seed: `${seed}mull${k}`,
      })
    }
    c.poly(rectPoints(wx0, (wy0 + wy1) / 2 - 4, wx1, (wy0 + wy1) / 2 + 4), frame, {
      alpha: 0.8, blur: 1.5, edge: 0.25, seed: `${seed}mullh`,
    })
    c.glow(wx1, (wy0 + wy1) / 2, c.w * 0.22, pal.light, { strength: 0.18 * light })
    c.shadeArea([
      [wx0, wy1], [wx1, wy1],
      [wx1 + c.w * 0.18, c.h + 40], [wx0 - c.w * 0.14, c.h + 40],
    ], mix(pal.light, CREAM, 0.4), { alpha: 0.12 * light, blur: c.w * 0.05 })
  }

  const deskY = c.h * horizon
  c.poly(rectPoints(-40, deskY, c.w + 40, c.h + 40), mix(pal.ground2, [128, 96, 72], 0.55), {
    alpha: 0.88, blur: 4, edge: 0.16, seed: `${seed}desk`,
  })
  c.ink([[-20, deskY], [c.w + 20, deskY + 3]], shade(pal.ground2, 0.45), {
    width: 3, alpha: 0.6, t, seed: `${seed}deskedge`, taper: false,
  })
}

/** 夜里的窗：窗框 + 窗外城市灯 + 玻璃雨。 */
function windowNight(c, pal, opts = {}) {
  const { t = 0, seed = 'wn', lights = 0.9, rain = true } = opts
  // 墙只压一点点：夜戏靠「窗比墙亮」立层次，不是靠把墙涂黑。
  // 之前 shade 0.25 + alpha 0.95，整片 p50 掉到 32，画面就剩一团黑。
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(pal.sky[0], 0.10), {
    alpha: 0.92, blur: 6, edge: 0, seed: `${seed}wall`,
  })
  const wx0 = c.w * 0.06
  const wy0 = c.h * 0.06
  const wx1 = c.w * 0.94
  const wy1 = c.h * 0.74
  c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(pal.sky[1], CREAM, 0.12), {
    alpha: 0.94, blur: 3, edge: 0.15, seed: `${seed}glass`,
  })
  S.cityBlocks(c, pal, { t, horizon: 0.62, layers: 2, seed: `${seed}city`, lit: lights, lights })
  const frame = shade(pal.sky[0], 0.28)
  const k = 0.5
  c.poly(rectPoints(wx0 + (wx1 - wx0) * k - 6, wy0, wx0 + (wx1 - wx0) * k + 6, wy1), frame, {
    alpha: 0.85, blur: 1.5, edge: 0.3, seed: `${seed}mullv`,
  })
  c.poly(rectPoints(wx0, wy0 + (wy1 - wy0) * 0.52 - 6, wx1, wy0 + (wy1 - wy0) * 0.52 + 6),
    frame, { alpha: 0.85, blur: 1.5, edge: 0.3, seed: `${seed}mullh` })
  c.poly(rectPoints(wx0 - 14, wy0 - 14, wx1 + 14, wy1 + 14), frame, {
    alpha: 0.35, blur: 3, edge: 0.1, seed: `${seed}frame`,
  })
  if (rain) S.rainGlass(c, { t, alpha: 0.42, seed: `${seed}rg` })
}

/** 车厢里的窗：圆角窗框 + 外面掠过的夜色 + 玻璃反光。 */
function trainWindowFrame(c, pal, opts = {}) {
  const { t = 0, seed = 'tw', moving = 1 } = opts
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(pal.sky[0], 0.14), {
    alpha: 0.92, blur: 6, edge: 0, seed: `${seed}wall`,
  })
  const wx0 = c.w * 0.1
  const wy0 = c.h * 0.1
  const wx1 = c.w * 0.9
  const wy1 = c.h * 0.7
  c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(pal.sky[1], CREAM, 0.10), {
    alpha: 0.92, blur: 3, edge: 0.12, seed: `${seed}glass`,
  })
  // 窗外：飞过的灯带
  const ctx = c.ctx
  ctx.save()
  ctx.lineCap = 'round'
  for (let i = 0; i < 16; i++) {
    const y = wy0 + (wy1 - wy0) * hash01(`${seed}ly${i}`)
    const len = hashRange(`${seed}ll${i}`, 40, 200)
    const speed = hashRange(`${seed}lv${i}`, 0.4, 1.6) * moving
    const x = wx0 - 200 + ((hash01(`${seed}lx${i}`) * (wx1 - wx0 + 400) + t * 520 * speed)
      % (wx1 - wx0 + 400))
    ctx.globalAlpha = clamp(0.3 * (1 - Math.abs((y - (wy0 + wy1) / 2) / (wy1 - wy0))))
    ctx.strokeStyle = rgb(mix(pal.light, CREAM, 0.35))
    ctx.lineWidth = 3
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.lineTo(x + len, y - 4)
    ctx.stroke()
  }
  ctx.restore()
  c.shadeArea(rectPoints(wx0, wy1 - (wy1 - wy0) * 0.22, wx1, wy1), shade(pal.sky[0], 0.22), {
    alpha: 0.55, blur: 8,
  })
  const frame = shade(pal.sky[0], 0.3)
  c.poly(rectPoints(wx0 - 18, wy0 - 18, wx1 + 18, wy1 + 18), frame, {
    alpha: 0.6, blur: 3, edge: 0.1, seed: `${seed}frame`,
  })
  c.shadeArea([
    [wx0 + (wx1 - wx0) * 0.1, wy1], [wx0 + (wx1 - wx0) * 0.34, wy0],
    [wx0 + (wx1 - wx0) * 0.46, wy0], [wx0 + (wx1 - wx0) * 0.22, wy1],
  ], [240, 248, 255], { alpha: 0.1, blur: 10 })
  S.rainGlass(c, { t, alpha: 0.3, seed: `${seed}rg`, slant: 0.05 })
}

// ======================================================================
// 镜头
// ======================================================================

/** 片头：小镇远景 + 日出 + 歌名淡入。 */
export function shotTitle(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  S.sky(c, P, { t, horizon: 0.66, seed: 't_sky' })
  S.sun(c, [c.w * (0.62 + k * 0.05), c.h * (0.46 - k * 0.1)], c.h * 0.055, P.light, { strength: 0.85 })
  S.hills(c, P, { horizon: 0.66, layers: 2, t, seed: 't_hill' })
  S.town(c, P, { horizon: 0.645, scale: 0.7, t, lights: 0.25, seed: 't_town' })
  S.ground(c, P, { horizon: 0.66, t, seed: 't_g' })
  S.wheat(c, P, { t, horizon: 0.66, density: 110, seed: 't_w' })
  motes(c, t, { count: 20, area: [0, 120, c.w, c.h * 0.85], seed: 't_mote' })

  const fade = windowRange(t, p.start + 1.2, p.end - 0.6, 1.4)
  if (fade > 0.01) {
    c.text(c.w * 0.5, c.h * 0.3, p.title || '小镇姑娘', {
      size: c.h * 0.085, color: shade(INK, -0.05), alpha: fade * 0.92,
      halo: c.h * 0.008, haloColor: CREAM,
    })
    c.text(c.w * 0.5, c.h * 0.4, p.subtitle || '陶喆 · David Tao', {
      size: c.h * 0.036, color: INK_SOFT, alpha: fade * 0.75,
      halo: c.h * 0.004, haloColor: CREAM,
    })
  }
}

function windowRange(t, start, end, fade = 0.4) {
  if (t < start || t > end) return 0
  const rise = fade > 0 ? ramp(t, start, start + fade) : 1
  const fall = fade > 0 ? 1 - ramp(t, end - fade, end) : 1
  return Math.min(rise, fall)
}

/** 麦田牵手：两个人并肩走，手牵着，光尘和麦浪在动。 */
export function shotFieldHold(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.64
  S.sky(c, P, { t, horizon: hy, seed: 'fh_sky' })
  S.sun(c, [c.w * 0.8, c.h * 0.24], c.h * 0.05, P.light, { strength: 0.55 })
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'fh_hill' })
  S.town(c, P, { horizon: hy - 0.01, scale: 0.55, t, lights: 0.15, seed: 'fh_town' })
  S.ground(c, P, { horizon: hy, t, seed: 'fh_g' })

  const groundY = c.h * 0.9
  const girlX = c.w * (0.4 + 0.03 * k)
  const boyX = girlX + c.w * 0.115
  const h = c.h * 0.5
  const girl = S.person(c, girlX, groundY, h * 0.96, {
    kind: 'girl', facing: 1, t, pose: 'hold', seed: 'fh_girl',
    cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  const boy = S.person(c, boyX, groundY, h, {
    kind: 'boy', facing: -1, t, pose: 'hold', seed: 'fh_boy',
    hair: [44, 38, 44], cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  const hx = (girl.hand[0] + boy.hand[0]) / 2
  const hyy = (girl.hand[1] + boy.hand[1]) / 2 + c.h * 0.012
  c.ink([girl.hand, [hx, hyy], boy.hand], [150, 116, 96], {
    width: c.h * 0.014, alpha: 0.92, t, seed: 'fh_hands', taper: false,
  })
  c.blob(hx, hyy, c.h * 0.02, [246, 214, 190], {
    alpha: 0.95, blur: c.h * 0.004, seed: 'fh_hand',
  })

  S.wheat(c, P, { t, horizon: hy, density: 120, seed: 'fh_wheat' })
  motes(c, t, { count: 24, area: [0, c.h * 0.28, c.w, c.h * 0.95], seed: 'fh_mote' })
  if (k > 0.2) {
    const heartA = 0.3 * smooth(ramp(t, p.start + 0.8, p.start + 3))
    S.heart(c, [hx, hyy - c.h * 0.22], c.h * 0.1, [216, 104, 112], {
      alpha: heartA, t, seed: 'fh_heart',
    })
  }
}

/** 麦田里往前走：只拍半身，有「一直在走」的感觉。 */
export function shotFieldWalk(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.58
  S.sky(c, P, { t, horizon: hy, seed: 'fw_sky' })
  S.sun(c, [c.w * 0.22, c.h * 0.22], c.h * 0.05, P.light, { strength: 0.5 })
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'fw_hill' })
  S.ground(c, P, { horizon: hy, t, seed: 'fw_g' })
  const groundY = c.h * 1.02
  const h = c.h * 0.86
  const gx = c.w * (0.3 + 0.04 * k)
  const bx = gx + c.w * 0.2
  const girl = S.person(c, gx, groundY, h * 0.96, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'fw_girl',
    cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  const boy = S.person(c, bx, groundY, h, {
    kind: 'boy', facing: -1, t, pose: 'walk', seed: 'fw_boy',
    hair: [44, 38, 44], cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  const hx = (girl.hand[0] + boy.hand[0]) / 2
  const hyy = (girl.hand[1] + boy.hand[1]) / 2
  c.ink([girl.hand, [hx, hyy], boy.hand], [150, 116, 96], {
    width: c.h * 0.016, alpha: 0.92, t, seed: 'fw_hands', taper: false,
  })
  S.wheat(c, P, { t, horizon: hy, density: 170, seed: 'fw_w' })
  motes(c, t, { count: 20, area: [0, c.h * 0.3, c.w, c.h], seed: 'fw_mote' })
}

/** 麦田仰头看星星：地平线压低，天上星子在长，女孩抬头。 */
export function shotFieldStars(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.78
  S.sky(c, P, { t, horizon: hy, seed: 'fs_sky' })
  S.stars(c, {
    t, count: 90, area: [0, 0, c.w, c.h * 0.58], seed: 'fs_star',
    alpha: 0.85 * smooth(ramp(t, p.start, p.start + 4)),
  })
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'fs_hill' })
  S.ground(c, P, { horizon: hy, t, seed: 'fs_g' })
  S.wheat(c, P, { t, horizon: hy, density: 90, seed: 'fs_w' })
  S.person(c, c.w * (0.34 + 0.02 * k), c.h * 0.96, c.h * 0.46, {
    kind: 'girl', facing: 1, t, pose: 'look_up', seed: 'fs_girl',
    cloth: [206, 128, 112], hair: [62, 44, 50], look: -0.3,
  })
  motes(c, t, { count: 18, area: [0, c.h * 0.2, c.w, c.h * 0.9], seed: 'fs_mote' })
}

/** 女孩特写：害羞低头，腮红，背景是糊掉的麦田光斑。 */
export function shotGirlClose(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), mix(P.sky[2], CREAM, 0.25), {
    alpha: 0.9, blur: 8, edge: 0, seed: 'gc_bg',
  })
  c.poly(rectPoints(-40, c.h * 0.55, c.w + 40, c.h + 40), mix(P.ground, CREAM, 0.3), {
    alpha: 0.75, blur: 10, edge: 0, seed: 'gc_bg2',
  })
  bokeh(c, t, { count: 16, seed: 'gc_bokeh', alpha: 0.3, area: [0, 0, c.w, c.h * 0.75] })
  S.wheat(c, P, { t, horizon: 0.55, density: 60, seed: 'gc_w' })

  const headR = c.h * 0.3
  const cx = c.w * (0.5 + 0.012 * k)
  const cy = c.h * 0.56
  c.poly([
    [cx - headR * 1.9, c.h + 40], [cx + headR * 1.9, c.h + 40],
    [cx + headR * 1.35, cy + headR * 0.72], [cx - headR * 1.35, cy + headR * 0.72],
  ], [206, 128, 112], {
    alpha: 0.85, blur: headR * 0.1, edge: 0.16, wobble: headR * 0.05, seed: 'gc_shoulder',
  })
  c.blob(cx, cy + headR * 0.05, headR * 1.22, [62, 44, 50], {
    alpha: 0.95, blur: headR * 0.06, seed: 'gc_hairback', wobble: 0.05, squash: 1.06,
  })
  for (const sd of [-1, 1]) {
    c.poly([
      [cx + sd * headR * 0.98, cy - headR * 0.3],
      [cx + sd * headR * 1.3, cy + headR * 1.1],
      [cx + sd * headR * 1.05, cy + headR * 1.85],
      [cx + sd * headR * 0.55, cy + headR * 0.6],
    ], [62, 44, 50], {
      alpha: 0.92, blur: headR * 0.05, edge: 0.14, seed: `gc_hairside${sd}`,
    })
  }
  c.blob(cx, cy, headR, [248, 220, 198], {
    alpha: 0.98, blur: headR * 0.04, seed: 'gc_face', wobble: 0.03, squash: 1.05,
  })
  c.poly([
    [cx - headR * 1.04, cy - headR * 0.2],
    [cx - headR * 0.9, cy - headR * 0.95],
    [cx, cy - headR * 1.16],
    [cx + headR * 0.9, cy - headR * 0.95],
    [cx + headR * 1.04, cy - headR * 0.16],
    [cx + headR * 0.44, cy - headR * 0.4],
    [cx + headR * 0.04, cy - headR * 0.52],
    [cx - headR * 0.46, cy - headR * 0.36],
  ], [62, 44, 50], {
    alpha: 0.96, blur: headR * 0.03, edge: 0.16, seed: 'gc_fringe',
  })
  const eyeY = cy + headR * 0.16
  for (const sd of [-1, 1]) {
    const ex = cx + sd * headR * 0.4
    const blink = Math.sin(t * 1.4 + (sd < 0 ? 0 : 1.7)) > 0.93 ? 0.2 : 1
    if (blink < 0.4) {
      c.ink([[ex - headR * 0.12, eyeY], [ex + headR * 0.12, eyeY]], INK, {
        width: headR * 0.045, alpha: 0.9, t, seed: `gc_blink${sd}`, boil: headR * 0.006, taper: false,
      })
    } else {
      c.ink(arcPoints(ex, eyeY, headR * 0.15, headR * 0.1, 0.15 * Math.PI, 0.85 * Math.PI, 8), INK, {
        width: headR * 0.04, alpha: 0.88, t, seed: `gc_lid${sd}`, boil: headR * 0.006,
      })
      c.blob(ex, eyeY + headR * 0.02, headR * 0.07, INK, {
        alpha: 0.85, blur: headR * 0.008, seed: `gc_pupil${sd}`, wobble: 0, edge: 0,
      })
    }
  }
  const blush = 0.34 + 0.1 * Math.sin(t * 1.0)
  for (const sd of [-1, 1]) {
    c.blob(cx + sd * headR * 0.58, cy + headR * 0.42, headR * 0.2, [236, 156, 152], {
      alpha: blush, blur: headR * 0.05, seed: `gc_blush${sd}`, wobble: 0.08, edge: 0,
    })
  }
  c.ink(arcPoints(cx, cy + headR * 0.56, headR * 0.16, headR * 0.1, 0.2 * Math.PI, 0.8 * Math.PI, 6),
    [158, 88, 88], {
      width: headR * 0.028, alpha: 0.7, t, seed: 'gc_mouth', boil: headR * 0.005,
    })
  vignetteFocus(c, [cx, cy], c.h * 0.34, 0.35)
}

/** 录取通知单：屋里，桌上那张纸，手伸过来拿起它。 */
export function shotLetter(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  room(c, P, { t, horizon: 0.72, window: true, seed: 'lt', light: 1 })
  const cx = c.w * 0.34
  const cy = c.h * 0.78
  const size = c.h * 0.13
  c.shadeArea(rectPoints(cx - size * 1.05, cy + size * 0.42, cx + size * 1.05, cy + size * 0.72),
    [40, 30, 30], { alpha: 0.18, blur: 10 })
  S.envelope(c, [cx, cy], size, { t, paperColor: [252, 247, 234], inkColor: INK, alpha: 1, seed: 'lt_env' })

  const reach = smooth(ramp(p.local, 0.6, 2.6))
  if (reach > 0.01) {
    const hx = c.w * (0.66 - 0.3 * reach)
    const hy = c.h * (0.94 - 0.12 * reach)
    c.poly([
      [hx + c.w * 0.1, c.h + 40], [hx + c.w * 0.02, hy + c.h * 0.03],
      [hx - c.w * 0.03, hy], [hx + c.w * 0.06, c.h + 40],
    ], [132, 148, 176], {
      alpha: 0.9, blur: c.h * 0.012, edge: 0.2, seed: 'lt_sleeve',
    })
    c.blob(hx - c.w * 0.005, hy, c.h * 0.045, [246, 214, 190], {
      alpha: 0.95, blur: c.h * 0.01, seed: 'lt_hand', squash: 0.82,
    })
  }
  motes(c, t, { count: 14, area: [c.w * 0.4, c.h * 0.1, c.w, c.h * 0.7], seed: 'lt_mote', alpha: 0.45 })
}

/** 男孩特写：手里捏着通知单，眉头是皱的。 */
export function shotBoyClose(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), mix(P.sky[1], CREAM, 0.45), {
    alpha: 0.9, blur: 8, edge: 0, seed: 'bc_bg',
  })
  c.poly(rectPoints(-40, c.h * 0.6, c.w + 40, c.h + 40), mix(P.ground, CREAM, 0.3), {
    alpha: 0.7, blur: 10, edge: 0, seed: 'bc_bg2',
  })
  bokeh(c, t, { count: 12, seed: 'bc_bokeh', alpha: 0.24 })

  const headR = c.h * 0.28
  const cx = c.w * (0.46 + 0.01 * k)
  const cy = c.h * 0.5
  c.poly([
    [cx - headR * 2, c.h + 40], [cx + headR * 2, c.h + 40],
    [cx + headR * 1.45, cy + headR * 0.78], [cx - headR * 1.45, cy + headR * 0.78],
  ], [132, 148, 176], {
    alpha: 0.88, blur: headR * 0.1, edge: 0.16, seed: 'bc_shoulder',
  })
  c.ink([
    [cx - headR * 0.42, cy + headR * 0.8], [cx, cy + headR * 1.16],
    [cx + headR * 0.42, cy + headR * 0.8],
  ], shade([132, 148, 176], 0.45), {
    width: headR * 0.035, alpha: 0.55, t, seed: 'bc_collar',
  })
  c.blob(cx, cy - headR * 0.1, headR * 1.1, [44, 38, 44], {
    alpha: 0.95, blur: headR * 0.05, seed: 'bc_hair', wobble: 0.05, squash: 0.98,
  })
  c.blob(cx, cy, headR, [244, 214, 190], {
    alpha: 0.98, blur: headR * 0.04, seed: 'bc_face', wobble: 0.03, squash: 1.06,
  })
  c.poly([
    [cx - headR * 1.02, cy - headR * 0.3],
    [cx - headR * 0.86, cy - headR * 1.0],
    [cx, cy - headR * 1.14],
    [cx + headR * 0.86, cy - headR * 1.0],
    [cx + headR * 1.02, cy - headR * 0.26],
    [cx + headR * 0.5, cy - headR * 0.52],
    [cx - headR * 0.16, cy - headR * 0.66],
    [cx - headR * 0.66, cy - headR * 0.48],
  ], [44, 38, 44], {
    alpha: 0.96, blur: headR * 0.03, edge: 0.16, seed: 'bc_fringe',
  })
  for (const sd of [-1, 1]) {
    const ex = cx + sd * headR * 0.4
    const browY = cy - headR * 0.14
    c.ink([
      [ex - headR * 0.18, browY + (sd < 0 ? headR * 0.03 : 0)],
      [ex + headR * 0.16, browY - (sd < 0 ? headR * 0.03 : 0)],
    ], [60, 46, 48], {
      width: headR * 0.038, alpha: 0.8, t, seed: `bc_brow${sd}`, boil: headR * 0.005, taper: false,
    })
    c.blob(ex, cy + headR * 0.1, headR * 0.075, INK, {
      alpha: 0.88, blur: headR * 0.008, seed: `bc_eye${sd}`, wobble: 0, edge: 0,
    })
    c.blob(ex - headR * 0.02, cy + headR * 0.075, headR * 0.026, [255, 250, 240], {
      alpha: 0.8, blur: headR * 0.004, seed: `bc_hl${sd}`, wobble: 0, edge: 0,
    })
  }
  c.ink([
    [cx - headR * 0.16, cy + headR * 0.56], [cx, cy + headR * 0.545],
    [cx + headR * 0.16, cy + headR * 0.56],
  ], [150, 88, 88], {
    width: headR * 0.03, alpha: 0.75, t, seed: 'bc_mouth', boil: headR * 0.005,
  })

  if (p.paper !== false) {
    const px = c.w * 0.8
    const py = c.h * 0.86
    c.poly([
      [px - c.w * 0.16, py], [px + c.w * 0.14, py - c.h * 0.04],
      [px + c.w * 0.16, c.h + 40], [px - c.w * 0.14, c.h + 40],
    ], [252, 247, 234], {
      alpha: 0.95, blur: 3, edge: 0.22, wobble: 3, seed: 'bc_paper',
    })
    c.ink([[px - c.w * 0.1, py + c.h * 0.05], [px + c.w * 0.06, py + c.h * 0.035]],
      [180, 170, 160], { width: 3, alpha: 0.5, t, seed: 'bc_paperline', taper: false })
  }
  vignetteFocus(c, [cx, cy], c.h * 0.34, 0.32)
}

/** 两个人背对镜头，望着小镇。 */
/**
 * 两个人背对镜头，望着小镇。
 *
 * 副歌里会被切成多个子镜头（``p.subIndex``）：远景 → 中景 → 近景 → 特写，
 * 每 2 拍换一次。之前整段 13 秒都是同一个大远景，观众第 5 秒就没新东西了。
 */
export function shotTwoBacks(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const sub = Math.floor(p.subIndex || 0)
  // 0=远景 1=中景 2=近景 3=特写 循环
  const scale = subScale(p)
  const hy = 0.62
  S.sky(c, P, { t, horizon: hy, seed: 'tb_sky' })
  S.sun(c, [c.w * 0.24, c.h * 0.22], c.h * 0.048, P.light, { strength: 0.65 })
  S.hills(c, P, { horizon: hy, layers: 3, t, seed: 'tb_hill' })
  S.town(c, P, { horizon: hy - 0.005, scale: 0.62, t, lights: 0.35, seed: 'tb_town' })
  S.ground(c, P, { horizon: hy, t, seed: 'tb_g' })

  const groundY = c.h * 0.92
  const h = c.h * 0.44
  const beatKick = p.beat ? p.beat.pulse : 0
  // 重拍时两个人往中间靠一点（看得见的动作）
  const lean = beatKick * 0.012
  S.person(c, c.w * (0.42 + 0.02 * k + lean), groundY, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'tb_girl', cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  S.person(c, c.w * (0.56 + 0.02 * k - lean), groundY, h, {
    kind: 'boy', facing: -1, t, seed: 'tb_boy', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  S.wheat(c, P, { t, horizon: hy, density: 100, seed: 'tb_w' })
  motes(c, t, { count: 16, area: [0, c.h * 0.3, c.w, c.h * 0.9], seed: 'tb_mote', alpha: 0.4 })

  // 景别跳：在人物画完之后推近，这样人物跟着放大（近景/特写）
  pushIn(c, scale, 0.5, 0.62)
}

/** 男孩一个人站着，女孩的背影越走越远。 */
export function shotBoyAlone(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.66
  S.sky(c, P, { t, horizon: hy, seed: 'ba_sky' })
  S.sun(c, [c.w * 0.86, c.h * 0.34], c.h * 0.055, P.light, { strength: 0.7 })
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'ba_hill' })
  S.ground(c, P, { horizon: hy, t, seed: 'ba_g' })

  const groundY = c.h * 0.94
  const away = smooth(ramp(p.local, 0, Math.max(1, p.dur * 0.9)))
  const girlH = c.h * (0.3 - 0.2 * away)
  const girlX = c.w * (0.66 + 0.16 * away)
  const girlY = groundY - (groundY - c.h * hy) * away * 0.55
  S.person(c, girlX, girlY, girlH, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'ba_girl',
    cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  S.person(c, c.w * 0.34, groundY + c.h * 0.02, c.h * 0.58, {
    kind: 'boy', facing: 1, t, seed: 'ba_boy', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  S.wheat(c, P, { t, horizon: hy, density: 110, seed: 'ba_w' })
  const lift = Math.sin(clamp01(p.local / Math.max(0.5, p.dur)) * Math.PI) * 0.6
  if (lift > 0.05) {
    c.ink([
      [c.w * 0.34 + c.w * 0.028, c.h * 0.62],
      [c.w * 0.34 + c.w * 0.045, c.h * (0.58 - 0.06 * lift)],
      [c.w * 0.34 + c.w * 0.05, c.h * (0.56 - 0.09 * lift)],
    ], [214, 172, 148], {
      width: c.h * 0.012, alpha: 0.85 * lift, t, seed: 'ba_hand', taper: false,
    })
  }
  motes(c, t, { count: 14, area: [0, c.h * 0.3, c.w, c.h * 0.9], seed: 'ba_mote', alpha: 0.35 })
}

const clamp01 = (v) => (v < 0 ? 0 : v > 1 ? 1 : v)

/** 夜里的星空，男孩仰着头；流星偶尔划过。 */
export function shotNightStars(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const sd = side(p)
  const hy = 0.8
  S.sky(c, P, { t, horizon: hy, seed: 'ns_sky' })
  S.stars(c, { t, count: 130, area: [0, 0, c.w, c.h * 0.66], seed: 'ns_star', alpha: 0.9 })
  S.moon(c, [c.w * (sd > 0 ? 0.78 : 0.2), c.h * 0.18], c.h * 0.052, [250, 240, 208], { strength: 0.9 })
  for (let i = 0; i < 2; i++) {
    const period = 6 + i * 3
    const phase = ((t - p.start) % period) / period
    if (phase < 0.22) {
      const prog = phase / 0.22
      const sx = c.w * (0.2 + 0.55 * prog + i * 0.1)
      const sy = c.h * (0.1 + 0.22 * prog)
      c.ink([[sx - c.w * 0.09, sy - c.h * 0.05], [sx, sy]], [255, 250, 226], {
        width: 3, alpha: 0.75 * (1 - prog), t, seed: `ns_meteor${i}`, boil: 0.3, taper: false,
      })
      c.glow(sx, sy, c.h * 0.05, [255, 250, 226], { strength: 0.35 * (1 - prog) })
    }
  }
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'ns_hill' })
  S.ground(c, P, { horizon: hy, t, seed: 'ns_g' })
  const px = c.w * ((sd > 0 ? 0.3 : 0.7) + 0.015 * k * sd)
  S.person(c, px, c.h * 0.98, c.h * 0.48, {
    kind: 'boy', facing: sd > 0 ? 1 : -1, t, pose: 'look_up', seed: 'ns_boy',
    hair: [44, 38, 44], cloth: [120, 136, 168], cloth2: [76, 84, 110], look: -0.25,
  })
  motes(c, t, { count: 16, area: [0, c.h * 0.2, c.w, c.h * 0.95], seed: 'ns_mote', alpha: 0.4 })
}

/** 大城市白天：楼很高，人很小，女孩拖着箱子往前走。 */
export function shotCityWalk(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.64
  S.sky(c, P, { t, horizon: hy, seed: 'cw_sky' })
  S.cityBlocks(c, P, { t, horizon: hy, layers: 3, seed: 'cw_city', lit: 0.35 })
  S.ground(c, P, { horizon: hy, t, seed: 'cw_g' })

  const roadY = c.h * 0.8
  c.poly([
    [-40, roadY], [c.w + 40, roadY - c.h * 0.02],
    [c.w + 40, c.h + 40], [-40, c.h + 40],
  ], [74, 72, 78], { alpha: 0.88, blur: 4, edge: 0.12, seed: 'cw_road' })
  const ctx = c.ctx
  ctx.save()
  ctx.fillStyle = rgb([216, 210, 196])
  ctx.globalAlpha = 0.55
  for (let i = 0; i < 7; i++) {
    const x = c.w * (i / 6.5) - c.w * 0.05 + (t * 26) % (c.w * 0.16)
    ctx.fillRect(x, c.h * 0.93, c.w * 0.055, c.h * 0.015)
  }
  ctx.restore()

  c.poly([
    [-40, hy + c.h * 0.02], [c.w + 40, hy + c.h * 0.02],
    [c.w + 40, roadY + c.h * 0.01], [-40, roadY + c.h * 0.01],
  ], mix(P.ground, [170, 162, 152], 0.45), { alpha: 0.86, blur: 5, edge: 0.12, seed: 'cw_walk' })

  // 前景：左边的楼角 + 路牌（框住画面，压出暗部）
  c.poly([
    [-40, -40], [c.w * 0.075, -40], [c.w * 0.055, c.h + 40], [-40, c.h + 40],
  ], shade(P.build[2], 0.35), { alpha: 0.95, blur: 3, edge: 0.14, seed: 'cw_fgL' })
  const poleX = c.w * 0.9
  c.poly(rectPoints(poleX - c.w * 0.007, c.h * 0.16, poleX + c.w * 0.007, c.h + 40),
    [66, 62, 68], { alpha: 0.92, blur: 2, edge: 0.25, seed: 'cw_pole' })
  c.poly(rectPoints(poleX - c.w * 0.055, c.h * 0.16, poleX + c.w * 0.055, c.h * 0.235),
    [196, 88, 80], { alpha: 0.9, blur: 2, edge: 0.3, wobble: 1.5, seed: 'cw_sign' })

  const groundY = c.h * 0.9
  for (let i = 0; i < 7; i++) {
    const px = c.w * (0.13 + 0.115 * i) + Math.sin(t * 0.4 + i) * 12
    S.person(c, px, c.h * 0.855, c.h * 0.17, {
      kind: i % 2 ? 'boy' : 'girl', facing: i % 2 ? 1 : -1, t, pose: 'walk',
      seed: `cw_crowd${i}`, cloth: [122, 124, 132], cloth2: [96, 98, 106],
      hair: [60, 56, 62], skin: [226, 206, 190], alpha: 0.7, outline: false,
    })
  }

  const gx = c.w * (0.34 + 0.09 * k)
  S.person(c, gx, groundY, c.h * 0.5, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'cw_girl',
    cloth: [212, 118, 104], hair: [52, 38, 44],
  })
  const bx = gx + c.w * 0.052
  const by = groundY - c.h * 0.02
  c.poly(rectPoints(bx - c.w * 0.03, by - c.h * 0.16, bx + c.w * 0.03, by), [150, 96, 78], {
    alpha: 0.92, blur: 3, edge: 0.28, wobble: 2, seed: 'cw_case',
  })
  c.ink([[bx, by - c.h * 0.16], [bx + c.w * 0.004, by - c.h * 0.215]], [96, 66, 56], {
    width: c.h * 0.008, alpha: 0.8, t, seed: 'cw_handle', taper: false,
  })
  c.shadeArea([
    [c.w * 0.6, hy], [c.w * 0.68, 0], [c.w * 0.76, 0], [c.w * 0.68, hy],
  ], [255, 250, 236], { alpha: 0.1, blur: 12 })
}

/** 城市夜里，窗边的女孩；窗外是整片灯。 */
export function shotCityWindow(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  windowNight(c, P, { t, seed: 'cwn', lights: 0.85, rain: true })
  S.person(c, c.w * (0.24 + 0.01 * k), c.h * 0.92, c.h * 0.56, {
    kind: 'girl', facing: 1, t, seed: 'cwn_girl',
    cloth: [96, 100, 128], hair: [50, 40, 46], alpha: 0.95,
  })
  c.shadeArea(rectPoints(0, 0, c.w * 0.3, c.h), shade(P.sky[0], 0.2), { alpha: 0.22, blur: 14 })
  c.glow(c.w * 0.5, c.h * 0.3, c.w * 0.3, P.light, { strength: 0.22 })
}

/** 火车站：火车进站，月台上两个人。 */
export function shotStation(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  S.trainStationBg(c, P, { t, night: false, seed: 'st' })
  const arrive = smooth(ramp(p.local, 0, Math.max(1, p.dur * 0.75)))
  const tx = c.w * (0.95 - 0.62 * arrive)
  S.train(c, { t, x: tx, y: c.h * 0.735, scale: (c.h / 720) * 0.95, body: [84, 96, 116], seed: 'st_train', smoke: 0.9 })
  S.platform(c, P, { horizon: 0.82, t, lamps: 3, lampLight: 1 })

  const groundY = c.h * 0.965
  const boy = S.person(c, c.w * 0.3, groundY, c.h * 0.52, {
    kind: 'boy', facing: 1, t, seed: 'st_boy', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  const girlX = c.w * (0.62 + 0.1 * arrive)
  S.person(c, girlX, groundY, c.h * 0.48, {
    kind: 'girl', facing: -1, t, seed: 'st_girl', cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  c.glow((boy.head[0] + girlX) / 2, c.h * 0.6, c.h * 0.22, P.light, { strength: 0.2 })
}

/** 夜里的车站：雨、灯、冒烟的火车头。 */
export function shotStationNight(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  S.trainStationBg(c, P, { t, night: true, seed: 'sn' })
  S.train(c, {
    t, x: c.w * (0.42 - 0.04 * k), y: c.h * 0.735, scale: (c.h / 720) * 0.95,
    body: [52, 60, 78], seed: 'sn_train', smoke: 1.2,
  })
  S.platform(c, P, { horizon: 0.82, t, lamps: 3, lampLight: 1.15 })
  c.rain({ t, count: 110, alpha: 0.45, seed: 'sn_rain' })
  S.person(c, c.w * 0.26, c.h * 0.965, c.h * 0.52, {
    kind: 'boy', facing: 1, t, seed: 'sn_boy', hair: [40, 36, 42],
    cloth: [84, 96, 124], cloth2: [56, 62, 86], alpha: 0.96,
  })
  c.glow(c.w * 0.26, c.h * 0.62, c.h * 0.2, P.light, { strength: 0.18 })
}

/** 车窗：外面下着雨，玻璃里是她的脸。 */
export function shotTrainWindow(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  trainWindowFrame(c, P, { t, seed: 'tw', moving: 1 })
  const ghost = 0.3 + 0.1 * Math.sin(t * 0.8)
  S.person(c, c.w * (0.34 + 0.01 * k), c.h * 0.88, c.h * 0.62, {
    kind: 'girl', facing: 1, t, seed: 'tw_ghost',
    cloth: [140, 120, 130], hair: [60, 48, 54], skin: [240, 216, 200],
    alpha: ghost, outline: false,
  })
  c.shadeArea(rectPoints(c.w * 0.1, c.h * 0.1, c.w * 0.9, c.h * 0.7), [226, 232, 240], {
    alpha: 0.1, blur: 20,
  })
  c.glow(c.w * 0.5, c.h * 0.3, c.w * 0.26, [255, 240, 200], { strength: 0.18 })
}

/** 星空里，星子连成一个小镇的轮廓，再收成一朵花。 */
export function shotConstellation(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const v = vary(p)
  S.sky(c, P, { t, horizon: 0.88, seed: 'co_sky' })
  S.stars(c, { t, count: 150, area: [0, 0, c.w, c.h * 0.82], seed: 'co_star', alpha: 0.9 })
  S.moon(c, [c.w * (0.16 + 0.1 * v), c.h * 0.16], c.h * 0.04, [250, 240, 208], { strength: 0.75 })

  const baseX = 0.38 + 0.1 * v
  const pts = [
    [baseX, 0.52], [baseX + 0.1, 0.4], [baseX + 0.2, 0.52],
    [baseX + 0.2, 0.66], [baseX, 0.66], [baseX, 0.52], [baseX + 0.1, 0.3],
  ]
  const draw = smooth(ramp(p.local, 1.2, Math.max(2, p.dur * 0.7)))
  const scaled = pts.map(([x, y]) => [c.w * x, c.h * y])
  for (let i = 0; i < pts.length - 1; i++) {
    const seg = smooth(ramp(draw, i / (pts.length - 1), (i + 1) / (pts.length - 1)))
    if (seg <= 0.01) continue
    const a = scaled[i]
    const b = scaled[i + 1]
    const end = [a[0] + (b[0] - a[0]) * seg, a[1] + (b[1] - a[1]) * seg]
    c.ink([a, end], [255, 246, 214], {
      width: 2.2, alpha: 0.55 * draw, t, seed: `co_line${i}`, boil: 0.4, taper: false,
    })
  }
  scaled.forEach(([x, y], i) => {
    c.glow(x, y, c.h * 0.055, [255, 250, 226], { strength: 0.45 * draw })
    c.blob(x, y, c.h * 0.008, [255, 252, 236], {
      alpha: 0.95 * draw, blur: 2.5, seed: `co_node${i}`, wobble: 0.05, edge: 0,
    })
  })

  const bloom = smooth(ramp(p.local, Math.max(1, p.dur * 0.72), p.dur * 0.98))
  if (bloom > 0.02) {
    const cx = c.w * (0.44 + 0.12 * v)
    const cy = c.h * 0.5
    for (let i = 0; i < 6; i++) {
      const angle = (i / 6) * Math.PI * 2 + t * 0.1
      const r = c.h * 0.1 * bloom
      c.blob(cx + Math.cos(angle) * r, cy + Math.sin(angle) * r, c.h * 0.045 * bloom,
        [255, 236, 214], { alpha: 0.55 * bloom, blur: c.h * 0.012, seed: `co_petal${i}`, wobble: 0.1 })
    }
    c.glow(cx, cy, c.h * 0.16, [255, 240, 200], { strength: 0.35 * bloom })
    c.blob(cx, cy, c.h * 0.03 * bloom, [255, 214, 140], {
      alpha: 0.85 * bloom, blur: c.h * 0.008, seed: 'co_core',
    })
  }
}

/** 归乡：麦田里两个人终于站在一起，太阳落下去。 */
export function shotHomeReturn(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.64
  S.sky(c, P, { t, horizon: hy, seed: 'hr_sky' })
  S.sun(c, [c.w * (0.52 + 0.02 * k), c.h * (0.44 + 0.05 * k)], c.h * 0.062, P.light, { strength: 0.95 })
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'hr_hill' })
  S.town(c, P, { horizon: hy - 0.008, scale: 0.6, t, lights: 0.5, seed: 'hr_town' })
  S.ground(c, P, { horizon: hy, t, seed: 'hr_g' })

  const groundY = c.h * 0.93
  const h = c.h * 0.44
  const close = smooth(ramp(p.local, 0, Math.max(1.5, p.dur * 0.55)))
  const gx = c.w * (0.34 + 0.055 * close)
  const bx = c.w * (0.66 - 0.055 * close)
  const girl = S.person(c, gx, groundY, h * 0.96, {
    kind: 'girl', facing: 1, t, pose: 'hold', seed: 'hr_girl',
    cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  const boy = S.person(c, bx, groundY, h, {
    kind: 'boy', facing: -1, t, pose: 'hold', seed: 'hr_boy',
    hair: [44, 38, 44], cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  if (close > 0.6) {
    const hx = (girl.hand[0] + boy.hand[0]) / 2
    const hyy = (girl.hand[1] + boy.hand[1]) / 2 + c.h * 0.01
    c.ink([girl.hand, [hx, hyy], boy.hand], [150, 116, 96], {
      width: c.h * 0.013, alpha: 0.9 * close, t, seed: 'hr_hands', taper: false,
    })
    c.blob(hx, hyy, c.h * 0.019, [246, 214, 190], {
      alpha: 0.95 * close, blur: c.h * 0.004, seed: 'hr_hand',
    })
  }
  S.wheat(c, P, { t, horizon: hy, density: 130, seed: 'hr_w' })
  motes(c, t, { count: 30, area: [0, c.h * 0.2, c.w, c.h * 0.95], seed: 'hr_mote', alpha: 0.6, drift: 30 })
}

/** 尾奏：麦田空镜，天色慢慢暗下来，字淡出。 */
export function shotOutro(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  const hy = 0.66
  S.sky(c, P, { t, horizon: hy, seed: 'ot_sky' })
  S.sun(c, [c.w * 0.7, c.h * 0.5], c.h * 0.055, P.light, { strength: 0.8 })
  S.stars(c, { t, count: 60, area: [0, 0, c.w, c.h * 0.42], seed: 'ot_star', alpha: 0.5 })
  S.hills(c, P, { horizon: hy, layers: 2, t, seed: 'ot_hill' })
  S.town(c, P, { horizon: hy - 0.006, scale: 0.6, t, lights: 0.6, seed: 'ot_town' })
  S.ground(c, P, { horizon: hy, t, seed: 'ot_g' })
  S.wheat(c, P, { t, horizon: hy, density: 140, seed: 'ot_w' })

  const groundY = c.h * 0.93
  const gx = c.w * (0.46 + 0.02 * k)
  const bx = gx + c.w * 0.085
  const h = c.h * 0.36
  const girl = S.person(c, gx, groundY, h * 0.96, {
    kind: 'girl', facing: 1, t, pose: 'hold', seed: 'ot_girl',
    cloth: [206, 128, 112], hair: [62, 44, 50],
  })
  const boy = S.person(c, bx, groundY, h, {
    kind: 'boy', facing: -1, t, pose: 'hold', seed: 'ot_boy',
    hair: [44, 38, 44], cloth: [132, 148, 176], cloth2: [84, 92, 118],
  })
  const hx = (girl.hand[0] + boy.hand[0]) / 2
  const hyy = (girl.hand[1] + boy.hand[1]) / 2 + c.h * 0.008
  c.ink([girl.hand, [hx, hyy], boy.hand], [150, 116, 96], {
    width: c.h * 0.011, alpha: 0.9, t, seed: 'ot_hands', taper: false,
  })
  motes(c, t, { count: 26, area: [0, c.h * 0.2, c.w, c.h * 0.95], seed: 'ot_mote', alpha: 0.55 })

  const fade = 1 - smooth(ramp(p.local, p.dur * 0.7, p.dur))
  if (fade > 0.01) {
    c.text(c.w * 0.5, c.h * 0.2, p.outro || '小镇姑娘', {
      size: c.h * 0.062, color: shade(INK, -0.02), alpha: fade * 0.75,
      halo: c.h * 0.006, haloColor: CREAM,
    })
  }
}

//: 镜头名 → 函数
export const SHOTS = {
  title: shotTitle,
  field_hold: shotFieldHold,
  field_walk: shotFieldWalk,
  field_stars: shotFieldStars,
  girl_close: shotGirlClose,
  letter: shotLetter,
  boy_close: shotBoyClose,
  two_backs: shotTwoBacks,
  boy_alone: shotBoyAlone,
  night_stars: shotNightStars,
  city_walk: shotCityWalk,
  city_window: shotCityWindow,
  station: shotStation,
  station_night: shotStationNight,
  train_window: shotTrainWindow,
  office: shotOffice,
  constellation: shotConstellation,
  home_return: shotHomeReturn,
  outro: shotOutro,
}

/** 落地窗前的办公室：她现在是大经理了。 */
export function shotOffice(c, t, p) {
  const P = pal(p)
  const k = push(c, t, p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.12), {
    alpha: 0.94, blur: 6, edge: 0, seed: 'of_wall',
  })
  const wx0 = c.w * 0.05
  const wy0 = c.h * 0.05
  const wx1 = c.w * 0.95
  const wy1 = c.h * 0.78
  // 玻璃外是「整城灯火」：底子要深，灯才亮得起来；同时给一层暖色底，
  // 不然整片是青的，看不出「成了大经理」那种金碧辉煌。
  // 窗外：先铺深底，再画楼群 + 一片灯海（灯是这块画面的暖色重心）
  c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(shade(P.sky[1], 0.42), [96, 78, 54], 0.28), {
    alpha: 0.98, blur: 3, edge: 0.14, seed: 'of_glass',
  })
  // 城市天际线要**铺满整块窗**：cityBlocks 的 horizon 是楼群的「地平线」，
  // 窗外可视范围是 0.05–0.78，地平线放 0.70 会让楼群挤在下面一小条，
  // 上半截空着就是一片深蓝（std 只有 20 就是这么来的）。
  S.cityBlocks(c, P, { t, horizon: 0.86, layers: 3, seed: 'of_city', lit: 0.94, lights: 1.0 })
  // 天际线以上：远处的城市光雾（越远越亮），把上半截填出层次
  c.shadeArea(rectPoints(wx0, wy0, wx1, c.h * 0.52), mix(P.light, [255, 190, 120], 0.5), {
    alpha: 0.22, blur: c.h * 0.08,
  })
  // 灯海整体再提一层暖光（叠在城市上，不被窗框盖住）
  c.shadeArea(rectPoints(wx0, wy0, wx1, wy1), [255, 198, 116], {
    alpha: 0.16, blur: c.h * 0.04,
  })
  // 近处楼顶映在地面的一层金色反光
  c.shadeArea(rectPoints(wx0, wy1 - c.h * 0.08, wx1, wy1 + c.h * 0.04),
    mix(P.light, [255, 200, 120], 0.4), { alpha: 0.26, blur: c.h * 0.04 })
  const frame = shade(P.sky[0], 0.3)
  // 窗框要细：五根粗竖条会把窗外灯海挡掉一半，只剩青色
  for (let i = 1; i < 5; i++) {
    const x = wx0 + (wx1 - wx0) * i / 5
    c.poly(rectPoints(x - 2.5, wy0, x + 2.5, wy1), frame, {
      alpha: 0.55, blur: 1, edge: 0.25, seed: `of_mull${i}`,
    })
  }
  c.poly(rectPoints(wx0 - 12, wy0 - 12, wx1 + 12, wy1 + 12), frame, {
    alpha: 0.3, blur: 3, edge: 0.1, seed: 'of_frame',
  })

  // 室内地面：比窗外暗，画面才有「窗内 / 窗外」两层
  c.poly(rectPoints(-40, wy1, c.w + 40, c.h + 40), shade(P.sky[0], 0.34), {
    alpha: 0.94, blur: 4, edge: 0, seed: 'of_floor',
  })
  // 窗光洒在地板上（一条斜的暖光）
  c.shadeArea([
    [wx0, wy1], [wx1, wy1],
    [wx1 + c.w * 0.12, c.h + 40], [wx0 - c.w * 0.06, c.h + 40],
  ], mix(P.light, CREAM, 0.4), { alpha: 0.18, blur: c.w * 0.05 })

  const deskY = c.h * 0.86
  c.poly([
    [c.w * 0.58, deskY], [c.w + 40, deskY - c.h * 0.02],
    [c.w + 40, c.h + 40], [c.w * 0.52, c.h + 40],
  ], mix(P.ground2, [120, 92, 74], 0.5), { alpha: 0.92, blur: 4, edge: 0.18, seed: 'of_desk' })
  c.poly(rectPoints(c.w * 0.74, deskY - c.h * 0.045, c.w * 0.88, deskY - c.h * 0.005),
    [206, 176, 118], { alpha: 0.85, blur: 2, edge: 0.3, wobble: 1.5, seed: 'of_plate' })
  c.ink([[c.w * 0.775, deskY - c.h * 0.025], [c.w * 0.845, deskY - c.h * 0.025]],
    [120, 96, 60], { width: 3, alpha: 0.5, t, seed: 'of_platemark', taper: false })
  c.poly(ellipsePoints(c.w * 0.62, deskY - c.h * 0.02, c.w * 0.02, c.h * 0.02, 14),
    [150, 116, 92], { alpha: 0.85, blur: 2, edge: 0.25, seed: 'of_pot' })
  for (let i = 0; i < 5; i++) {
    const angle = -1.9 + i * 0.35
    c.ink([
      [c.w * 0.62, deskY - c.h * 0.03],
      [c.w * 0.62 + Math.cos(angle) * c.w * 0.028, deskY - c.h * 0.03 + Math.sin(angle) * c.h * 0.055],
    ], [120, 146, 112], { width: 3, alpha: 0.6, t, seed: `of_leaf${i}`, boil: 0.8 })
  }

  // 左右各压一条暗边：室内戏的「框」感，也把 std 提上来
  c.shadeArea(rectPoints(-40, -40, c.w * 0.10, c.h + 40), [16, 14, 24], {
    alpha: 0.28, blur: c.w * 0.03,
  })
  c.shadeArea(rectPoints(c.w * 0.90, -40, c.w + 40, c.h + 40), [16, 14, 24], {
    alpha: 0.28, blur: c.w * 0.03,
  })

  const gx = c.w * (0.34 + 0.012 * k)
  const gy = c.h * 0.84
  const h = c.h * 0.56
  S.person(c, gx, gy, h, {
    kind: 'girl', facing: 1, t, seed: 'of_girl',
    cloth: [72, 78, 104], hair: [48, 38, 44], alpha: 0.97,
  })
  c.glow(gx + h * 0.1, gy - h * 0.78, h * 0.16, P.light, { strength: 0.35 })
  bokeh(c, t, { count: 10, seed: 'of_bokeh', alpha: 0.22, area: [c.w * 0.6, 0, c.w, c.h * 0.6] })
}

/** 默认落点：认不出来的镜头退回星空，别让整帧白掉。 */
export function draw(name, c, t, p) {
  const fn = SHOTS[String(name)] || shotNightStars
  fn(c, t, p)
}
