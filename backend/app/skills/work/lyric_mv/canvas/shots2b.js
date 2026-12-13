/**
 * 镜头库 v2（后 37 个）：副歌2 雨夜城市 / 间奏2 车站+办公室 /
 * 副歌3 重逢 / 尾声 14 镜 / 尾奏 6 镜。
 *
 * 这一段是 v1 最烂的地方（尾声 43 秒一个镜头、尾奏 31 秒一个镜头），
 * v2 把它们拆成 14 + 6 个 3–5 秒的镜头，每个镜头只做一件事。
 */

import {
  mix, shade, rgb, hash01, hashRange, clamp, smooth, ramp,
  rectPoints, ellipsePoints, arcPoints, hillPoints, INK, CREAM,
} from './paint.js'
import { mood } from './palette.js'
import * as S from './scenes2.js'
import { trainWindowFace } from './closeups.js'
import { holdHands, hand, hugArms } from './contact.js'

// 重新导出，让 shots2.js 的 B.trainWindowFace 能拿到
export { trainWindowFace }

const pal = (p) => mood(p.mood || 'memory')
const prog = (p) => clamp((p.local || 0) / Math.max(0.3, p.dur || 1))
const kick = (p) => (p.beat ? p.beat.pulse : 0)

/** 一个简单的「暖灯」：光晕 + 灯罩。 */
function lamp(c, x, y, r, color, strength = 0.7) {
  c.glow(x, y, r * 3.4, color, { strength })
  c.blob(x, y, r, mix(color, CREAM, 0.45), {
    alpha: 0.75, blur: r * 0.35, seed: `lamp${Math.round(x)}${Math.round(y)}`, wobble: 0.04,
  })
}

/** 湿地面的反光：一条竖着的亮带，随水波抖。 */
function wetStreak(c, x, y0, y1, color, t, seed = 'wet', alpha = 0.3) {
  const ctx = c.ctx
  ctx.save()
  const g = ctx.createLinearGradient(0, y0, 0, y1)
  g.addColorStop(0, rgb(color, alpha))
  g.addColorStop(1, rgb(color, 0))
  ctx.fillStyle = g
  for (let i = 0; i < 3; i++) {
    const w = c.w * (0.012 + i * 0.006)
    const wob = Math.sin(t * 2.2 + i * 1.7) * c.w * 0.004
    ctx.globalAlpha = 0.5 + 0.5 * Math.sin(t * 1.7 + i)
    ctx.fillRect(x - w / 2 + wob, y0, w, y1 - y0)
  }
  ctx.restore()
}

// ===========================================================================
// 副歌2（11 镜）：雨夜城市 —— 伞、水洼、手机、地铁、火车
// ===========================================================================

/** 雨夜街头：路灯在水里化开，行人撑伞跑过。 */
export function rainStreet(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.42, seed: 'rs', cloud: 0.8 })
  S.cityBlocks(c, P, { t, horizon: 0.50, layers: 3, seed: 'rsc', lit: 0.7, lights: 0.85 })
  // 湿路面
  c.poly(rectPoints(-40, c.h * 0.48, c.w + 40, c.h + 40), shade(P.ground, 0.10), {
    alpha: 0.82, blur: 6, edge: 0.06, seed: 'rsroad', layers: 2,
  })
  // 路灯 + 倒影
  for (let i = 0; i < 3; i++) {
    const x = c.w * (0.18 + i * 0.32)
    lamp(c, x, c.h * 0.30, c.h * 0.030, P.light, 0.85)
    wetStreak(c, x, c.h * 0.50, c.h * 0.95, P.light, t + i, `rsw${i}`, 0.32)
  }
  // 行人撑伞跑过
  for (let i = 0; i < 3; i++) {
    const speed = 150 + i * 40
    const x = ((hash01(`rsx${i}`) * c.w + t * speed) % (c.w + 300)) - 150
    const h = c.h * (0.30 + hash01(`rsh${i}`) * 0.12)
    const gy = c.h * (0.80 + hash01(`rsg${i}`) * 0.14)
    const bob = Math.abs(Math.sin(t * 6 + i)) * h * 0.03
    S.person(c, x, gy - bob, h, {
      kind: 'boy', facing: 1, t, pose: 'walk', seed: `rsp${i}`,
      cloth: [70, 76, 92], cloth2: [50, 54, 68], hair: [40, 38, 44],
      skin: [206, 190, 178], alpha: 0.85, view: 'back',
    })
    // 伞
    c.poly(arcPoints(x, gy - h - h * 0.02 - bob, h * 0.30, h * 0.22,
      Math.PI, Math.PI * 2, 12).concat([[x + h * 0.30, gy - h - bob]]), 
      mix(P.accent, [90, 96, 120], 0.5), {
        alpha: 0.8, blur: h * 0.02, edge: 0.16, seed: `rsum${i}`, layers: 2,
      })
  }
  S.rain(c, { t, count: 150, alpha: 0.5, seed: 'rsr', speed: 700, slant: 0.3 })
  c.glow(c.w * 0.5, c.h * 0.45, c.w * 0.4, P.light, { strength: 0.14 })
}

/** 伞面特写：雨点砸在布上，水花四溅。 */
export function umbrellaClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.30, seed: 'uc', cloud: 0.9 })
  S.cityBlocks(c, P, { t, horizon: 0.36, layers: 2, seed: 'ucc', lit: 0.6, lights: 0.7 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.2),
    { alpha: 0.35, blur: c.h * 0.06 })

  // 伞面：占画面下半，八根伞骨
  const cx = c.w * 0.5, cy = c.h * 0.96
  const rx = c.w * 0.46, ry = c.h * 0.72
  const dome = arcPoints(cx, cy, rx, ry, Math.PI, Math.PI * 2, 22)
  c.poly(dome.concat([[cx + rx, cy]]), mix(P.accent, [70, 66, 90], 0.45), {
    alpha: 0.9, blur: 6, edge: 0.2, wobble: 2, seed: 'ucdome', layers: 3,
  })
  // 伞骨
  for (let i = 0; i <= 6; i++) {
    const a = Math.PI + (i / 6) * Math.PI
    c.ink([[cx, cy], [cx + Math.cos(a) * rx, cy + Math.sin(a) * ry]],
      shade(mix(P.accent, [70, 66, 90], 0.45), 0.32), {
        width: 2.4, alpha: 0.45, t, seed: `ucrib${i}`, boil: 0.8, taper: false,
      })
  }
  // 伞面高光
  c.poly(arcPoints(cx - rx * 0.25, cy, rx * 0.34, ry * 0.5,
    Math.PI * 1.05, Math.PI * 1.55, 8), mix(P.light, CREAM, 0.4), {
      alpha: 0.22, blur: c.h * 0.03, edge: 0, seed: 'ucgl', layers: 2,
    })
  // 雨点砸在伞上：一个个小水花（有先后）
  for (let i = 0; i < 26; i++) {
    const phase = ((t * 3.2 + hash01(`ucp${i}`)) % 1)
    const px = cx + hashRange(`ucx${i}`, -rx * 0.9, rx * 0.9)
    const py = cy - ry * (0.15 + hash01(`ucy${i}`) * 0.8)
    const r = 3 + phase * 14
    c.ink(ellipsePoints(px, py, r, r * 0.42, 10), mix(P.light, CREAM, 0.5), {
      width: 1.6, alpha: 0.55 * (1 - phase), t, seed: `ucsp${i}`, boil: 0.6, taper: false,
    })
  }
  S.rain(c, { t, count: 90, alpha: 0.35, seed: 'ucr', speed: 800, slant: 0.18 })
  c.glow(c.w * 0.5, c.h * 0.55, c.w * 0.4, P.light, { strength: 0.16 })
}

/** 水洼倒影：霓虹在水里晃，被脚步踩碎。 */
export function puddleReflect(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.26, seed: 'pr', cloud: 0.7 })
  S.cityBlocks(c, P, { t, horizon: 0.32, layers: 2, seed: 'prc', lit: 0.8, lights: 0.9 })
  // 水洼：下半屏一大块
  const px = c.w * 0.5, py = c.h * 0.74
  c.poly(ellipsePoints(px, py, c.w * 0.56, c.h * 0.36, 26), shade(P.ground, 0.06), {
    alpha: 0.9, blur: 8, edge: 0.08, wobble: 4, seed: 'prpuddle', layers: 2,
  })
  // 倒影：把上面的灯往下搬，抖着
  for (let i = 0; i < 7; i++) {
    const x = c.w * (0.10 + i * 0.13)
    const wob = Math.sin(t * 3.1 + i * 1.4) * c.w * 0.010
    const col = i % 3 === 0 ? P.accent : P.light
    const hh = c.h * (0.14 + hash01(`prh${i}`) * 0.18)
    c.poly(rectPoints(x - c.w * 0.014 + wob, py - hh * 0.4,
      x + c.w * 0.014 + wob, py + hh), col, {
        alpha: 0.26 + 0.12 * Math.sin(t * 2.4 + i), blur: c.h * 0.03,
        edge: 0, seed: `prref${i}`, layers: 2,
      })
  }
  // 涟漪：一圈圈扩散
  for (let i = 0; i < 5; i++) {
    const phase = ((t * 0.8 + i / 5) % 1)
    c.ink(ellipsePoints(px + hashRange(`prrx${i}`, -c.w * 0.3, c.w * 0.3),
      py + hashRange(`prry${i}`, -c.h * 0.1, c.h * 0.14),
      c.w * 0.05 * phase + 6, c.h * 0.018 * phase + 3, 16),
      mix(P.light, CREAM, 0.5), {
        width: 1.6, alpha: 0.4 * (1 - phase), t, seed: `prripple${i}`, boil: 0.5, taper: false,
      })
  }
  // 一只脚踩进来（踩碎倒影）
  const step = smooth(ramp(p.local, p.dur * 0.35, p.dur * 0.62))
  if (step > 0.01) {
    const fx = c.w * 0.56, fy = c.h * (0.90 - step * 0.06)
    c.blob(fx, fy, c.h * 0.075, [52, 48, 58], {
      alpha: 0.9 * step, blur: c.h * 0.012, seed: 'prfoot', squash: 0.5,
    })
    // 水花
    for (let i = 0; i < 8; i++) {
      const a = hash01(`prsa${i}`) * Math.PI * 2
      const d = c.h * 0.06 * step * (0.5 + hash01(`prsd${i}`))
      c.blob(fx + Math.cos(a) * d, fy - Math.abs(Math.sin(a)) * d * 0.7,
        c.h * 0.008, mix(P.light, CREAM, 0.5), {
          alpha: 0.6 * step, blur: 2, seed: `prsp${i}`, wobble: 0.2,
        })
    }
  }
  S.rain(c, { t, count: 80, alpha: 0.3, seed: 'prr', speed: 700 })
}

/** 手机屏幕：亮着的对话框，手指停在发送键。 */
export function phoneScreen(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.12), {
    alpha: 0.94, blur: 8, edge: 0, seed: 'psbg', layers: 2,
  })
  // 手机：斜着放，占画面中央
  const cx = c.w * 0.5, cy = c.h * 0.52
  const pw = c.w * 0.20, ph = c.h * 0.66
  const ctx = c.ctx
  ctx.save()
  ctx.translate(cx, cy)
  ctx.rotate(-0.10)
  // 机身
  c.poly(rectPoints(-pw / 2 - 8, -ph / 2 - 8, pw / 2 + 8, ph / 2 + 8),
    [32, 30, 40], { alpha: 0.96, blur: 4, edge: 0.24, seed: 'psbody', layers: 2 })
  // 屏幕
  c.poly(rectPoints(-pw / 2, -ph / 2, pw / 2, ph / 2),
    mix(P.sky[2], CREAM, 0.55), { alpha: 0.96, blur: 2, edge: 0.16, seed: 'psscreen', layers: 2 })
  // 对话气泡：左边她的，右边他的
  const bubbles = [
    { side: -1, y: -ph * 0.32, w: 0.62, h: 0.09 },
    { side: 1, y: -ph * 0.16, w: 0.50, h: 0.07 },
    { side: -1, y: 0.00, w: 0.70, h: 0.10 },
    { side: 1, y: ph * 0.16, w: 0.44, h: 0.06 },
  ]
  bubbles.forEach((b, i) => {
    const appear = smooth(ramp(p.local, i * 0.28, i * 0.28 + 0.4))
    if (appear <= 0.01) return
    const bx = b.side * (pw * 0.42) - (b.side < 0 ? -1 : 1) * pw * b.w / 2
    const bw = pw * b.w, bh = ph * b.h
    c.poly(rectPoints(bx - bw / 2, b.y - bh / 2, bx + bw / 2, b.y + bh / 2),
      b.side < 0 ? [236, 240, 248] : mix(P.accent, CREAM, 0.55), {
        alpha: 0.85 * appear, blur: 1.6, edge: 0.22, seed: `psb${i}`, layers: 2,
      })
    // 气泡里的字（短线）
    for (let l = 0; l < 2; l++) {
      const ly = b.y - bh * 0.16 + l * bh * 0.34
      c.ink([[bx - bw * 0.36, ly], [bx + bw * (0.36 - l * 0.2), ly]],
        [140, 148, 164], { width: 2, alpha: 0.45 * appear, t, seed: `psbl${i}${l}`,
          boil: 0.3, taper: false })
    }
  })
  // 输入框 + 发送键
  const inputY = ph * 0.40
  c.poly(rectPoints(-pw * 0.42, inputY - ph * 0.045, pw * 0.28, inputY + ph * 0.045),
    [246, 248, 252], { alpha: 0.9, blur: 1.4, edge: 0.22, seed: 'psinput', layers: 2 })
  // 光标在闪
  const caret = (Math.sin(t * 3.4) > 0) ? 1 : 0
  c.ink([[pw * 0.02, inputY - ph * 0.022], [pw * 0.02, inputY + ph * 0.022]],
    [70, 76, 96], { width: 2, alpha: 0.7 * caret, t, seed: 'pscaret', boil: 0.2, taper: false })
  // 发送键：亮着，被按住
  const press = smooth(ramp(p.local, p.dur * 0.45, p.dur * 0.62))
  c.blob(pw * 0.40, inputY, pw * 0.10 * (1 - press * 0.12), P.accent, {
    alpha: 0.9, blur: 2, seed: 'pssend', wobble: 0.06,
  })
  c.glow(pw * 0.40, inputY, pw * 0.24, P.accent, { strength: 0.5 + press * 0.4 })
  ctx.restore()
  // 手指：从下方伸进画面，指尖在发送键上
  const fx = cx + pw * 0.40 - c.w * 0.02
  const fy = cy + ph * 0.40 + c.h * 0.02 + press * c.h * 0.008
  c.poly([
    [fx + c.w * 0.09, c.h + 60], [fx + c.w * 0.012, fy + c.h * 0.03],
    [fx - c.w * 0.022, fy], [fx + c.w * 0.05, c.h + 60],
  ], [238, 202, 180], { alpha: 0.9, blur: c.h * 0.014, edge: 0.18, seed: 'psfinger', layers: 2 })
  c.blob(fx - c.w * 0.004, fy - c.h * 0.004, c.h * 0.030, [248, 216, 194], {
    alpha: 0.94, blur: c.h * 0.006, seed: 'pstip', squash: 0.85,
  })
  // 屏幕光打在手指上
  c.glow(fx, fy, c.h * 0.09, mix(P.sky[2], CREAM, 0.6), { strength: 0.3 })
}

/** 地铁穿过：车厢窗一格一格闪过。 */
export function subwayPass(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.ground, 0.2), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'spbg', layers: 2,
  })
  // 站台边
  c.poly(rectPoints(-40, c.h * 0.62, c.w + 40, c.h + 40), shade(P.ground, 0.06), {
    alpha: 0.86, blur: 5, edge: 0.08, seed: 'spplat', layers: 2,
  })
  // 车厢：一整条带子横向冲过去，窗户一格一格
  const carY = c.h * 0.18, carH = c.h * 0.40
  const speed = 900
  const offset = (t * speed) % (c.w * 0.32)
  c.poly(rectPoints(-40, carY, c.w + 40, carY + carH),
    mix(P.build[1], [180, 190, 200], 0.35), {
      alpha: 0.92, blur: 4, edge: 0.12, seed: 'spcar', layers: 2,
    })
  // 车窗：明亮，一格一格滑
  const winW = c.w * 0.16
  for (let i = -1; i < 9; i++) {
    const x = i * (winW + c.w * 0.02) - offset
    c.poly(rectPoints(x, carY + carH * 0.16, x + winW, carY + carH * 0.76),
      mix(P.light, CREAM, 0.55), {
        alpha: 0.88, blur: 3, edge: 0.18, seed: `spwin${i}`, layers: 2,
      })
    // 窗里的人影：模糊的
    for (let s = 0; s < 2; s++) {
      if (hash01(`sps${i}${s}`) > 0.6) continue
      c.blob(x + winW * (0.3 + s * 0.4), carY + carH * 0.52,
        carH * 0.10, [80, 76, 88], {
          alpha: 0.4, blur: carH * 0.03, seed: `spsi${i}${s}`, wobble: 0.1,
        })
    }
    c.glow(x + winW * 0.5, carY + carH * 0.46, winW * 0.5, P.light, { strength: 0.12 })
  }
  // 速度线
  const ctx = c.ctx
  ctx.save()
  ctx.strokeStyle = rgb(mix(P.light, CREAM, 0.5))
  for (let i = 0; i < 16; i++) {
    const y = carY + hash01(`sply${i}`) * carH
    const x = c.w - ((t * speed * 1.6 + hash01(`splx${i}`) * c.w) % (c.w * 1.3))
    ctx.globalAlpha = 0.20
    ctx.lineWidth = 1.6
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.lineTo(x + c.w * 0.18, y)
    ctx.stroke()
  }
  ctx.restore()
  // 她站在站台边：剪影
  S.person(c, c.w * 0.30, c.h * 1.02, c.h * 0.66, {
    kind: 'girl', facing: 1, t, seed: 'spgirl',
    cloth: [46, 50, 66], hair: [38, 34, 42], skin: [72, 74, 90],
    alpha: 0.95, view: 'back',
  })
  // 风吹起她的头发
  c.glow(c.w * 0.5, c.h * 0.36, c.w * 0.45, P.light, { strength: 0.12 })
}

/** 电梯往下：扶手、灯带、往下沉。 */
export function escalator(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.ground, 0.16), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'esbg', layers: 2,
  })
  // 台阶：一排排往上滑（她在往下走，所以台阶往上）
  const stepH = c.h * 0.055
  const scroll = (t * 70) % stepH
  for (let i = -2; i < 24; i++) {
    const y = c.h * 0.55 + i * stepH - scroll
    const inset = (i * 3) % 20
    c.poly([[c.w * 0.14 + inset, y], [c.w * 0.86 - inset, y],
      [c.w * 0.86 - inset - 8, y + stepH * 0.82],
      [c.w * 0.14 + inset + 8, y + stepH * 0.82]],
      mix(P.build[1], [120, 126, 140], 0.4 + (i % 2) * 0.12), {
        alpha: 0.7, blur: 3, edge: 0.10, seed: `esstep${i}`, layers: 2,
      })
  }
  // 两侧扶手：斜线
  for (const side of [0, 1]) {
    const x0 = side ? c.w * 0.90 : c.w * 0.10
    const x1 = side ? c.w * 0.58 : c.w * 0.42
    c.poly([[x0, c.h * 0.30], [x0 + (side ? 30 : -30), c.h * 0.30],
      [x1 + (side ? 30 : -30), c.h + 40], [x1, c.h + 40]],
      shade(P.build[2], 0.22), { alpha: 0.9, blur: 4, edge: 0.14, seed: `esrail${side}`, layers: 2 })
    // 扶手带：会动
    c.ink([[x0 + (side ? 15 : -15), c.h * 0.30], [x1 + (side ? 15 : -15), c.h + 20]],
      mix(P.light, [90, 94, 108], 0.55), {
        width: 5, alpha: 0.6, t, seed: `esbelt${side}`, taper: false,
      })
  }
  // 灯带：顶上一条条
  for (let i = 0; i < 6; i++) {
    const y = c.h * 0.08 + i * c.h * 0.028
    c.poly(rectPoints(c.w * 0.20, y, c.w * 0.80, y + c.h * 0.008),
      mix(P.light, CREAM, 0.6), { alpha: 0.35, blur: c.h * 0.012, edge: 0, seed: `esl${i}` })
  }
  // 她：站在电梯上，背影
  S.person(c, c.w * 0.48, c.h * 1.04, c.h * 0.70, {
    kind: 'girl', facing: 1, t, seed: 'esgirl',
    cloth: [58, 62, 84], hair: [44, 38, 46], skin: [196, 180, 170],
    alpha: 0.95, view: 'back',
  })
  c.glow(c.w * 0.5, c.h * 0.2, c.w * 0.4, P.light, { strength: 0.14 })
}

/** 火车开走：车尾越来越小。 */
export function trainDepart(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.44, seed: 'td', cloud: 0.8 })
  // 站台顶棚：压在画面上边
  c.poly(rectPoints(-40, -40, c.w + 40, c.h * 0.16), shade(P.build[2], 0.3), {
    alpha: 0.9, blur: 4, edge: 0.1, seed: 'tdroof', layers: 2,
  })
  for (let i = 0; i < 5; i++) {
    const x = c.w * (0.1 + i * 0.2)
    c.ink([[x, c.h * 0.14], [x, c.h * 0.30]], shade(P.build[2], 0.4), {
      width: 3, alpha: 0.4, t, seed: `tdcol${i}`, taper: false,
    })
    lamp(c, x, c.h * 0.20, c.h * 0.016, P.light, 0.55)
  }
  // 站台地面
  c.poly(rectPoints(-40, c.h * 0.66, c.w + 40, c.h + 40), shade(P.ground, 0.08), {
    alpha: 0.86, blur: 5, edge: 0.06, seed: 'tdplat', layers: 2,
  })
  // 铁轨
  for (const side of [-1, 1]) {
    c.ink([[c.w * 0.5 + side * c.w * 0.06, c.h * 0.66],
      [c.w * 0.5 + side * c.w * 0.20, c.h + 20]],
      mix(P.build[1], [70, 74, 88], 0.5), { width: 5, alpha: 0.6, t, seed: `tdrail${side}`, taper: false })
  }
  // 车尾：往远处缩
  const scale = 1 - k * 0.72
  const cx = c.w * (0.52 + k * 0.02)
  const cy = c.h * (0.58 - k * 0.05)
  const cw = c.w * 0.30 * scale
  const ch = c.h * 0.34 * scale
  c.poly(rectPoints(cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2),
    mix(P.build[1], [160, 168, 180], 0.4), {
      alpha: 0.94, blur: 3 + k * 5, edge: 0.16, seed: 'tdcar', layers: 2,
    })
  // 尾灯：两个红点，越远越亮
  for (const side of [-1, 1]) {
    c.glow(cx + side * cw * 0.34, cy + ch * 0.24, ch * 0.16,
      [255, 120, 96], { strength: 0.55 + k * 0.35 })
  }
  // 车窗：一格一格
  for (let i = 0; i < 3; i++) {
    const x = cx - cw * 0.28 + i * cw * 0.28
    c.poly(rectPoints(x - cw * 0.09, cy - ch * 0.30, x + cw * 0.09, cy + ch * 0.10),
      mix(P.light, CREAM, 0.5), { alpha: 0.8, blur: 2, edge: 0.2, seed: `tdwin${i}`, layers: 2 })
  }
  S.rain(c, { t, count: 70, alpha: 0.28, seed: 'tdr', speed: 640 })
  c.glow(cx, cy, c.w * 0.3, P.light, { strength: 0.16 })
}

/** 空月台：一个人都没有，灯管在闪。 */
export function platformEmpty(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.build[1], 0.24), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'pebg', layers: 2,
  })
  // 后墙 + 柱子
  for (let i = 0; i < 5; i++) {
    const x = c.w * (0.06 + i * 0.22)
    c.poly(rectPoints(x - c.w * 0.022, c.h * 0.10, x + c.w * 0.022, c.h * 0.70),
      shade(P.build[2], 0.26), { alpha: 0.88, blur: 4, edge: 0.14, seed: `pecol${i}`, layers: 2 })
  }
  // 灯管：有一根在闪
  for (let i = 0; i < 5; i++) {
    const x = c.w * (0.06 + i * 0.22)
    const flick = (i === 2) ? (Math.sin(t * 17) > 0.1 ? 1 : 0.15) : 1
    c.poly(rectPoints(x - c.w * 0.05, c.h * 0.11, x + c.w * 0.05, c.h * 0.14),
      mix(P.light, CREAM, 0.7), { alpha: 0.6 * flick, blur: c.h * 0.012, edge: 0, seed: `pel${i}` })
    c.glow(x, c.h * 0.15, c.h * 0.10, P.light, { strength: 0.35 * flick })
  }
  // 地面：反光
  c.poly(rectPoints(-40, c.h * 0.70, c.w + 40, c.h + 40), shade(P.ground, 0.05), {
    alpha: 0.88, blur: 5, edge: 0.05, seed: 'pefloor', layers: 2,
  })
  for (let i = 0; i < 5; i++) {
    const x = c.w * (0.06 + i * 0.22)
    wetStreak(c, x, c.h * 0.70, c.h * 0.98, P.light, t + i * 0.7, `pew${i}`, 0.16)
  }
  // 长椅：空的
  c.poly(rectPoints(c.w * 0.62, c.h * 0.76, c.w * 0.86, c.h * 0.80),
    shade(P.build[2], 0.2), { alpha: 0.85, blur: 3, edge: 0.18, seed: 'pebench', layers: 2 })
  c.glow(c.w * 0.5, c.h * 0.4, c.w * 0.4, P.light, { strength: 0.1 })
}

/** 车头吐烟：黑烟往上翻，被灯光照亮。 */
export function smokeClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[1], 0.16), {
    alpha: 0.94, blur: 8, edge: 0, seed: 'smbg', layers: 2,
  })
  // 车头：右下角一块金属
  c.poly([[c.w * 0.34, c.h + 40], [c.w * 0.34, c.h * 0.62],
    [c.w + 40, c.h * 0.54], [c.w + 40, c.h + 40]],
    shade(P.build[1], 0.16), { alpha: 0.95, blur: 4, edge: 0.16, seed: 'smhead', layers: 2 })
  // 烟囱
  c.poly(rectPoints(c.w * 0.56, c.h * 0.42, c.w * 0.68, c.h * 0.66),
    shade(P.build[2], 0.3), { alpha: 0.94, blur: 3, edge: 0.2, seed: 'smstack', layers: 2 })
  // 烟：一团团往上翻，被灯光从侧面照亮
  for (let i = 0; i < 16; i++) {
    const phase = ((t * 0.42 + i / 16) % 1)
    const sx = c.w * 0.62 - phase * c.w * 0.30 + Math.sin(t * 1.3 + i) * c.w * 0.02
    const sy = c.h * 0.44 - phase * c.h * 0.52
    const r = c.h * (0.04 + phase * 0.13)
    const col = mix([70, 66, 74], mix(P.light, CREAM, 0.3), phase * 0.55)
    c.blob(sx, sy, r, col, {
      alpha: (1 - phase * 0.7) * 0.42, blur: r * 0.55,
      seed: `smoke${i}`, wobble: 0.28,
    })
  }
  // 侧光：把烟的左缘照亮
  c.glow(c.w * 0.36, c.h * 0.30, c.w * 0.30, P.light, { strength: 0.3 })
  S.rain(c, { t, count: 60, alpha: 0.25, seed: 'smr', speed: 620 })
}

/** 铁轨延伸：两条线在远处并成一点。 */
export function railRecede(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.30, seed: 'rr', cloud: 0.7 })
  // 地面
  c.poly(rectPoints(-40, c.h * 0.30, c.w + 40, c.h + 40), shade(P.ground, 0.08), {
    alpha: 0.86, blur: 6, edge: 0.06, seed: 'rrground', layers: 2,
  })
  // 两条铁轨：从底边收到消失点
  const vx = c.w * (0.50 + 0.02 * Math.sin(t * 0.5))
  const vy = c.h * 0.30
  for (const side of [-1, 1]) {
    c.ink([[c.w * 0.5 + side * c.w * 0.46, c.h + 30], [vx + side * 3, vy]],
      mix(P.build[1], [190, 196, 206], 0.45), {
        width: 7, alpha: 0.65, t, seed: `rrrail${side}`, boil: 1.2, taper: false,
      })
    // 轨面的高光
    c.ink([[c.w * 0.5 + side * c.w * 0.455, c.h + 30], [vx + side * 2.4, vy]],
      mix(P.light, CREAM, 0.5), {
        width: 2.2, alpha: 0.4, t, seed: `rrgl${side}`, boil: 1, taper: false,
      })
  }
  // 枕木：近的疏、远的密（透视）
  for (let i = 0; i < 26; i++) {
    const q = (i / 26) ** 1.9
    const y = c.h - q * (c.h - vy)
    const halfW = c.w * 0.46 * (1 - q)
    const thick = Math.max(1.2, 9 * (1 - q))
    c.poly(rectPoints(vx - halfW, y - thick / 2, vx + halfW, y + thick / 2),
      mix(shade(P.ground2, 0.1), [110, 88, 70], 0.4), {
        alpha: 0.6 * (1 - q * 0.5), blur: 2, edge: 0.1, seed: `rrtie${i}`, layers: 2,
      })
  }
  // 远处的雾：把消失点吃掉
  c.poly(rectPoints(-40, vy - c.h * 0.10, c.w + 40, vy + c.h * 0.12),
    mix(P.sky[2], CREAM, 0.5), { alpha: 0.5, blur: c.h * 0.06, edge: 0, seed: 'rrfog', layers: 2 })
  c.glow(vx, vy, c.w * 0.14, P.light, { strength: 0.3 })
}

/** 信号灯：红光在雨里晕开，一明一暗。 */
export function signalLight(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.52, seed: 'sl', cloud: 0.8 })
  S.cityBlocks(c, P, { t, horizon: 0.56, layers: 2, seed: 'slc', lit: 0.5, lights: 0.5 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.2),
    { alpha: 0.4, blur: c.h * 0.06 })
  // 灯柱
  c.poly(rectPoints(c.w * 0.47, c.h * 0.28, c.w * 0.53, c.h + 40),
    shade(P.build[2], 0.3), { alpha: 0.94, blur: 3, edge: 0.16, seed: 'slpost', layers: 2 })
  // 灯箱
  c.poly(rectPoints(c.w * 0.40, c.h * 0.16, c.w * 0.60, c.h * 0.36),
    shade(P.build[2], 0.4), { alpha: 0.94, blur: 3, edge: 0.2, seed: 'slbox', layers: 2 })
  // 三个灯：只有红的亮，一明一暗
  const pulse = 0.55 + 0.45 * Math.sin(t * 2.6)
  const lamps = [
    { y: 0.21, color: [255, 96, 80], on: pulse },
    { y: 0.26, color: [255, 200, 96], on: 0.08 },
    { y: 0.31, color: [120, 226, 160], on: 0.06 },
  ]
  lamps.forEach((l, i) => {
    const y = c.h * l.y
    c.blob(c.w * 0.5, y, c.h * 0.026, l.color, {
      alpha: 0.35 + l.on * 0.6, blur: c.h * 0.010, seed: `sllamp${i}`, wobble: 0.05,
    })
    c.glow(c.w * 0.5, y, c.h * 0.16 * (0.5 + l.on), l.color, { strength: 0.5 * l.on + 0.1 })
  })
  // 红光在雨幕里晕开：一大团
  c.poly(ellipsePoints(c.w * 0.5, c.h * 0.22, c.w * 0.22, c.h * 0.20, 20),
    [255, 96, 80], { alpha: 0.10 * pulse, blur: c.h * 0.10, edge: 0, seed: 'slhalo', layers: 2 })
  S.rain(c, { t, count: 130, alpha: 0.42, seed: 'slr', speed: 720, slant: 0.22 })
  // 地上的红光倒影
  wetStreak(c, c.w * 0.5, c.h * 0.55, c.h * 0.98, [255, 110, 92], t, 'slwet', 0.26)
}

// ===========================================================================
// 间奏2（6 镜）：车站 + 办公室
// ===========================================================================

/** 车站全景：火车进站，月台上人很少。 */
export function stationWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.40, seed: 'sw2', cloud: 0.7 })
  // 顶棚桁架
  c.poly([[-40, -40], [c.w + 40, -40], [c.w + 40, c.h * 0.10],
    [c.w * 0.5, c.h * 0.20], [-40, c.h * 0.10]],
    shade(P.build[2], 0.3), { alpha: 0.9, blur: 4, edge: 0.08, seed: 'sw2roof', layers: 2 })
  for (let i = 0; i < 6; i++) {
    const x = c.w * (0.02 + i * 0.20)
    c.ink([[x, c.h * 0.10], [x, c.h * 0.34]], shade(P.build[2], 0.42), {
      width: 3, alpha: 0.35, t, seed: `sw2t${i}`, taper: false,
    })
  }
  // 远处的楼
  S.cityBlocks(c, P, { t, horizon: 0.46, layers: 2, seed: 'sw2c', lit: 0.55, lights: 0.5 })
  // 站台
  c.poly(rectPoints(-40, c.h * 0.62, c.w + 40, c.h + 40), shade(P.ground, 0.04), {
    alpha: 0.9, blur: 5, edge: 0.06, seed: 'sw2plat', layers: 2,
  })
  // 铁轨：两条
  for (const side of [-1, 1]) {
    c.ink([[c.w * 0.5 + side * c.w * 0.10, c.h * 0.62],
      [c.w * 0.5 + side * c.w * 0.30, c.h + 20]],
      mix(P.build[1], [70, 74, 88], 0.5), { width: 5, alpha: 0.55, t, seed: `sw2r${side}`, taper: false })
  }
  // 火车：进站，从右往左滑进来
  const slide = smooth(ramp(p.local, 0, Math.max(1.2, p.dur * 0.7)))
  const tx = c.w * (0.92 - 0.42 * slide)
  const tw = c.w * 0.60
  const th = c.h * 0.26
  const ty = c.h * 0.56
  c.poly(rectPoints(tx - tw / 2, ty - th, tx + tw / 2, ty),
    mix(P.build[1], [150, 158, 172], 0.4), {
      alpha: 0.94, blur: 3, edge: 0.14, seed: 'sw2train', layers: 2,
    })
  for (let i = 0; i < 5; i++) {
    const x = tx - tw / 2 + tw * (0.12 + i * 0.19)
    c.poly(rectPoints(x - tw * 0.07, ty - th * 0.78, x + tw * 0.07, ty - th * 0.24),
      mix(P.light, CREAM, 0.5), { alpha: 0.85, blur: 2, edge: 0.2, seed: `sw2w${i}`, layers: 2 })
  }
  // 月台上的人：很少，两三个
  for (let i = 0; i < 3; i++) {
    S.person(c, c.w * (0.16 + i * 0.10), c.h * 1.0, c.h * 0.28, {
      kind: i % 2 ? 'boy' : 'girl', facing: 1, t, seed: `sw2p${i}`,
      cloth: [72, 78, 96], hair: [46, 42, 50], skin: [200, 186, 176],
      alpha: 0.85, view: 'back',
    })
  }
  // 她：站在中间
  S.person(c, c.w * 0.44, c.h * 1.02, c.h * 0.40, {
    kind: 'girl', facing: 1, t, seed: 'sw2girl',
    cloth: [70, 76, 100], hair: [44, 38, 46], skin: [198, 184, 174],
    alpha: 0.95, view: 'back',
  })
  c.glow(c.w * 0.5, c.h * 0.4, c.w * 0.4, P.light, { strength: 0.12 })
}



/** 手贴在玻璃上：掌心压出雾，慢慢散开。 */
export function handsOnGlass(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[1], 0.22), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'hogbg', layers: 2,
  })
  // 窗外：飞过的灯
  const offset = (t * 420) % (c.w * 0.5)
  for (let i = 0; i < 10; i++) {
    const x = i * c.w * 0.13 - offset
    c.poly(rectPoints(x, c.h * 0.14, x + c.w * 0.07, c.h * 0.24),
      [255, 210, 150], { alpha: 0.20, blur: c.h * 0.045, edge: 0, seed: `hogl${i}` })
  }
  // 玻璃雾：掌心那块
  const press = smooth(ramp(p.local, 0.2, Math.max(0.9, p.dur * 0.7)))
  const cx = c.w * 0.50, cy = c.h * 0.50
  const r = c.h * 0.20
  c.poly(ellipsePoints(cx, cy, r * 1.05, r * 1.15, 20),
    mix(CREAM, [220, 232, 240], 0.4), {
      alpha: 0.32 * press, blur: c.h * 0.05, edge: 0, seed: 'hogfog', layers: 3,
    })
  // 手：掌心贴上去
  c.blob(cx, cy + r * 0.06, r * 0.86, [240, 206, 186], {
    alpha: 0.94, blur: r * 0.08, seed: 'hogpalm', squash: 0.94, wobble: 0.03,
  })
  // 五根手指
  for (let i = 0; i < 4; i++) {
    const fx = cx + (i - 1.5) * r * 0.42
    const len = r * (0.62 - Math.abs(i - 1.5) * 0.10)
    c.ink([[fx, cy - r * 0.30], [fx + (i - 1.5) * r * 0.06, cy - r * 0.30 - len]],
      [242, 210, 190], {
        width: r * 0.20, alpha: 0.92, t, seed: `hogf${i}`, boil: r * 0.012, taper: true,
      })
    // 指尖的雾圈
    c.blob(fx, cy - r * 0.34 - len, r * 0.14, mix(CREAM, [224, 234, 242], 0.4), {
      alpha: 0.28 * press, blur: r * 0.10, seed: `hogft${i}`, wobble: 0.2,
    })
  }
  // 拇指
  c.ink([[cx - r * 0.62, cy - r * 0.10], [cx - r * 1.0, cy - r * 0.44]],
    [242, 210, 190], { width: r * 0.22, alpha: 0.9, t, seed: 'hogthumb', boil: r * 0.012, taper: true })
  // 玻璃反光
  const ctx = c.ctx
  ctx.save()
  ctx.translate(c.w * 0.5, c.h * 0.5)
  ctx.rotate(-0.6)
  const g = ctx.createLinearGradient(-c.w * 0.5, 0, c.w * 0.5, 0)
  g.addColorStop(0, rgb([255, 255, 255], 0))
  g.addColorStop(0.5, rgb([255, 255, 255], 0.14))
  g.addColorStop(1, rgb([255, 255, 255], 0))
  ctx.fillStyle = g
  ctx.fillRect(-c.w * 0.6, -c.h * 0.05, c.w * 1.2, c.h * 0.10)
  ctx.restore()
  c.glow(cx, cy, c.w * 0.34, P.light, { strength: 0.18 })
}

/** 办公室全景：落地窗，整城灯火铺满。 */
export function officeWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.ground, 0.14), {
    alpha: 0.94, blur: 7, edge: 0, seed: 'owbg', layers: 2,
  })
  // 落地窗：占画面大半
  const wx0 = c.w * 0.06, wy0 = c.h * 0.06
  const wx1 = c.w * 0.94, wy1 = c.h * 0.78
  c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(P.sky[1], CREAM, 0.1), {
    alpha: 0.94, blur: 3, edge: 0.12, seed: 'owglass', layers: 2,
  })
  S.cityBlocks(c, P, { t, horizon: 0.70, layers: 3, seed: 'owc', lit: 0.9, lights: 0.95 })
  // 竖向窗框：五根
  for (let i = 1; i < 5; i++) {
    const x = wx0 + (wx1 - wx0) * i / 5
    c.poly(rectPoints(x - 4, wy0, x + 4, wy1), shade(P.build[2], 0.3), {
      alpha: 0.85, blur: 1.6, edge: 0.26, seed: `owm${i}`,
    })
  }
  c.poly(rectPoints(wx0, wy0 + (wy1 - wy0) * 0.55, wx1, wy0 + (wy1 - wy0) * 0.55 + 8),
    shade(P.build[2], 0.3), { alpha: 0.85, blur: 1.6, edge: 0.26, seed: 'owmh' })
  // 室内地面：反光
  c.poly(rectPoints(-40, c.h * 0.78, c.w + 40, c.h + 40), shade(P.ground, 0.04), {
    alpha: 0.9, blur: 5, edge: 0.05, seed: 'owfloor', layers: 2,
  })
  for (let i = 0; i < 5; i++) {
    wetStreak(c, c.w * (0.16 + i * 0.17), c.h * 0.78, c.h * 0.98, P.light, t + i, `oww${i}`, 0.12)
  }
  // 办公桌：前景右下
  c.poly([[c.w * 0.58, c.h * 0.92], [c.w + 40, c.h * 0.86],
    [c.w + 40, c.h + 40], [c.w * 0.54, c.h + 40]],
    shade(P.ground2, 0.16), { alpha: 0.94, blur: 4, edge: 0.14, seed: 'owdesk', layers: 2 })
  // 她：站在窗前，背影（很小，被城市吞掉）
  S.person(c, c.w * 0.34, c.h * 0.94, c.h * 0.42, {
    kind: 'girl', facing: 1, t, seed: 'owgirl',
    cloth: [56, 60, 82], hair: [42, 38, 46], skin: [188, 176, 168],
    alpha: 0.95, view: 'back',
  })
  c.glow(c.w * 0.5, c.h * 0.3, c.w * 0.36, P.light, { strength: 0.16 })
}

/** 办公桌：铭牌、盆栽、一叠文件。 */
export function officeDesk(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 背景：虚化的城市灯
  c.poly(rectPoints(-40, -40, c.w + 40, c.h * 0.62), mix(P.sky[1], CREAM, 0.06), {
    alpha: 0.9, blur: 8, edge: 0, seed: 'odbgb', layers: 2,
  })
  S.cityBlocks(c, P, { t, horizon: 0.56, layers: 2, seed: 'odc', lit: 0.85, lights: 0.8 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h * 0.66), shade(P.sky[0], 0.2),
    { alpha: 0.35, blur: c.h * 0.08 })
  // 桌面
  const deskY = c.h * 0.62
  c.poly(rectPoints(-40, deskY, c.w + 40, c.h + 40), shade(P.ground2, 0.12), {
    alpha: 0.94, blur: 4, edge: 0.08, seed: 'oddesk', layers: 2,
  })
  // 文件：一叠，边上有影子
  const fx = c.w * 0.32, fy = c.h * 0.72
  for (let i = 0; i < 5; i++) {
    const off = i * 3
    c.poly(rectPoints(fx - c.w * 0.12 + off, fy - c.h * 0.03 - off,
      fx + c.w * 0.12 + off, fy + c.h * 0.03 - off),
      mix([250, 246, 234], [226, 220, 208], i * 0.2), {
        alpha: 0.92, blur: 1.6, edge: 0.18, seed: `odpaper${i}`, layers: 2,
      })
  }
  // 铭牌：金属反光
  const px = c.w * 0.68, py = c.h * 0.70
  c.poly([[px - c.w * 0.09, py], [px + c.w * 0.09, py - c.h * 0.01],
    [px + c.w * 0.07, py - c.h * 0.07], [px - c.w * 0.07, py - c.h * 0.06]],
    mix([180, 186, 200], CREAM, 0.35), {
      alpha: 0.9, blur: 2, edge: 0.2, seed: 'odplate', layers: 2,
    })
  // 铭牌上的高光扫过
  const sweep = ((t * 0.6) % 1)
  c.poly([[px - c.w * 0.09 + sweep * c.w * 0.18, py - c.h * 0.07],
    [px - c.w * 0.06 + sweep * c.w * 0.18, py - c.h * 0.07],
    [px - c.w * 0.07 + sweep * c.w * 0.18, py], [px - c.w * 0.10 + sweep * c.w * 0.18, py]],
    CREAM, { alpha: 0.35, blur: 2, edge: 0, seed: 'odshine' })
  // 盆栽：叶子会晃
  const bx = c.w * 0.86, by = c.h * 0.66
  c.poly([[bx - c.w * 0.035, by], [bx + c.w * 0.035, by],
    [bx + c.w * 0.026, by + c.h * 0.10], [bx - c.w * 0.026, by + c.h * 0.10]],
    [176, 118, 96], { alpha: 0.9, blur: 2, edge: 0.2, seed: 'odpot', layers: 2 })
  for (let i = 0; i < 6; i++) {
    const a = -Math.PI / 2 + (i - 2.5) * 0.42
    const sway = Math.sin(t * 1.5 + i) * c.h * 0.006
    c.ink([[bx, by], [bx + Math.cos(a) * c.h * 0.13 + sway, by + Math.sin(a) * c.h * 0.15]],
      [96, 138, 96], { width: c.h * 0.012, alpha: 0.7, t, seed: `odleaf${i}`,
        boil: c.h * 0.004, taper: true })
  }
  // 台灯：暖光打在桌上
  lamp(c, c.w * 0.14, c.h * 0.44, c.h * 0.030, P.light, 0.75)
  c.poly(ellipsePoints(c.w * 0.22, deskY + c.h * 0.10, c.w * 0.20, c.h * 0.08, 18),
    P.light, { alpha: 0.14, blur: c.h * 0.06, edge: 0, seed: 'odlamp', layers: 2 })
  // 一杯茶：还冒着气
  const tx = c.w * 0.50, ty = c.h * 0.70
  c.poly([[tx - c.w * 0.022, ty], [tx + c.w * 0.022, ty],
    [tx + c.w * 0.018, ty + c.h * 0.08], [tx - c.w * 0.018, ty + c.h * 0.08]],
    [240, 240, 238], { alpha: 0.75, blur: 2, edge: 0.2, seed: 'odcup', layers: 2 })
  for (let i = 0; i < 3; i++) {
    const rise = ((t * 0.30 + i / 3) % 1)
    c.blob(tx + Math.sin(t * 1.2 + i) * c.w * 0.008, ty - rise * c.h * 0.12,
      c.h * (0.008 + rise * 0.014), CREAM, {
        alpha: (1 - rise) * 0.30, blur: c.h * 0.012, seed: `odsteam${i}`, wobble: 0.25,
      })
  }
}

/** 她站在窗前：背影，套装，头发盘起来。 */
export function officeGirl(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 背景：整城灯火
  S.cityBlocks(c, P, { t, horizon: 0.62, layers: 3, seed: 'ogc', lit: 0.92, lights: 1.0 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.24),
    { alpha: 0.42, blur: c.h * 0.07 })
  // 窗框
  c.poly(rectPoints(-40, c.h * 0.62, c.w + 40, c.h + 40), shade(P.ground2, 0.1), {
    alpha: 0.9, blur: 5, edge: 0.06, seed: 'ogfloor', layers: 2,
  })
  // 她：中景背影，套装
  const gy = c.h * 1.04
  const h = c.h * 0.86
  const gx = c.w * 0.46
  // 套装：先画一层肩线
  S.person(c, gx, gy, h, {
    kind: 'girl', facing: 1, t, seed: 'oggirl',
    cloth: [58, 62, 84], hair: [42, 38, 46], skin: [196, 184, 176],
    alpha: 0.97, view: 'back',
  })
  // 头发盘起来：后颈一颗发髻
  const headY = gy - h + h * 0.115 * 1.02
  c.blob(gx, headY + h * 0.030, h * 0.048, [42, 38, 46], {
    alpha: 0.9, blur: h * 0.010, seed: 'ogbun', wobble: 0.08,
  })
  // 窗光勾边
  c.ink(arcPoints(gx, headY, h * 0.12, h * 0.12, -0.45 * Math.PI, 0.45 * Math.PI, 12),
    mix(P.light, CREAM, 0.5), { width: h * 0.010, alpha: 0.55, t, seed: 'ogrim',
      boil: h * 0.002 })
  // 玻璃上的城市反光
  const ctx = c.ctx
  ctx.save()
  ctx.translate(c.w * 0.5, c.h * 0.4)
  ctx.rotate(-0.5)
  const g = ctx.createLinearGradient(-c.w * 0.5, 0, c.w * 0.5, 0)
  g.addColorStop(0, rgb([255, 255, 255], 0))
  g.addColorStop(0.5, rgb([255, 255, 255], 0.10))
  g.addColorStop(1, rgb([255, 255, 255], 0))
  ctx.fillStyle = g
  ctx.fillRect(-c.w * 0.6, -c.h * 0.05, c.w * 1.2, c.h * 0.10)
  ctx.restore()
  c.glow(c.w * 0.5, c.h * 0.3, c.w * 0.36, P.light, { strength: 0.18 })
}

// ===========================================================================
// 副歌3（6 镜）：重逢 —— 最亮的一段
// ===========================================================================

/** 麦田重逢：两个人从两边走进画面。 */
export function fieldReunionWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.56, seed: 'fru', cloud: 0.6 })
  S.sun(c, [c.w * 0.5, c.h * 0.42], c.h * 0.09, { color: P.light, strength: 1.0 })
  S.hills(c, P, { horizon: 0.56, layers: 3, t, seed: 'fruh' })
  S.town(c, P, { horizon: 0.55, scale: 0.55, t, lights: 0.5, smoke: 0.5, seed: 'frut' })
  S.ground(c, P, { horizon: 0.56, t, seed: 'frug', grass: 0.5 })
  // 两个人从两侧走进来
  const enter = smooth(ramp(p.local, 0, Math.max(1.2, p.dur * 0.6)))
  const gy = c.h * 0.98
  const h = c.h * 0.46
  S.person(c, c.w * (0.10 + 0.30 * enter), gy, h * 0.95, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'frug1',
    cloth: [214, 122, 106], hair: [58, 42, 48], view: 'side',
  })
  S.person(c, c.w * (0.90 - 0.30 * enter), gy, h, {
    kind: 'boy', facing: -1, t, pose: 'walk', seed: 'frub1',
    cloth: [130, 148, 178], cloth2: [82, 90, 116], hair: [44, 38, 44], view: 'side',
  })
  S.wheat(c, P, { t, horizon: 0.56, density: 200, seed: 'fruw', wind: 1.4, golden: 0.4 })
  S.motes(c, t, { count: 24, seed: 'frum', alpha: 0.55 })
  c.glow(c.w * 0.5, c.h * 0.46, c.w * 0.5, P.light, { strength: 0.26 })
}

/** 跑起来：麦穗被撞开，衣服在风里鼓。 */
export function fieldReunionRun(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.52, seed: 'frr', cloud: 0.5 })
  S.sun(c, [c.w * 0.30, c.h * 0.34], c.h * 0.08, { color: P.light, strength: 0.95 })
  S.hills(c, P, { horizon: 0.52, layers: 2, t, seed: 'frrh' })
  S.ground(c, P, { horizon: 0.52, t, seed: 'frrg', grass: 0.5 })
  const gy = c.h * 1.02
  const h = c.h * 0.80
  // 两个人往中间跑
  const close = smooth(ramp(p.local, 0, Math.max(1.0, p.dur * 0.75)))
  const gx = c.w * (0.10 + 0.36 * close)
  const bx = c.w * (0.90 - 0.36 * close)
  S.person(c, gx, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, pose: 'run', seed: 'frrg1',
    cloth: [214, 122, 106], hair: [58, 42, 48], view: 'side',
  })
  S.person(c, bx, gy, h, {
    kind: 'boy', facing: -1, t, pose: 'run', seed: 'frrb1',
    cloth: [130, 148, 178], cloth2: [82, 90, 116], hair: [44, 38, 44], view: 'side',
  })
  // 被撞开的麦穗：往两边倒
  S.wheat(c, P, { t, horizon: 0.52, density: 220, seed: 'frrw', wind: 2.0, golden: 0.5 })
  // 速度线
  const ctx = c.ctx
  ctx.save()
  ctx.strokeStyle = rgb(mix(P.light, CREAM, 0.5))
  for (let i = 0; i < 14; i++) {
    const y = c.h * (0.30 + hash01(`frrly${i}`) * 0.5)
    const x = c.w * (0.5 + (hash01(`frrlx${i}`) - 0.5) * 0.8)
    const len = c.w * (0.04 + hash01(`frrll${i}`) * 0.08)
    const side = x < c.w * 0.5 ? -1 : 1
    ctx.globalAlpha = 0.16
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.lineTo(x + side * len, y)
    ctx.stroke()
  }
  ctx.restore()
  S.motes(c, t, { count: 20, seed: 'frrm', alpha: 0.5 })
  c.glow(c.w * 0.5, c.h * 0.4, c.w * 0.44, P.light, { strength: 0.24 })
}

/**
 * 抱在一起：两个蜡笔小人叠在一起，手臂环到对方背上。
 *
 * ## 为什么重写
 *
 * 上一版这个镜头**完全没有用 person()**，而是自己画了两块多边形当肩膀、
 * 两个圆当脑袋、四根短线当手指。这是全片第 5 处独立的人物实现——
 * 比例、线宽、肤色都和别处不一样，所以看起来「不是同一个人」。
 *
 * 现在：两个 `drawFigure()`，姿势用 `pose: 'hug'`，
 * 手臂用 `contact.js` 的 `hugArms()` 从一个人环到另一个人背上。
 * 只画上半身（height 是画面高的 1.6 倍，脚在画面外），
 * 因为这是近景——景别靠 height 控制，不靠裁剪。
 */
export function embraceClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 背景：亮到发白的麦田
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), mix(P.ground, CREAM, 0.45), {
    alpha: 0.9, blur: 12, edge: 0, seed: 'ecbg', layers: 2,
  })
  S.wheat(c, P, { t, horizon: 0.30, density: 80, seed: 'ecw', wind: 1.6, golden: 0.5 })
  S.komorebi(c, { t, count: 26, seed: 'eck', alpha: 0.5, area: [0, 0, c.w, c.h] })

  // 两个人：近景（身高 = 画面高的 1.55 倍），脚在画面外
  const H = c.h * 1.55
  const gy = c.h * 1.52
  const gx = c.w * 0.40
  const bx = c.w * 0.58
  // 呼吸：拥抱时两个人一起起伏，幅度比平时大一点（这是「贴在一起」的信号）
  const breathe = Math.sin(t * 1.6) * c.h * 0.006

  const girl = S.person(c, gx, gy + breathe, H, {
    kind: 'girl', facing: 1, t, pose: 'hug', seed: 'ecg',
    cloth: [206, 118, 104], hair: [58, 42, 48], skin: [247, 216, 194],
    expr: 'happy', view: 'side',
  })
  const boy = S.person(c, bx, gy - breathe, H, {
    kind: 'boy', facing: -1, t, pose: 'hug', seed: 'ecb',
    cloth: [124, 146, 178], cloth2: [78, 86, 112],
    hair: [46, 38, 44], skin: [244, 212, 190],
    expr: 'smile_soft', view: 'side',
  })

  // 手臂环抱：从一个人环到另一个人背上
  if (girl && boy && girl.sk && boy.sk) {
    hugArms(c, girl, boy, {
      t, height: H,
      clothA: [206, 118, 104], clothB: [124, 146, 178],
      skinA: [247, 216, 194], skinB: [244, 212, 190],
    })
  }

  S.komorebi(c, { t, count: 16, seed: 'eck2', alpha: 0.4, area: [c.w * 0.3, 0, c.w, c.h * 0.6] })
  c.glow(c.w * 0.5, c.h * 0.34, c.w * 0.44, [255, 250, 232], { strength: 0.3 })
}



/** 夕阳全景：太阳贴着地平线，天烧成橘红。 */
export function sunsetWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.60, seed: 'ssw', cloud: 0.7 })
  // 太阳：贴着地平线，往下沉一点
  S.sun(c, [c.w * 0.5, c.h * (0.56 + 0.02 * k)], c.h * 0.085,
    { color: [255, 196, 128], strength: 1.2 })
  // 天烧成橘红：地平线上一条
  c.poly(rectPoints(-40, c.h * 0.42, c.w + 40, c.h * 0.62),
    [255, 158, 108], { alpha: 0.30, blur: c.h * 0.09, edge: 0, seed: 'ssglow', layers: 2 })
  S.hills(c, P, { horizon: 0.60, layers: 3, t, seed: 'sswh' })
  S.ground(c, P, { horizon: 0.60, t, seed: 'sswg', grass: 0.4 })
  S.wheat(c, P, { t, horizon: 0.62, density: 190, seed: 'ssww', wind: 1.3, golden: 0.7 })
  // 两个人：剪影，站在麦田里
  const gy = c.h * 0.98
  const h = c.h * 0.36
  S.person(c, c.w * 0.44, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'sswg1',
    cloth: [70, 46, 44], hair: [52, 34, 38], skin: [92, 60, 54],
    alpha: 0.95, view: 'back',
  })
  S.person(c, c.w * 0.53, gy, h, {
    kind: 'boy', facing: -1, t, seed: 'sswb1',
    cloth: [58, 44, 50], hair: [44, 32, 36], skin: [86, 58, 52],
    alpha: 0.95, view: 'back',
  })
  S.motes(c, t, { count: 20, seed: 'sswm', alpha: 0.5 })
  c.glow(c.w * 0.5, c.h * 0.52, c.w * 0.5, [255, 190, 130], { strength: 0.3 })
}

/** 逆光剪影：两个人的轮廓，边缘一圈金边。 */
export function silhouetteClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 背景：一片亮到发白的天空
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), mix([255, 196, 130], CREAM, 0.45), {
    alpha: 0.92, blur: 10, edge: 0, seed: 'scbg', layers: 2,
  })
  c.poly(ellipsePoints(c.w * 0.5, c.h * 0.42, c.w * 0.4, c.h * 0.36, 22),
    [255, 232, 176], { alpha: 0.5, blur: c.h * 0.10, edge: 0, seed: 'scsun', layers: 2 })
  S.wheat(c, P, { t, horizon: 0.72, density: 100, seed: 'scw', wind: 1.5, golden: 0.6 })

  const gy = c.h * 1.06
  const h = c.h * 0.92
  const gx = c.w * 0.42, bx = c.w * 0.58
  // 先画一圈金边（比本体大一点），再画本体
  for (const [x, kind, seed, cw, hair] of [
    [gx, 'girl', 'scg', [214, 122, 106], [58, 42, 48]],
    [bx, 'boy', 'scb', [130, 148, 178], [44, 38, 44]],
  ]) {
    // 金边：用暖光色画一遍放大版
    c.glow(x, gy - h * 0.5, h * 0.42, [255, 210, 150], { strength: 0.6 })
  }
  S.person(c, gx, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'scg1',
    cloth: [86, 54, 50], hair: [56, 36, 40], skin: [104, 68, 58],
    alpha: 0.97, view: 'side',
  })
  S.person(c, bx, gy, h, {
    kind: 'boy', facing: -1, t, seed: 'scb1',
    cloth: [70, 54, 58], hair: [48, 34, 38], skin: [98, 66, 56],
    alpha: 0.97, view: 'side',
  })
  // 轮廓上的金边：沿着边缘描一圈亮线
  for (const [x, seed, hh] of [[gx, 'scrimg', h * 0.95], [bx, 'scrimb', h]]) {
    c.ink(arcPoints(x, gy - hh * 0.52, hh * 0.20, hh * 0.54,
      -0.55 * Math.PI, 0.55 * Math.PI, 14), [255, 226, 168], {
        width: hh * 0.012, alpha: 0.65, t, seed, boil: hh * 0.002,
      })
  }
  c.glow(c.w * 0.5, c.h * 0.5, c.w * 0.44, [255, 206, 140], { strength: 0.32 })
  S.komorebi(c, { t, count: 18, seed: 'sck', alpha: 0.4, area: [0, c.h * 0.5, c.w, c.h] })
}

/** 麦浪金黄：逆光下每一根麦穗都在发光。 */
export function wheatGold(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.34, seed: 'wg', cloud: 0.5 })
  S.sun(c, [c.w * 0.62, c.h * 0.26], c.h * 0.10, { color: [255, 210, 140], strength: 1.2 })
  S.hills(c, P, { horizon: 0.34, layers: 2, t, seed: 'wgh' })
  // 麦田：占画面大半，密度最高
  S.ground(c, P, { horizon: 0.34, t, seed: 'wgg', grass: 0.2 })
  S.wheat(c, P, { t, horizon: 0.36, density: 340, seed: 'wgw', wind: 1.6, golden: 1.0 })
  // 逆光：麦穗尖上一片小光点
  const ctx = c.ctx
  ctx.save()
  for (let i = 0; i < 120; i++) {
    const x = hashRange(`wgpx${i}`, 0, c.w)
    const depth = hash01(`wgd${i}`)
    const y = c.h * (0.40 + depth * 0.58)
    const bright = 0.3 + 0.7 * Math.abs(Math.sin(t * 1.8 + i * 0.7))
    ctx.globalAlpha = 0.5 * bright
    ctx.fillStyle = rgb([255, 236, 168])
    ctx.beginPath()
    ctx.arc(x, y, 1.2 + depth * 2, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
  c.poly(rectPoints(-40, c.h * 0.30, c.w + 40, c.h * 0.56),
    [255, 216, 150], { alpha: 0.18, blur: c.h * 0.10, edge: 0, seed: 'wgback', layers: 2 })
  c.glow(c.w * 0.62, c.h * 0.28, c.w * 0.44, [255, 216, 150], { strength: 0.3 })
}

// ===========================================================================
// 尾声（14 镜）：慢慢收 —— 但每一镜都在动
// ===========================================================================

/** 并肩走：跟拍，两个人的影子拉长。 */
export function walkTogether(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.56, seed: 'wt', cloud: 0.6 })
  S.sun(c, [c.w * 0.76, c.h * 0.40], c.h * 0.07, { color: P.light, strength: 0.9 })
  S.hills(c, P, { horizon: 0.56, layers: 2, t, seed: 'wth' })
  S.town(c, P, { horizon: 0.55, scale: 0.6, t, lights: 0.6, smoke: 0.5, seed: 'wtt' })
  S.ground(c, P, { horizon: 0.56, t, seed: 'wtg', grass: 0.4 })
  const gy = c.h * 1.02
  const h = c.h * 0.70
  const gx = c.w * (0.30 + 0.04 * k)
  const bx = gx + c.w * 0.18
  // 影子：拉长，往左
  for (const [x, hh] of [[gx, h * 0.95], [bx, h]]) {
    c.poly([[x - hh * 0.05, gy], [x + hh * 0.05, gy],
      [x - hh * 0.55, gy - hh * 0.02], [x - hh * 0.65, gy - hh * 0.06]],
      shade(P.ground2, 0.25), { alpha: 0.30, blur: c.h * 0.02, edge: 0, seed: `wtsh${x | 0}`, layers: 2 })
  }
  const girl = S.person(c, gx, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'wtg1',
    cloth: [214, 122, 106], hair: [58, 42, 48], view: 'side',
  })
  const boy = S.person(c, bx, gy, h, {
    kind: 'boy', facing: -1, t, pose: 'walk', seed: 'wtb1',
    cloth: [130, 148, 178], cloth2: [82, 90, 116], hair: [44, 38, 44], view: 'side',
  })
  const hx = (girl.hand[0] + boy.hand[0]) / 2
  const hyy = (girl.hand[1] + boy.hand[1]) / 2
  c.ink([girl.hand, [hx, hyy], boy.hand], [150, 116, 96], {
    width: c.h * 0.013, alpha: 0.9, t, seed: 'wthands', taper: false,
  })
  S.wheat(c, P, { t, horizon: 0.58, density: 170, seed: 'wtw', wind: 1.2, golden: 0.3 })
  S.motes(c, t, { count: 20, seed: 'wtm', alpha: 0.45 })
}

/** 牵着的手特写：手指交扣，慢慢晃。 */
export function handsHoldClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 背景：虚化的麦田
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), mix(P.ground, CREAM, 0.32), {
    alpha: 0.9, blur: 11, edge: 0, seed: 'hhbg', layers: 2,
  })
  S.wheat(c, P, { t, horizon: 0.34, density: 120, seed: 'hhw', wind: 2.0, golden: 0.4 })
  S.komorebi(c, { t, count: 30, seed: 'hhk', alpha: 0.5 })

  const cx = c.w * 0.50
  const cy = c.h * 0.54
  // 手的大小：占画面高度 22%（特写）
  const size = c.h * 0.22
  // 轻轻晃：这个镜头是「余韵」，动作要小但要有
  const swing = Math.sin(t * 1.5) * size * 0.055
  const tilt = Math.sin(t * 1.1) * 0.06

  // 两只袖子从画面两侧伸进来
  c.poly([
    [cx - size * 2.0, cy + size * 0.60 + swing],
    [cx - size * 0.55, cy + size * 0.16 + swing],
    [cx - size * 0.50, cy + size * 0.60 + swing],
    [cx - size * 1.9, cy + size * 1.15 + swing],
  ], [206, 118, 104], { alpha: 0.9, blur: size * 0.05, edge: 0.18, seed: 'hhsl', layers: 2 })
  c.poly([
    [cx + size * 2.0, cy + size * 0.60 + swing],
    [cx + size * 0.55, cy + size * 0.16 + swing],
    [cx + size * 0.50, cy + size * 0.60 + swing],
    [cx + size * 1.9, cy + size * 1.15 + swing],
  ], [124, 146, 178], { alpha: 0.9, blur: size * 0.05, edge: 0.18, seed: 'hhsr', layers: 2 })

  // **握持**：两只手重叠在同一处，手指交扣（contact.js）
  //
  // 上一版是「两只手各画在左右，再用四道弧连起来」——
  // 弧贴在手上，读作「两只手被几条线捆着」，不是「握在一起」。
  holdHands(c,
    [cx - size * 0.30, cy + swing],
    [cx + size * 0.30, cy - swing * 0.5],
    {
      t, size, seed: 'hh',
      skinA: [248, 216, 192], skinB: [246, 212, 188],
    })

  c.glow(cx, cy, c.w * 0.36, [255, 244, 214], { strength: 0.22 })
}



/** 夕阳更深：颜色从橘红转紫红。 */
export function sunsetDeep(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.58, seed: 'sd2', cloud: 0.8 })
  // 颜色随进度从橘红转紫红
  const warmC = mix([255, 168, 108], [206, 110, 138], k)
  c.poly(rectPoints(-40, c.h * 0.36, c.w + 40, c.h * 0.66), warmC, {
    alpha: 0.34 + k * 0.10, blur: c.h * 0.10, edge: 0, seed: 'sd2warm', layers: 2,
  })
  S.sun(c, [c.w * 0.42, c.h * (0.54 + 0.03 * k)], c.h * 0.075,
    { color: mix([255, 190, 120], [236, 140, 140], k), strength: 1.1 })
  S.hills(c, P, { horizon: 0.58, layers: 3, t, seed: 'sd2h' })
  S.ground(c, P, { horizon: 0.58, t, seed: 'sd2g', grass: 0.3 })
  S.wheat(c, P, { t, horizon: 0.60, density: 180, seed: 'sd2w', wind: 1.2, golden: 0.5 })
  // 云被烧红：几道长条
  for (let i = 0; i < 5; i++) {
    const y = c.h * (0.16 + i * 0.07)
    const x = ((hash01(`sd2cx${i}`) * c.w + t * (6 + i * 2)) % (c.w * 1.4)) - c.w * 0.2
    c.poly(rectPoints(x, y, x + c.w * (0.16 + hash01(`sd2cw${i}`) * 0.16), y + c.h * 0.022),
      mix(warmC, CREAM, 0.35), {
        alpha: 0.34, blur: c.h * 0.024, edge: 0, seed: `sd2cl${i}`, layers: 2,
      })
  }
  c.glow(c.w * 0.42, c.h * 0.54, c.w * 0.42, warmC, { strength: 0.28 })
}

/** 小镇远景：灯一盏盏亮起来。 */
export function townDusk(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.58, seed: 'td2', cloud: 0.6 })
  S.sun(c, [c.w * 0.80, c.h * 0.44], c.h * 0.06, { color: [255, 190, 130], strength: 0.8 })
  S.hills(c, P, { horizon: 0.58, layers: 2, t, seed: 'td2h' })
  S.ground(c, P, { horizon: 0.58, t, seed: 'td2g', grass: 0.5 })
  // 灯一盏盏亮：用进度控制 lights
  S.town(c, P, { horizon: 0.58, scale: 0.9, t, lights: 0.2 + k * 0.75, smoke: 0.6, seed: 'td2t' })
  S.wheat(c, P, { t, horizon: 0.62, density: 190, seed: 'td2w', wind: 1.7, golden: 0.3 })
  S.motes(c, t, { count: 16, seed: 'td2m', alpha: 0.35 })
  c.glow(c.w * 0.5, c.h * 0.56, c.w * 0.42, [255, 206, 140], { strength: 0.16 + k * 0.14 })
}

/** 回家的路：土路延伸，两边是麦田。 */
export function roadDusk(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.50, seed: 'rd', cloud: 0.6 })
  S.sun(c, [c.w * 0.26, c.h * 0.40], c.h * 0.065, { color: [255, 200, 140], strength: 0.9 })
  S.hills(c, P, { horizon: 0.50, layers: 2, t, seed: 'rdh' })
  S.ground(c, P, { horizon: 0.50, t, seed: 'rdg', grass: 0.4 })
  // 土路：从底边收到远处
  const vx = c.w * 0.5, vy = c.h * 0.50
  c.poly([[c.w * 0.02, c.h + 40], [c.w * 0.98, c.h + 40],
    [vx + c.w * 0.035, vy], [vx - c.w * 0.035, vy]],
    mix(P.ground2, [186, 156, 114], 0.45), {
      alpha: 0.8, blur: 6, edge: 0.1, seed: 'rdpath', layers: 2,
    })
  // 路的纹理：横向的短笔触，越远越密
  for (let i = 0; i < 18; i++) {
    const q = (i / 18) ** 1.8
    const y = c.h - q * (c.h - vy)
    const halfW = c.w * 0.48 * (1 - q)
    c.ink([[vx - halfW * 0.9, y], [vx + halfW * 0.9, y + 1]],
      shade(P.ground2, 0.18), {
        width: Math.max(1, 3 * (1 - q)), alpha: 0.20, t,
        seed: `rdtex${i}`, boil: 1, taper: false,
      })
  }
  S.wheat(c, P, { t, horizon: 0.52, density: 190, seed: 'rdw', wind: 1.3, golden: 0.4 })
  S.motes(c, t, { count: 16, seed: 'rdm', alpha: 0.4 })
}

/** 星星出来：天从橘红转深蓝，星子一颗颗冒。 */
export function starsRise(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 天空：橘红 → 深蓝（用进度插值，这是「时间流逝」的视觉语言）
  const top = mix([126, 158, 190], [38, 46, 86], k)
  const mid = mix([206, 176, 176], [64, 74, 122], k)
  const low = mix([248, 206, 160], [118, 126, 172], k)
  const hy = c.h * 0.62
  const g = c.ctx.createLinearGradient(0, 0, 0, hy + 10)
  g.addColorStop(0, rgb(top))
  g.addColorStop(0.55, rgb(mid))
  g.addColorStop(1, rgb(low))
  c.ctx.save()
  c.ctx.fillStyle = g
  c.ctx.fillRect(-4, -4, c.w + 8, hy + 12)
  c.ctx.restore()
  // 星子一颗颗冒：alpha 跟着进度
  S.stars(c, { t, count: 130, area: [0, 0, c.w, c.h * 0.60], seed: 'sr', alpha: k * 0.95 })
  S.hills(c, P, { horizon: 0.62, layers: 2, t, seed: 'srh' })
  S.town(c, P, { horizon: 0.61, scale: 0.55, t, lights: 0.3 + k * 0.6, smoke: 0.4, seed: 'srt' })
  S.ground(c, P, { horizon: 0.62, t, seed: 'srg', grass: 0.3 })
  S.wheat(c, P, { t, horizon: 0.64, density: 150, seed: 'srw', wind: 1.1 })
  c.glow(c.w * 0.5, c.h * 0.5, c.w * 0.4, mix([255, 200, 140], [160, 180, 230], k),
    { strength: 0.18 })
}

/** 月亮升起：从地平线一点点爬上来。 */
export function moonRise(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.72, seed: 'mr', cloud: 0.2 })
  S.stars(c, { t, count: 110, area: [0, 0, c.w, c.h * 0.66], seed: 'mrs', alpha: 0.85 })
  // 月亮：从地平线下升起来
  const my = c.h * (0.80 - 0.44 * k)
  S.moon(c, [c.w * 0.56, my], c.h * 0.062, { strength: 0.9 })
  S.hills(c, P, { horizon: 0.72, layers: 3, t, seed: 'mrh' })
  S.town(c, P, { horizon: 0.71, scale: 0.6, t, lights: 0.7, smoke: 0.4, seed: 'mrt' })
  S.ground(c, P, { horizon: 0.72, t, seed: 'mrg', grass: 0.3 })
  // 月光铺在地上：一条亮的带子
  c.poly([[c.w * 0.56 - c.w * 0.10, c.h * 0.72], [c.w * 0.56 + c.w * 0.10, c.h * 0.72],
    [c.w * 0.56 + c.w * 0.28, c.h + 40], [c.w * 0.56 - c.w * 0.28, c.h + 40]],
    mix(P.light, CREAM, 0.4), { alpha: 0.12 + k * 0.06, blur: c.h * 0.06,
      edge: 0, seed: 'mrmoonpath', layers: 2 })
  S.wheat(c, P, { t, horizon: 0.74, density: 160, seed: 'mrw', wind: 1.0 })
}

/** 麦田入夜：麦浪变成暗色的海。 */
export function fieldDark(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.46, seed: 'fd', cloud: 0.3 })
  S.stars(c, { t, count: 80, area: [0, 0, c.w, c.h * 0.40], seed: 'fds', alpha: 0.7 })
  S.moon(c, [c.w * 0.18, c.h * 0.16], c.h * 0.038, { strength: 0.7 })
  S.hills(c, P, { horizon: 0.46, layers: 2, t, seed: 'fdh' })
  S.town(c, P, { horizon: 0.45, scale: 0.45, t, lights: 0.75, smoke: 0.3, seed: 'fdt' })
  S.ground(c, P, { horizon: 0.46, t, seed: 'fdg', grass: 0.2 })
  // 麦浪变成暗色的海：密度最高，颜色压深
  S.wheat(c, P, { t, horizon: 0.50, density: 320, seed: 'fdw', wind: 1.6 })
  // 月光扫过麦浪顶：一片亮的波
  c.poly(rectPoints(-40, c.h * 0.48, c.w + 40, c.h * 0.62),
    mix(P.light, P.sky[2], 0.6), { alpha: 0.10, blur: c.h * 0.05, edge: 0, seed: 'fdmoon', layers: 2 })
  S.motes(c, t, { count: 12, seed: 'fdm', alpha: 0.25 })
}

/** 一扇窗亮着：远处小镇的窗，暖黄的。 */
export function windowLit(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.56, seed: 'wl2', cloud: 0.2 })
  S.stars(c, { t, count: 90, area: [0, 0, c.w, c.h * 0.50], seed: 'wl2s', alpha: 0.75 })
  S.hills(c, P, { horizon: 0.56, layers: 2, t, seed: 'wl2h' })
  // 一排屋顶，只有一扇窗亮
  const hy = c.h * 0.56
  for (let i = 0; i < 6; i++) {
    const x = c.w * (0.04 + i * 0.16)
    const w = c.w * 0.15
    const hh = c.h * (0.10 + hash01(`wl2h${i}`) * 0.07)
    c.poly(rectPoints(x, hy - hh, x + w, hy + 6), mix(P.hill2, [80, 76, 92], 0.5), {
      alpha: 0.7, blur: 4, edge: 0.1, seed: `wl2b${i}`, layers: 2,
    })
    c.poly([[x - 6, hy - hh], [x + w / 2, hy - hh - c.h * 0.045], [x + w + 6, hy - hh]],
      mix(P.accent, [96, 70, 78], 0.55), {
        alpha: 0.72, blur: 4, edge: 0.14, seed: `wl2r${i}`, layers: 2,
      })
  }
  // 那一扇窗：暖黄，亮起来
  const wx = c.w * 0.52, wy = c.h * 0.50
  const lit = 0.4 + 0.6 * smooth(ramp(p.local, 0, Math.max(0.8, p.dur * 0.6)))
  const flick = 0.9 + 0.1 * Math.sin(t * 1.8)
  c.poly(rectPoints(wx - c.w * 0.016, wy - c.h * 0.026,
    wx + c.w * 0.016, wy + c.h * 0.026),
    mix([255, 210, 140], CREAM, 0.3), {
      alpha: 0.9 * lit, blur: 2, edge: 0.22, seed: 'wl2win', layers: 2,
    })
  c.glow(wx, wy, c.h * 0.14 * lit * flick, [255, 206, 140], { strength: 0.65 * lit })
  // 窗框十字
  c.ink([[wx, wy - c.h * 0.026], [wx, wy + c.h * 0.026]], shade(P.accent, 0.4), {
    width: 2, alpha: 0.5 * lit, t, seed: 'wl2cross', taper: false,
  })
  S.ground(c, P, { horizon: 0.56, t, seed: 'wl2g', grass: 0.4 })
  S.wheat(c, P, { t, horizon: 0.60, density: 140, seed: 'wl2w', wind: 1.1 })
}

/** 炊烟：屋顶的烟慢慢升，被风吹斜。 */
export function chimneySmoke(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.50, seed: 'cs', cloud: 0.3 })
  S.stars(c, { t, count: 70, area: [0, 0, c.w, c.h * 0.42], seed: 'css', alpha: 0.65 })
  S.moon(c, [c.w * 0.80, c.h * 0.14], c.h * 0.036, { strength: 0.65 })
  S.hills(c, P, { horizon: 0.50, layers: 2, t, seed: 'csh' })
  // 屋顶：右下角一大块
  const ry = c.h * 0.80
  c.poly([[-40, ry], [c.w * 0.72, c.h * 0.62], [c.w + 40, c.h * 0.70],
    [c.w + 40, c.h + 40], [-40, c.h + 40]],
    mix(P.accent, [86, 64, 70], 0.55), {
      alpha: 0.94, blur: 4, edge: 0.12, seed: 'csroof', layers: 2,
    })
  // 烟囱
  const chx = c.w * 0.60, chy = c.h * 0.58
  c.poly(rectPoints(chx - c.w * 0.022, chy - c.h * 0.16, chx + c.w * 0.022, chy),
    mix(P.hill2, [70, 60, 66], 0.5), {
      alpha: 0.94, blur: 3, edge: 0.18, seed: 'csstack', layers: 2,
    })
  // 烟：慢慢升，被风吹斜（往左上）
  for (let i = 0; i < 14; i++) {
    const phase = ((t * 0.30 + i / 14) % 1)
    const sx = chx - phase * c.w * 0.26 + Math.sin(t * 0.9 + i) * c.w * 0.012
    const sy = chy - c.h * 0.16 - phase * c.h * 0.44
    const r = c.h * (0.016 + phase * 0.075)
    c.blob(sx, sy, r, mix([96, 90, 96], mix(P.light, CREAM, 0.35), phase * 0.5), {
      alpha: (1 - phase * 0.75) * 0.38, blur: r * 0.6,
      seed: `cssmoke${i}`, wobble: 0.25,
    })
  }
  // 窗灯：暖黄
  c.glow(c.w * 0.30, c.h * 0.86, c.h * 0.10, [255, 206, 140], { strength: 0.6 })
  c.poly(rectPoints(c.w * 0.26, c.h * 0.82, c.w * 0.34, c.h * 0.90),
    mix([255, 210, 140], CREAM, 0.3), { alpha: 0.7, blur: 2, edge: 0.2, seed: 'cswin', layers: 2 })
  c.glow(chx, chy - c.h * 0.4, c.w * 0.3, [255, 200, 150], { strength: 0.14 })
}

/** 小路夜：月光照出土路的纹理。 */
export function pathNight(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.36, seed: 'pn', cloud: 0.2 })
  S.stars(c, { t, count: 90, area: [0, 0, c.w, c.h * 0.30], seed: 'pns', alpha: 0.75 })
  S.moon(c, [c.w * 0.24, c.h * 0.12], c.h * 0.040, { strength: 0.75 })
  S.hills(c, P, { horizon: 0.36, layers: 2, t, seed: 'pnh' })
  S.ground(c, P, { horizon: 0.36, t, seed: 'png', grass: 0.2 })
  // 小路：从底边往远处收
  const vx = c.w * 0.5, vy = c.h * 0.36
  c.poly([[c.w * 0.04, c.h + 40], [c.w * 0.96, c.h + 40],
    [vx + c.w * 0.03, vy], [vx - c.w * 0.03, vy]],
    mix(P.ground2, [130, 118, 108], 0.4), {
      alpha: 0.75, blur: 5, edge: 0.08, seed: 'pnpath', layers: 2,
    })
  // 月光照出的纹理：一道道的亮笔触
  for (let i = 0; i < 22; i++) {
    const q = (i / 22) ** 1.7
    const y = c.h - q * (c.h - vy)
    const halfW = c.w * 0.46 * (1 - q)
    const wob = Math.sin(t * 0.8 + i) * c.w * 0.004
    c.ink([[vx - halfW * 0.85 + wob, y], [vx + halfW * 0.85 + wob, y + 1.5]],
      mix(P.light, CREAM, 0.35), {
        width: Math.max(1, 2.6 * (1 - q)), alpha: 0.16 + 0.10 * (1 - q), t,
        seed: `pntex${i}`, boil: 1, taper: false,
      })
  }
  S.wheat(c, P, { t, horizon: 0.38, density: 150, seed: 'pnw', wind: 1.1 })
  S.motes(c, t, { count: 12, seed: 'pnm', alpha: 0.25 })
}

/** 两个剪影：站在麦田里，头顶是星。 */
export function silhouetteNight(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.66, seed: 'sn', cloud: 0.2 })
  S.stars(c, { t, count: 140, area: [0, 0, c.w, c.h * 0.62], seed: 'sns', alpha: 0.9 })
  S.moon(c, [c.w * 0.78, c.h * 0.18], c.h * 0.045, { strength: 0.8 })
  S.hills(c, P, { horizon: 0.66, layers: 2, t, seed: 'snh' })
  S.town(c, P, { horizon: 0.65, scale: 0.4, t, lights: 0.6, smoke: 0.3, seed: 'snt' })
  S.ground(c, P, { horizon: 0.66, t, seed: 'sng', grass: 0.3 })
  // 两个人：纯剪影，很小，在画面中间偏下
  const gy = c.h * 0.94
  const h = c.h * 0.30
  S.person(c, c.w * 0.44, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'sng1',
    cloth: [30, 28, 44], hair: [26, 24, 38], skin: [40, 38, 56],
    alpha: 0.97, view: 'back',
  })
  S.person(c, c.w * 0.53, gy, h, {
    kind: 'boy', facing: -1, t, seed: 'snb1',
    cloth: [26, 26, 42], hair: [24, 22, 36], skin: [38, 36, 54],
    alpha: 0.97, view: 'back',
  })
  // 头顶的星：在他们正上方点几颗亮的
  for (let i = 0; i < 6; i++) {
    const sx = c.w * (0.36 + hash01(`sntop${i}`) * 0.28)
    const sy = c.h * (0.16 + hash01(`sntopy${i}`) * 0.26)
    c.glow(sx, sy, c.h * 0.05, [255, 250, 226], { strength: 0.55 })
  }
  S.wheat(c, P, { t, horizon: 0.68, density: 200, seed: 'snw', wind: 1.2 })
  S.motes(c, t, { count: 14, seed: 'snm', alpha: 0.3 })
}

/** 拉远：两个人越来越小，麦田越来越大。 */
export function fieldFar(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.56, seed: 'ff', cloud: 0.3 })
  S.stars(c, { t, count: 100, area: [0, 0, c.w, c.h * 0.50], seed: 'ffs', alpha: 0.8 })
  S.moon(c, [c.w * 0.22, c.h * 0.16], c.h * 0.038, { strength: 0.7 })
  S.hills(c, P, { horizon: 0.56, layers: 3, t, seed: 'ffh' })
  S.town(c, P, { horizon: 0.55, scale: 0.45, t, lights: 0.7, smoke: 0.3, seed: 'fft' })
  S.ground(c, P, { horizon: 0.56, t, seed: 'ffg', grass: 0.3 })
  // 拉远：人越来越小（h 从 0.22 → 0.07）
  const h = c.h * (0.22 - 0.15 * k)
  const gy = c.h * (0.94 - 0.06 * k)
  S.person(c, c.w * (0.46 - 0.02 * k), gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'ffg1',
    cloth: [214, 122, 106], hair: [58, 42, 48], alpha: 0.95, view: 'back',
  })
  S.person(c, c.w * (0.53 - 0.02 * k), gy, h, {
    kind: 'boy', facing: -1, t, seed: 'ffb1',
    cloth: [130, 148, 178], cloth2: [82, 90, 116], hair: [44, 38, 44],
    alpha: 0.95, view: 'back',
  })
  // 麦田越来越大：密度跟着涨
  S.wheat(c, P, { t, horizon: 0.58, density: Math.round(160 + k * 200),
    seed: 'ffw', wind: 1.3 })
  S.motes(c, t, { count: 12, seed: 'ffm', alpha: 0.28 })
}

/** 只剩天：麦田压到画面底边，满天星。 */
export function skyNightWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.86, seed: 'snw2', cloud: 0, kind: 'clear' })
  // 银河
  const ctx = c.ctx
  ctx.save()
  ctx.translate(c.w * 0.5, c.h * 0.38)
  ctx.rotate(-0.28)
  const g = ctx.createLinearGradient(-c.w * 0.6, 0, c.w * 0.6, 0)
  g.addColorStop(0, rgb([200, 210, 240], 0))
  g.addColorStop(0.5, rgb([226, 232, 250], 0.20))
  g.addColorStop(1, rgb([200, 210, 240], 0))
  ctx.fillStyle = g
  ctx.fillRect(-c.w * 0.6, -c.h * 0.05, c.w * 1.2, c.h * 0.10)
  ctx.restore()
  S.stars(c, { t, count: 220, area: [0, 0, c.w, c.h * 0.84], seed: 'snw2s', alpha: 0.92 })
  S.moon(c, [c.w * 0.16, c.h * 0.12], c.h * 0.036, { strength: 0.7 })
  // 麦田压到底边：只留一条
  S.hills(c, P, { horizon: 0.90, layers: 2, t, seed: 'snw2h' })
  S.ground(c, P, { horizon: 0.90, t, seed: 'snw2g', grass: 0.2 })
  S.wheat(c, P, { t, horizon: 0.92, density: 120, seed: 'snw2w', wind: 1.2 })
  S.motes(c, t, { count: 10, seed: 'snw2m', alpha: 0.25 })
}

// ===========================================================================
// 尾奏（6 镜）
// ===========================================================================

/** 两个背影：站在麦田里望着小镇。 */
export function twoBacksDusk(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.58, seed: 'tbd', cloud: 0.5 })
  S.sun(c, [c.w * 0.72, c.h * 0.46], c.h * 0.06, { color: [255, 196, 136], strength: 0.85 })
  S.hills(c, P, { horizon: 0.58, layers: 2, t, seed: 'tbdh' })
  S.town(c, P, { horizon: 0.57, scale: 0.75, t, lights: 0.65, smoke: 0.5, seed: 'tbdt' })
  S.ground(c, P, { horizon: 0.58, t, seed: 'tbdg', grass: 0.4 })
  const gy = c.h * 0.96
  const h = c.h * 0.34
  S.person(c, c.w * 0.43, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'tbdg1',
    cloth: [214, 122, 106], hair: [58, 42, 48], alpha: 0.95, view: 'back',
  })
  S.person(c, c.w * 0.52, gy, h, {
    kind: 'boy', facing: -1, t, seed: 'tbdb1',
    cloth: [130, 148, 178], cloth2: [82, 90, 116], hair: [44, 38, 44],
    alpha: 0.95, view: 'back',
  })
  S.wheat(c, P, { t, horizon: 0.60, density: 180, seed: 'tbdw', wind: 1.6, golden: 0.4 })
  // 前景：一道木篱笆（提供高频边缘，镜头一动就看得出）
  for (let i = 0; i < 9; i++) {
    const px = c.w * (0.02 + i * 0.115) + Math.sin(t * 1.2 + i) * 3
    c.ink([[px, c.h * 0.90], [px + 3, c.h * 0.74]],
      mix(P.ground2, [110, 82, 58], 0.5), {
        width: 6, alpha: 0.55, t, seed: `tbdfence${i}`, boil: 1.5, taper: false,
      })
  }
  S.motes(c, t, { count: 20, seed: 'tbdm', alpha: 0.45 })
}

/** 麦浪：一整片被风吹倒又立起来。 */
export function wheatWind(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.26, seed: 'ww2', cloud: 0.5 })
  S.sun(c, [c.w * 0.34, c.h * 0.18], c.h * 0.075, { color: [255, 214, 150], strength: 0.95 })
  S.hills(c, P, { horizon: 0.26, layers: 2, t, seed: 'ww2h' })
  S.ground(c, P, { horizon: 0.26, t, seed: 'ww2g', grass: 0.1 })
  // 麦浪：最强的一次风
  S.wheat(c, P, { t, horizon: 0.28, density: 420, seed: 'ww2w', wind: 3.0, golden: 0.8 })
  // 前景草叶：贴近镜头的大笔触，风吹过时摆动最明显
  for (let i = 0; i < 16; i++) {
    const bx = c.w * (0.02 + i * 0.062)
    const sw = Math.sin(t * 3.4 + i * 0.9) * c.h * 0.055
    c.ink([[bx, c.h + 20], [bx + sw * 0.5, c.h * 0.72], [bx + sw, c.h * 0.52]],
      mix(P.ground2, [150, 126, 72], 0.55), {
        width: c.h * 0.008, alpha: 0.5, t, seed: `ww2grass${i}`,
        boil: c.h * 0.003, taper: true,
      })
  }
  // 风浪本身：一道横向推进的亮带
  const waveX = ((t * 260) % (c.w * 1.6)) - c.w * 0.3
  c.poly([[waveX - c.w * 0.14, c.h * 0.30], [waveX + c.w * 0.14, c.h * 0.30],
    [waveX + c.w * 0.30, c.h + 40], [waveX - c.w * 0.30, c.h + 40]],
    mix([255, 226, 160], CREAM, 0.4), {
      alpha: 0.10, blur: c.w * 0.05, edge: 0, seed: 'ww2wave', layers: 2,
    })
  c.glow(c.w * 0.4, c.h * 0.4, c.w * 0.44, [255, 210, 150], { strength: 0.2 })
}

/** 歌名淡出：压在麦田上，不是黑底白字。 */
export function titleFade(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.62, seed: 'tf', cloud: 0.5 })
  S.sun(c, [c.w * 0.66, c.h * 0.44], c.h * 0.06, { color: [255, 206, 150], strength: 0.85 })
  S.hills(c, P, { horizon: 0.62, layers: 2, t, seed: 'tfh' })
  S.town(c, P, { horizon: 0.61, scale: 0.6, t, lights: 0.55, smoke: 0.5, seed: 'tft' })
  S.ground(c, P, { horizon: 0.62, t, seed: 'tfg', grass: 0.4 })
  S.wheat(c, P, { t, horizon: 0.64, density: 170, seed: 'tfw', wind: 1.2, golden: 0.4 })
  S.motes(c, t, { count: 18, seed: 'tfm', alpha: 0.4 })
  // 歌名：先亮着，再慢慢淡掉
  const fadeIn = smooth(ramp(p.local, 0, Math.min(0.8, p.dur * 0.3)))
  const fadeOut = 1 - smooth(ramp(p.local, p.dur * 0.45, p.dur * 0.95))
  const a = Math.min(fadeIn, fadeOut)
  if (a > 0.01) {
    c.text(c.w * 0.5, c.h * 0.78, p.title || '小镇姑娘', {
      size: c.h * 0.072, color: shade(INK, -0.04),
      alpha: a * 0.9, halo: c.h * 0.007, haloColor: CREAM,
    })
    c.text(c.w * 0.5, c.h * 0.86, p.subtitle || '陶喆 · David Tao', {
      size: c.h * 0.030, color: [86, 74, 96],
      alpha: a * 0.7, halo: c.h * 0.004, haloColor: CREAM,
    })
  }
}

/** 最后一个画面慢慢暗下去，不留纯黑。 */
export function fadeOut(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.66, seed: 'fo', cloud: 0.4 })
  S.stars(c, { t, count: 70, area: [0, 0, c.w, c.h * 0.56], seed: 'fos', alpha: 0.7 })
  S.moon(c, [c.w * 0.70, c.h * 0.20], c.h * 0.040, { strength: 0.6 })
  S.hills(c, P, { horizon: 0.66, layers: 2, t, seed: 'foh' })
  S.town(c, P, { horizon: 0.65, scale: 0.5, t, lights: 0.55, smoke: 0.3, seed: 'fot' })
  S.ground(c, P, { horizon: 0.66, t, seed: 'fog', grass: 0.3 })
  S.wheat(c, P, { t, horizon: 0.68, density: 150, seed: 'fow', wind: 1.0 })
  // 慢慢暗下去：压一层暗，但不是纯黑（留 8% 的底）
  //
  // 只压到 0.72、不是 0.92——上一版压到 0.92 时整帧几乎没边缘，
  // 撞上 huashu 的空画面门禁（连续 0.3 秒无边缘 = 红灯）。
  // 而且「暗下去」本来就该还看得见麦田的轮廓，纯黑是黑场不是收尾。
  const dark = smooth(ramp(p.local, p.dur * 0.25, p.dur))
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(P.sky[0], [12, 10, 18], 0.5), {
      alpha: 0.72 * dark, blur: c.h * 0.05, edge: 0, seed: 'fodark', layers: 2,
    })
  // 最后一颗星还亮着
  c.glow(c.w * 0.44, c.h * 0.18, c.h * 0.05, [255, 250, 226],
    { strength: 0.5 * (1 - dark * 0.6) })
}
