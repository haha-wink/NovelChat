/**
 * 镜头库 v2（前 36 个）：前奏 / 主歌1 / 副歌1 / 主歌2。
 *
 * 每个镜头 2–6 秒，一镜一个动作，相邻镜头换构图。
 * 所有镜头都带母题动画（风、光斑、飘动），画面不会静止。
 *
 * 约定：``fn(c, t, p)``，``p`` 里有 start/end/dur/local/beat/subIndex。
 */

import {
  mix, shade, rgb, hash01, hashRange, clamp, smooth, ramp,
  rectPoints, ellipsePoints, arcPoints, hillPoints, INK, CREAM,
} from './paint.js'
import { mood } from './palette.js'
import * as S from './scenes2.js'
import { girlClose, boyClose, girlWindowClose } from './closeups.js'
import { holdHands, hand, hugArms } from './contact.js'

// 重新导出，让 shots2.js 的 A.girlClose 能拿到
export { girlClose, boyClose, girlWindowClose }

const pal = (p) => mood(p.mood || 'memory')

/** 镜头进度 0..1。 */
const prog = (p) => clamp((p.local || 0) / Math.max(0.3, p.dur || 1))

/** 重拍脉冲（0..1）。 */
const kick = (p) => (p.beat ? p.beat.pulse : 0)

/**
 * 子镜头：长镜头内部再切一刀（换景别/换视角）。
 *
 * ## 为什么这是必须的
 *
 * huashu 的快动帧口径是「12fps 相邻帧平均差 ≥9/255」。一个 4 秒的镜头
 * 如果构图不变，只有镜头运动，那每 1/12 秒的像素变化只有 2 左右——
 * **远远不够**。它认可的片子快动帧 ≥6.8%，靠的不是「镜头一直在动」，
 * 而是**镜头内再快切**（副歌每 2 拍切一次 = 0.78 秒一个新构图）。
 *
 * 切一刀的瞬间帧差是 30–60（整幅换掉），一刀就能把这一段的
 * 快动帧拉上来。观众读到的也是「剪辑在踩拍子」，不是「画面在抖」。
 *
 * ``subIndex`` 由 ``main.js`` 的 ``subShotInfo`` 按段落给出：
 * 副歌每 2 拍、主歌每 4 拍、间奏每 3 拍；前奏/尾奏不切（那是它们的语言）。
 *
 * 用法：在镜头里按 ``subIndex`` 换焦点、换景别、换主体位置。
 */
const sub = (p) => p.subIndex || 0

/**
 * 子镜头的景别跳变：中景 → 近景 → 特写 → 中景……
 *
 * 返回一个缩放系数和一个焦点偏移，镜头按它重构图。
 * 这是「同一场景、不同景别」的做法，比换场景便宜（不用重画背景），
 * 但观众看到的是明确的剪辑点。
 */
function subFraming(p, pattern = [1.0, 1.45, 1.9]) {
  const i = sub(p) % pattern.length
  return pattern[i]
}

// ===========================================================================
// 前奏（5 镜）
// ===========================================================================

/** 天光：云压过来，山脊亮起来。 */
export function skyDawn(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.68, seed: 'sd', kind: 'cloud', cloud: 0.8, drift: 0.7 })
  // 太阳从地平线下往上爬
  S.sun(c, [c.w * 0.72, c.h * (0.60 - k * 0.10)], c.h * 0.05, {
    color: P.light, strength: 0.5 + k * 0.4,
  })
  S.hills(c, P, { horizon: 0.68, layers: 3, t, seed: 'sdh' })
  S.ground(c, P, { horizon: 0.68, t, seed: 'sdg', grass: 0.3 })
  S.motes(c, t, { count: 18, seed: 'sdm', alpha: 0.4 })
}

/** 小镇全景：屋顶、炊烟、树梢。 */
export function townWide(c, t, p) {
  const P = pal(p)
  S.sky(c, P, { t, horizon: 0.60, seed: 'tw', cloud: 0.6 })
  S.sun(c, [c.w * 0.20, c.h * 0.22], c.h * 0.045, { color: P.light, strength: 0.55 })
  S.hills(c, P, { horizon: 0.60, layers: 2, t, seed: 'twh' })
  S.town(c, P, { horizon: 0.60, scale: 1.0, t, lights: 0.35, smoke: 0.6, seed: 'twt' })
  S.ground(c, P, { horizon: 0.60, t, seed: 'twg', grass: 0.6 })
  // 前景树梢：被风吹
  for (let i = 0; i < 3; i++) {
    const x = c.w * (0.05 + i * 0.42)
    const sway = Math.sin(t * 1.2 + i * 2) * 6
    c.blob(x + sway, c.h * 0.78, c.w * 0.09, mix(P.hill2, [104, 136, 104], 0.5), {
      alpha: 0.5, blur: 14, seed: `twtree${i}`, wobble: 0.18,
    })
  }
  S.motes(c, t, { count: 14, seed: 'twm', alpha: 0.35 })
}

/** 田埂小路：麦穗从前景扫过。 */
export function roadWalk(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.58, seed: 'rw' })
  S.sun(c, [c.w * 0.80, c.h * 0.26], c.h * 0.05, { color: P.light, strength: 0.6 })
  S.hills(c, P, { horizon: 0.58, layers: 2, t, seed: 'rwh' })
  S.ground(c, P, { horizon: 0.58, t, seed: 'rwg', grass: 0.2 })
  // 小路：一条斜的土色带
  c.poly([
    [c.w * 0.34, c.h * 0.60], [c.w * 0.50, c.h * 0.60],
    [c.w * 0.86, c.h + 40], [c.w * 0.02, c.h + 40],
  ], mix(P.ground2, [176, 148, 108], 0.5), {
    alpha: 0.7, blur: 8, edge: 0.1, seed: 'rwpath', layers: 2,
  })
  S.wheat(c, P, { t, horizon: 0.60, density: 140, seed: 'rww', wind: 1.2 })
  S.motes(c, t, { count: 16, seed: 'rwm', alpha: 0.45 })
}

/** 木窗：纱帘被风鼓起，光斑在墙上晃。 */
export function windowLight(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 屋内墙
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(shade(P.sky[1], 0.25), [150, 132, 116], 0.3), {
      alpha: 0.92, blur: 6, edge: 0, seed: 'wlwall', layers: 2,
    })
  // 窗
  const wx0 = c.w * 0.28, wy0 = c.h * 0.14
  const wx1 = c.w * 0.72, wy1 = c.h * 0.62
  c.poly(rectPoints(wx0 - 14, wy0 - 14, wx1 + 14, wy1 + 14), shade(P.sky[0], 0.28), {
    alpha: 0.8, blur: 2, edge: 0.24, seed: 'wlframe', layers: 2,
  })
  c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(P.sky[2], CREAM, 0.1), {
    alpha: 0.94, blur: 3, edge: 0.16, seed: 'wlglass', layers: 2,
  })
  // 窗外远山
  S.hills(c, P, { horizon: 0.52, layers: 2, t, seed: 'wlh' })
  // 窗棂
  c.poly(rectPoints((wx0 + wx1) / 2 - 4, wy0, (wx0 + wx1) / 2 + 4, wy1),
    shade(P.sky[0], 0.3), { alpha: 0.75, blur: 1.5, edge: 0.24, seed: 'wlmv' })
  c.poly(rectPoints(wx0, (wy0 + wy1) / 2 - 4, wx1, (wy0 + wy1) / 2 + 4),
    shade(P.sky[0], 0.3), { alpha: 0.75, blur: 1.5, edge: 0.24, seed: 'wlmh' })

  // 纱帘：下摆鼓起（吉卜力式母题）
  const gust = 0.55 + 0.45 * Math.sin(3.4 * t)
  for (let side = 0; side < 2; side++) {
    const x0 = side ? wx1 - (wx1 - wx0) * 0.30 : wx0
    const pts = []
    const steps = 8
    for (let i = 0; i <= steps; i++) {
      const q = i / steps
      const bulge = q * q * (40 + 70 * gust)
      const px = x0 + (side ? -1 : 1) * q * (wx1 - wx0) * 0.32
      const py = wy0 + q * (wy1 - wy0)
      pts.push([px + (side ? -bulge : bulge) * 0.5, py + Math.sin(7 * t + 6 * q) * 4])
    }
    for (let i = steps; i >= 0; i--) {
      const q = i / steps
      pts.push([x0 + (side ? -1 : 1) * q * (wx1 - wx0) * 0.32, wy0 + q * (wy1 - wy0)])
    }
    c.poly(pts, CREAM, { alpha: 0.42, blur: 5, edge: 0.1, seed: `wlcurtain${side}`, layers: 3 })
  }
  // 光斑：墙上晃
  S.komorebi(c, {
    t, count: 26, seed: 'wlk', alpha: 0.42,
    area: [c.w * 0.15, c.h * 0.5, c.w * 0.85, c.h],
  })
  c.glow(c.w * 0.5, c.h * 0.42, c.w * 0.34, P.light, { strength: 0.22 })
}

/** 歌名：压在麦田远景上。 */
export function titleCard(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.66, seed: 'tc', cloud: 0.5 })
  S.sun(c, [c.w * 0.66, c.h * 0.44], c.h * 0.055, { color: P.light, strength: 0.75 })
  S.hills(c, P, { horizon: 0.66, layers: 2, t, seed: 'tch' })
  S.town(c, P, { horizon: 0.65, scale: 0.7, t, lights: 0.3, smoke: 0.4, seed: 'tct' })
  S.ground(c, P, { horizon: 0.66, t, seed: 'tcg', grass: 0.4 })
  S.wheat(c, P, { t, horizon: 0.66, density: 120, seed: 'tcw' })
  S.motes(c, t, { count: 22, seed: 'tcm', alpha: 0.5 })
  // 歌名：淡入，压在下三分之一（不是居中字卡）
  const fade = smooth(ramp(p.local, 0.4, 1.6))
  if (fade > 0.01) {
    c.text(c.w * 0.5, c.h * 0.78, p.title || '小镇姑娘', {
      size: c.h * 0.072, color: shade(INK, -0.04),
      alpha: fade * 0.9, halo: c.h * 0.007, haloColor: CREAM,
    })
    c.text(c.w * 0.5, c.h * 0.86, p.subtitle || '陶喆 · David Tao', {
      size: c.h * 0.030, color: [86, 74, 96],
      alpha: fade * 0.7, halo: c.h * 0.004, haloColor: CREAM,
    })
  }
}

// ===========================================================================
// 主歌1（8 镜）
// ===========================================================================

/** 两只手牵着：手指扣紧，麦秆从手边扫过。 */
export function handsClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 背景：虚化的麦田
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(P.ground, CREAM, 0.2), { alpha: 0.9, blur: 10, edge: 0, seed: 'hcbg', layers: 2 })
  S.wheat(c, P, { t, horizon: 0.42, density: 70, seed: 'hcw', wind: 1.4 })
  S.komorebi(c, { t, count: 22, seed: 'hck', alpha: 0.4, area: [0, 0, c.w, c.h] })

  // 两只手：画面中央，大特写
  const cx = c.w * 0.5, cy = c.h * 0.52
  const size = c.h * 0.30
  // 握紧/松开：整只手在动，不是只有指尖抖
  //
  // 上一版只有 `sin(t*2.2)*size*0.012`——0.4% 身位，12fps 下看不出来。
  // 特写镜头画面大半是手，手不动 = 整帧不动。现在幅度给到 4%，
  // 并且做成「慢慢握紧 → 松一下 → 再握紧」，看得出是个动作而不是噪声。
  const squeeze = Math.sin(t * 2.4) * size * 0.040 + k * size * 0.02
  c.poly([
    [cx - size * 1.5, cy + size * 0.5], [cx - size * 0.35, cy + size * 0.15],
    [cx - size * 0.30, cy + size * 0.55], [cx - size * 1.4, cy + size * 1.1],
  ], [206, 128, 112], { alpha: 0.88, blur: 5, edge: 0.2, seed: 'hcsl', layers: 2 })
  c.poly([
    [cx + size * 1.5, cy + size * 0.5], [cx + size * 0.35, cy + size * 0.15],
    [cx + size * 0.30, cy + size * 0.55], [cx + size * 1.4, cy + size * 1.1],
  ], [132, 148, 176], { alpha: 0.88, blur: 5, edge: 0.2, seed: 'hcsr', layers: 2 })
  // 手
  c.blob(cx - size * 0.30 - squeeze, cy, size * 0.40, [246, 214, 190], {
    alpha: 0.96, blur: size * 0.03, seed: 'hchl', squash: 0.86,
  })
  c.blob(cx + size * 0.30 + squeeze, cy, size * 0.40, [244, 210, 186], {
    alpha: 0.96, blur: size * 0.03, seed: 'hchr', squash: 0.86,
  })
  // 手指：扣在一起的几道弧
  for (let i = 0; i < 4; i++) {
    const fy = cy - size * 0.22 + i * size * 0.15
    c.ink(arcPoints(cx, fy, size * 0.36, size * 0.12, -0.2 * Math.PI, 0.2 * Math.PI, 7),
      [214, 168, 148], { width: size * 0.05, alpha: 0.75, t, seed: `hcf${i}`, boil: 1.2 })
  }
  // 麦秆从前景扫过
  for (let i = 0; i < 5; i++) {
    const x = c.w * (0.1 + i * 0.2) + Math.sin(t * 1.6 + i) * 18
    c.ink([[x, c.h + 20], [x + 30, c.h * 0.5]], mix(P.ground2, [180, 150, 100], 0.4), {
      width: 3, alpha: 0.4, t, seed: `hcstalk${i}`, boil: 2,
    })
  }
  c.glow(cx, cy, c.w * 0.4, P.light, { strength: 0.18 })
}



/** 她抬头看天：下巴抬高，星子一颗颗亮。 */
export function lookUp(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.80, seed: 'lu', cloud: 0.3 })
  // 星子一颗颗亮起来
  S.stars(c, {
    t, count: 90, area: [0, 0, c.w, c.h * 0.55], seed: 'lus',
    alpha: 0.4 + k * 0.55,
  })
  S.hills(c, P, { horizon: 0.80, layers: 2, t, seed: 'luh' })
  S.ground(c, P, { horizon: 0.80, t, seed: 'lug', grass: 0.4 })
  S.wheat(c, P, { t, horizon: 0.80, density: 80, seed: 'luw' })
  // 她：仰头
  const gx = c.w * 0.38
  S.person(c, gx, c.h * 0.97, c.h * 0.50, {
    kind: 'girl', facing: 1, t, pose: 'look_up', seed: 'lugirl',
    cloth: [206, 128, 112], hair: [62, 44, 50], look: -0.3, view: 'side',
  })
  S.motes(c, t, { count: 16, seed: 'lum', alpha: 0.45 })
}

/** 麦田远景：两个人很小，一整片麦浪。 */
export function fieldWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.58, seed: 'fw', cloud: 0.7 })
  S.sun(c, [c.w * 0.24, c.h * 0.24], c.h * 0.048, { color: P.light, strength: 0.6 })
  S.hills(c, P, { horizon: 0.58, layers: 3, t, seed: 'fwh' })
  S.ground(c, P, { horizon: 0.58, t, seed: 'fwg', grass: 0.5 })
  // 两个人：很小，站在远处
  S.person(c, c.w * 0.44, c.h * 0.72, c.h * 0.14, {
    kind: 'girl', facing: 1, t, seed: 'fwg1', cloth: [206, 128, 112],
    hair: [62, 44, 50], view: 'back',
  })
  S.person(c, c.w * 0.50, c.h * 0.72, c.h * 0.145, {
    kind: 'boy', facing: -1, t, seed: 'fwb1', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118], view: 'back',
  })
  // 整片麦浪：密度高，风大
  S.wheat(c, P, { t, horizon: 0.62, density: 220, seed: 'fww', wind: 1.5 })
  S.motes(c, t, { count: 20, seed: 'fwm', alpha: 0.4 })
}

/** 并肩往前走：跟拍，麦穗掠过。 */
export function fieldWalk(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.52, seed: 'fwl' })
  S.sun(c, [c.w * 0.78, c.h * 0.20], c.h * 0.05, { color: P.light, strength: 0.55 })
  S.hills(c, P, { horizon: 0.52, layers: 2, t, seed: 'fwlh' })
  S.ground(c, P, { horizon: 0.52, t, seed: 'fwlg', grass: 0.4 })
  const gy = c.h * 1.02
  const h = c.h * 0.82
  const gx = c.w * (0.32 + 0.05 * k)
  const bx = gx + c.w * 0.20
  const girl = S.person(c, gx, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'fwlg1',
    cloth: [206, 128, 112], hair: [62, 44, 50], view: 'side',
  })
  const boy = S.person(c, bx, gy, h, {
    kind: 'boy', facing: -1, t, pose: 'walk', seed: 'fwlb1',
    hair: [44, 38, 44], cloth: [132, 148, 176], cloth2: [84, 92, 118], view: 'side',
  })
  // 牵手：两只手重叠在同一处，手指交扣。
  //
  // 上一版是「各画各的手，再用一条线连起来」——线贴在手上，
  // 读起来是「两个人被一根绳子连着」，不是「手扣在一起」。
  // 现在走 contact.js 的 holdHands()：两只手都画在中点上，一前一后。
  holdHands(c, girl.hand, boy.hand, {
    t, size: h * 0.115, seed: 'fwl',
    skinA: [247, 216, 194], skinB: [244, 212, 190],
  })
  S.wheat(c, P, { t, horizon: 0.52, density: 180, seed: 'fwlw', wind: 1.3 })
  S.motes(c, t, { count: 18, seed: 'fwlm', alpha: 0.42 })
}

/** 手伸向桌上的通知单：指尖碰到纸边。 */
export function letterHands(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  // 屋内
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(shade(P.sky[1], 0.22), [152, 134, 116], 0.32), {
      alpha: 0.92, blur: 7, edge: 0, seed: 'lhw', layers: 2,
    })
  // 桌面
  const deskY = c.h * 0.68
  c.poly(rectPoints(-40, deskY, c.w + 40, c.h + 40), mix(P.ground2, [130, 98, 74], 0.5), {
    alpha: 0.88, blur: 4, edge: 0.12, seed: 'lhdesk', layers: 2,
  })
  // 通知单
  const px = c.w * 0.40, py = c.h * 0.74
  const size = c.h * 0.15
  c.poly(rectPoints(px - size * 0.75, py - size * 0.5, px + size * 0.75, py + size * 0.5),
    [252, 247, 234], { alpha: 0.95, blur: 2, edge: 0.22, wobble: 1.5, seed: 'lhpaper', layers: 2 })
  // 纸上的字（短横线暗示）
  for (let i = 0; i < 4; i++) {
    const ly = py - size * 0.26 + i * size * 0.16
    c.ink([[px - size * 0.52, ly], [px - size * 0.52 + size * (i === 0 ? 0.92 : 0.72), ly]],
      [176, 166, 156], { width: 3, alpha: 0.5, t, seed: `lhln${i}`, boil: 0.4, taper: false })
  }
  // 红章
  c.blob(px + size * 0.42, py + size * 0.26, size * 0.13, [188, 82, 74], {
    alpha: 0.5, blur: 1.6, seed: 'lhstamp', wobble: 0.12,
  })
  // 手从右边伸进来，指尖碰到纸边
  const reach = smooth(ramp(p.local, 0.2, Math.max(0.8, p.dur * 0.7)))
  const hx = c.w * (1.0 - 0.42 * reach)
  const hy = c.h * (0.86 - 0.10 * reach)
  c.poly([
    [hx + c.w * 0.22, c.h + 60], [hx + c.w * 0.03, hy + c.h * 0.03],
    [hx - c.w * 0.04, hy], [hx + c.w * 0.18, c.h + 60],
  ], [132, 148, 176], { alpha: 0.9, blur: c.h * 0.012, edge: 0.18, seed: 'lhsl', layers: 2 })
  c.blob(hx, hy, c.h * 0.042, [246, 214, 190], {
    alpha: 0.95, blur: c.h * 0.008, seed: 'lhhand', squash: 0.8,
  })
  // 指尖
  c.ink([[hx - c.w * 0.02, hy - c.h * 0.01], [hx - c.w * 0.055, hy - c.h * 0.012]],
    [228, 190, 168], { width: c.h * 0.014, alpha: 0.8, t, seed: 'lhfinger', taper: false })
  c.glow(px, py, c.w * 0.30, P.light, { strength: 0.16 })
}

/** 通知单特写：红章、折痕、纸的纤维。 */
export function letterClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(shade(P.sky[1], 0.25), [150, 132, 114], 0.3), {
      alpha: 0.92, blur: 8, edge: 0, seed: 'lcw', layers: 2,
    })
  // 纸：占满画面大部分
  const px = c.w * 0.5, py = c.h * 0.5
  const w = c.w * 0.62, h = c.h * 0.72
  c.poly(rectPoints(px - w / 2, py - h / 2, px + w / 2, py + h / 2),
    [253, 248, 236], { alpha: 0.97, blur: 3, edge: 0.2, wobble: 2, seed: 'lcpaper', layers: 3 })
  // 折痕
  c.ink([[px - w / 2, py - h * 0.1], [px + w / 2, py - h * 0.12]],
    [226, 218, 206], { width: 2, alpha: 0.6, t, seed: 'lcfold', taper: false })
  // 文字行
  for (let i = 0; i < 6; i++) {
    const ly = py - h * 0.32 + i * h * 0.11
    const len = w * (i === 0 ? 0.56 : 0.42 + hash01(`lcl${i}`) * 0.2)
    c.ink([[px - w * 0.34, ly], [px - w * 0.34 + len, ly]],
      [168, 158, 148], { width: 4, alpha: 0.55, t, seed: `lcln${i}`, boil: 0.5, taper: false })
  }
  // 红章：大一点，压在右下
  const sx = px + w * 0.24, sy = py + h * 0.26
  c.blob(sx, sy, h * 0.11, [186, 76, 68], { alpha: 0.42, blur: 3, seed: 'lcstamp', wobble: 0.14 })
  c.ink(arcPoints(sx, sy, h * 0.08, h * 0.08, 0, Math.PI * 2, 16), [186, 76, 68], {
    width: 3, alpha: 0.4, t, seed: 'lcstampring', boil: 0.6,
  })
  // 纸纤维：细密短线
  const ctx = c.ctx
  ctx.save()
  ctx.strokeStyle = rgb([232, 224, 210])
  for (let i = 0; i < 60; i++) {
    const fx = px - w / 2 + hash01(`lcfx${i}`) * w
    const fy = py - h / 2 + hash01(`lcfy${i}`) * h
    ctx.globalAlpha = 0.25
    ctx.lineWidth = 1
    ctx.beginPath()
    ctx.moveTo(fx, fy)
    ctx.lineTo(fx + hashRange(`lcfd${i}`, -6, 6), fy + hashRange(`lcfv${i}`, -3, 3))
    ctx.stroke()
  }
  ctx.restore()
  c.glow(px, py - h * 0.2, c.w * 0.3, P.light, { strength: 0.14 })
}



// ===========================================================================
// 副歌1（11 镜）：麦田离别 —— 全是不同景别，不再是「一个远景挂 13 秒」
// ===========================================================================

/** 两个背影：麦田尽头，天色暗。 */
export function twoBacksWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.60, seed: 'tbw', cloud: 0.5 })
  S.sun(c, [c.w * 0.22, c.h * 0.26], c.h * 0.05, { color: P.light, strength: 0.5 })
  S.hills(c, P, { horizon: 0.60, layers: 3, t, seed: 'tbwh' })
  S.town(c, P, { horizon: 0.59, scale: 0.6, t, lights: 0.4, smoke: 0.4, seed: 'tbwt' })
  S.ground(c, P, { horizon: 0.60, t, seed: 'tbwg', grass: 0.5 })
  const gy = c.h * 0.90
  const h = c.h * 0.30
  S.person(c, c.w * 0.42, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'tbwg1', cloth: [206, 128, 112],
    hair: [62, 44, 50], view: 'back',
  })
  S.person(c, c.w * 0.52, gy, h, {
    kind: 'boy', facing: -1, t, seed: 'tbwb1', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118], view: 'back',
  })
  S.wheat(c, P, { t, horizon: 0.60, density: 160, seed: 'tbww', wind: 1.2 })
  S.motes(c, t, { count: 18, seed: 'tbwm', alpha: 0.4 })
}

/** 中景：肩膀挨着，风吹衣角。 */
export function twoBacksMid(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.46, seed: 'tbm', cloud: 0.4 })
  S.sun(c, [c.w * 0.26, c.h * 0.22], c.h * 0.055, { color: P.light, strength: 0.55 })
  S.hills(c, P, { horizon: 0.46, layers: 2, t, seed: 'tbmh' })
  S.ground(c, P, { horizon: 0.46, t, seed: 'tbmg', grass: 0.4 })
  const gy = c.h * 1.0
  const h = c.h * 0.86
  S.person(c, c.w * 0.40, gy, h * 0.95, {
    kind: 'girl', facing: 1, t, seed: 'tbmg1', cloth: [206, 128, 112],
    hair: [62, 44, 50], view: 'back',
  })
  S.person(c, c.w * 0.58, gy, h, {
    kind: 'boy', facing: -1, t, seed: 'tbmb1', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118], view: 'back',
  })
  S.wheat(c, P, { t, horizon: 0.46, density: 130, seed: 'tbmw', wind: 1.4 })
  S.motes(c, t, { count: 14, seed: 'tbmm', alpha: 0.35 })
}

/** 手松开：手指一根根分开，慢动作。 */
export function handLetGo(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40),
    mix(shade(P.ground, 0.3), [70, 74, 96], 0.4), {
      alpha: 0.92, blur: 9, edge: 0, seed: 'hlgbg', layers: 2,
    })
  S.wheat(c, P, { t, horizon: 0.36, density: 60, seed: 'hlgw', wind: 1.2 })
  const cx = c.w * 0.5, cy = c.h * 0.52
  const size = c.h * 0.28
  // 两只手越离越远
  const gap = size * (0.22 + k * 0.75)
  // 左手
  c.blob(cx - gap, cy, size * 0.38, [246, 214, 190], {
    alpha: 0.95, blur: size * 0.03, seed: 'hlgl', squash: 0.85,
  })
  c.poly([
    [cx - gap - size * 1.3, cy + size * 0.4], [cx - gap - size * 0.2, cy + size * 0.12],
    [cx - gap - size * 0.18, cy + size * 0.5], [cx - gap - size * 1.2, cy + size * 1.0],
  ], [206, 128, 112], { alpha: 0.85, blur: 5, edge: 0.18, seed: 'hlgsl', layers: 2 })
  // 右手
  c.blob(cx + gap, cy, size * 0.38, [244, 210, 186], {
    alpha: 0.95, blur: size * 0.03, seed: 'hlgr', squash: 0.85,
  })
  c.poly([
    [cx + gap + size * 1.3, cy + size * 0.4], [cx + gap + size * 0.2, cy + size * 0.12],
    [cx + gap + size * 0.18, cy + size * 0.5], [cx + gap + size * 1.2, cy + size * 1.0],
  ], [132, 148, 176], { alpha: 0.85, blur: 5, edge: 0.18, seed: 'hlgsr', layers: 2 })
  // 手指：最后勾一下再分开
  const hook = Math.max(0, 1 - k * 1.6)
  for (let i = 0; i < 3; i++) {
    const fy = cy - size * 0.14 + i * size * 0.14
    c.ink(arcPoints(cx - gap + size * 0.2, fy, size * 0.16, size * 0.08,
      -0.2 * Math.PI, 0.3 * Math.PI, 6), [214, 168, 148], {
        width: size * 0.042, alpha: 0.7 * hook, t, seed: `hlgf${i}`, boil: 1,
      })
  }
  // 中间断开的地方：一点光
  c.glow(cx, cy, size * 0.5, [255, 230, 190], { strength: 0.25 * k })
}

/** 他一个人站着：背影，麦浪在腿边。 */
export function boyBack(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.52, seed: 'bb', cloud: 0.5 })
  S.sun(c, [c.w * 0.80, c.h * 0.28], c.h * 0.055, { color: P.light, strength: 0.55 })
  S.hills(c, P, { horizon: 0.52, layers: 2, t, seed: 'bbh' })
  S.ground(c, P, { horizon: 0.52, t, seed: 'bbg', grass: 0.5 })
  const gy = c.h * 1.02
  S.person(c, c.w * (0.44 + 0.02 * k), gy, c.h * 0.82, {
    kind: 'boy', facing: 1, t, seed: 'bboy', hair: [44, 38, 44],
    cloth: [132, 148, 176], cloth2: [84, 92, 118], view: 'back',
  })
  S.wheat(c, P, { t, horizon: 0.52, density: 170, seed: 'bbw', wind: 1.3 })
  S.motes(c, t, { count: 14, seed: 'bbm', alpha: 0.35 })
}

/** 她越走越远：从大变小。 */
export function girlWalkAway(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.54, seed: 'gwa', cloud: 0.5 })
  S.sun(c, [c.w * 0.76, c.h * 0.26], c.h * 0.05, { color: P.light, strength: 0.6 })
  S.hills(c, P, { horizon: 0.54, layers: 2, t, seed: 'gwah' })
  S.town(c, P, { horizon: 0.53, scale: 0.5, t, lights: 0.3, smoke: 0.3, seed: 'gwat' })
  S.ground(c, P, { horizon: 0.54, t, seed: 'gwag', grass: 0.4 })
  // 从大变小
  const h = c.h * (0.62 - 0.48 * k)
  const gy = c.h * (1.0 - 0.30 * k)
  const gx = c.w * (0.42 + 0.22 * k)
  S.person(c, gx, gy, h, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'gwag1',
    cloth: [206, 128, 112], hair: [62, 44, 50], view: 'back',
  })
  S.wheat(c, P, { t, horizon: 0.54, density: 150, seed: 'gwaw', wind: 1.2 })
  S.motes(c, t, { count: 12, seed: 'gwam', alpha: 0.3 })
}

/** 夜空全景：银河斜铺，流星。 */
export function starsWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.78, seed: 'sw', cloud: 0, kind: 'clear' })
  // 银河：一条斜的亮带
  const ctx = c.ctx
  ctx.save()
  ctx.translate(c.w * 0.5, c.h * 0.4)
  ctx.rotate(-0.35)
  const g = ctx.createLinearGradient(-c.w * 0.6, 0, c.w * 0.6, 0)
  g.addColorStop(0, rgb([200, 210, 240], 0))
  g.addColorStop(0.5, rgb([220, 228, 250], 0.22))
  g.addColorStop(1, rgb([200, 210, 240], 0))
  ctx.fillStyle = g
  ctx.fillRect(-c.w * 0.6, -c.h * 0.06, c.w * 1.2, c.h * 0.12)
  ctx.restore()
  S.stars(c, { t, count: 180, area: [0, 0, c.w, c.h * 0.74], seed: 'sws', alpha: 0.9 })
  // 流星
  const phase = ((t - (p.start || 0)) % 4.5) / 4.5
  if (phase < 0.2) {
    const pr = phase / 0.2
    const sx = c.w * (0.2 + 0.5 * pr)
    const sy = c.h * (0.1 + 0.2 * pr)
    c.ink([[sx - c.w * 0.10, sy - c.h * 0.055], [sx, sy]], [255, 250, 226], {
      width: 3, alpha: 0.8 * (1 - pr), t, seed: 'swmeteor', boil: 0.3, taper: false,
    })
    c.glow(sx, sy, c.h * 0.06, [255, 250, 226], { strength: 0.5 * (1 - pr) })
  }
  // 地平线要有实景：远山 + 小镇灯火 + 一道麦田剪影。
  //
  // 只给「星空 + 银河」的画面里没有高频细节，镜头运动在均匀渐变上
  // 不产生像素变化（实测帧差 1.85/255）。加了地面轮廓之后，
  // 镜头一动，山脊和麦浪的边缘就在动，帧差立刻上去。
  S.hills(c, P, { horizon: 0.78, layers: 2, t, seed: 'swh' })
  S.town(c, P, { horizon: 0.77, scale: 0.5, t, lights: 0.8, smoke: 0.3, seed: 'swt' })
  S.ground(c, P, { horizon: 0.78, t, seed: 'swg', grass: 0.3 })
  S.wheat(c, P, { t, horizon: 0.82, density: 210, seed: 'sww', wind: 1.4 })
  S.motes(c, t, { count: 12, seed: 'swm', alpha: 0.3 })
}

/** 星子被连起来：连成房子轮廓。 */
export function constellationDraw(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.80, seed: 'cd', cloud: 0, kind: 'clear' })
  S.stars(c, { t, count: 160, area: [0, 0, c.w, c.h * 0.76], seed: 'cds', alpha: 0.85 })
  S.moon(c, [c.w * 0.16, c.h * 0.14], c.h * 0.038, { strength: 0.7 })

  // 前景：一道麦田剪影压在画面下缘。
  //
  // 为什么必须加：这个镜头原来是「均匀夜空 + 十几个点」——画面里没有
  // 任何高频细节，镜头运动（缩放/横移）在均匀渐变上不产生任何像素变化。
  // 实测帧差只有 1.44/255，是全片最静的镜头之一。
  // 加了麦浪剪影之后，运动有了「参照物」，边缘一移动就是可见变化。
  S.hills(c, P, { horizon: 0.86, layers: 1, t, seed: 'cdhill' })
  S.wheat(c, P, { t, horizon: 0.90, density: 170, seed: 'cdw', wind: 1.5 })

  // 房子轮廓：一笔一笔连起来
  const baseX = 0.36, baseY = 0.26
  const pts = [
    [baseX, baseY + 0.20], [baseX + 0.09, baseY + 0.10],
    [baseX + 0.18, baseY + 0.20], [baseX + 0.18, baseY + 0.34],
    [baseX, baseY + 0.34], [baseX, baseY + 0.20],
    [baseX + 0.09, baseY + 0.02],
  ].map(([x, y]) => [c.w * x, c.h * y])
  const draw = smooth(ramp(p.local, 0.3, Math.max(1.2, p.dur * 0.8)))
  for (let i = 0; i < pts.length - 1; i++) {
    const seg = smooth(ramp(draw, i / (pts.length - 1), (i + 1) / (pts.length - 1)))
    if (seg <= 0.01) continue
    const a = pts[i], b = pts[i + 1]
    const end = [a[0] + (b[0] - a[0]) * seg, a[1] + (b[1] - a[1]) * seg]
    c.ink([a, end], [255, 246, 214], {
      width: 2.6, alpha: 0.7 * draw, t, seed: `cdl${i}`, boil: 0.4, taper: false,
    })
  }
  pts.forEach(([x, y], i) => {
    c.glow(x, y, c.h * 0.05, [255, 250, 226], { strength: 0.55 * draw })
    c.blob(x, y, c.h * 0.010, [255, 252, 236], {
      alpha: 0.95 * draw, blur: 2.5, seed: `cdn${i}`, wobble: 0.05, edge: 0,
    })
  })
  S.motes(c, t, { count: 14, seed: 'cdm', alpha: 0.3 })
}

/** 星座收成一朵花：花瓣一层层打开。 */
export function constellationBloom(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.82, seed: 'cb', cloud: 0, kind: 'clear' })
  S.stars(c, { t, count: 150, area: [0, 0, c.w, c.h * 0.78], seed: 'cbs', alpha: 0.8 })
  // 前景麦田剪影（同上：给镜头运动一个参照物）
  S.hills(c, P, { horizon: 0.88, layers: 1, t, seed: 'cbhill' })
  S.wheat(c, P, { t, horizon: 0.92, density: 160, seed: 'cbw', wind: 1.5 })

  const cx = c.w * 0.5, cy = c.h * 0.44
  const bloom = smooth(ramp(p.local, 0.2, Math.max(1.0, p.dur * 0.85)))
  // 花瓣：6 片，一层层开
  for (let i = 0; i < 6; i++) {
    const delay = i * 0.08
    const b = smooth(ramp(bloom, delay, delay + 0.5))
    if (b <= 0.01) continue
    const angle = (i / 6) * Math.PI * 2 + t * 0.35
    const r = c.h * 0.13 * b
    c.blob(cx + Math.cos(angle) * r, cy + Math.sin(angle) * r,
      c.h * 0.055 * b, [255, 236, 214], {
        alpha: 0.55 * b, blur: c.h * 0.014, seed: `cbp${i}`, wobble: 0.1,
      })
  }
  c.glow(cx, cy, c.h * 0.22, [255, 240, 200], { strength: 0.5 * bloom })
  c.blob(cx, cy, c.h * 0.036 * bloom, [255, 214, 140], {
    alpha: 0.9 * bloom, blur: c.h * 0.008, seed: 'cbcore',
  })
  S.motes(c, t, { count: 12, seed: 'cbm', alpha: 0.3 })
}

/** 月亮特写：环形山、光晕。 */
export function moonClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.88, seed: 'mc', cloud: 0, kind: 'clear' })
  S.stars(c, { t, count: 130, area: [0, 0, c.w, c.h * 0.84], seed: 'mcs', alpha: 0.75 })
  // 月亮：大特写，慢慢推
  const r = c.h * (0.26 + 0.03 * k)
  S.moon(c, [c.w * 0.52, c.h * 0.44], r, { strength: 1.1 })
  S.hills(c, P, { horizon: 0.88, layers: 2, t, seed: 'mch' })
  S.wheat(c, P, { t, horizon: 0.92, density: 150, seed: 'mcw', wind: 1.2 })
  S.motes(c, t, { count: 10, seed: 'mcm', alpha: 0.3 })
}

/** 他仰头：眼睛里映着星。 */
export function boyLookUp(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.84, seed: 'blu', cloud: 0.2 })
  S.stars(c, { t, count: 100, area: [0, 0, c.w, c.h * 0.6], seed: 'blus', alpha: 0.85 })
  S.moon(c, [c.w * 0.76, c.h * 0.16], c.h * 0.04, { strength: 0.7 })
  S.hills(c, P, { horizon: 0.84, layers: 2, t, seed: 'bluh' })
  S.ground(c, P, { horizon: 0.84, t, seed: 'blug', grass: 0.3 })
  // 他：仰头，侧脸
  const gx = c.w * 0.40
  const gy = c.h * 0.99
  const h = c.h * 0.72
  S.person(c, gx, gy, h, {
    kind: 'boy', facing: 1, t, pose: 'look_up', seed: 'bluboy',
    hair: [44, 38, 44], cloth: [120, 136, 168], cloth2: [76, 84, 110],
    look: -0.28, view: 'side',
  })
  // 眼睛里映星：在头部位置点两个小亮点
  const headY = gy - h + h * 0.115 * 1.02
  for (const side of [-1, 1]) {
    c.glow(gx + side * h * 0.041, headY - h * 0.01, h * 0.012, [255, 250, 226],
      { strength: 0.6 })
  }
  S.wheat(c, P, { t, horizon: 0.84, density: 70, seed: 'bluw' })
}

/** 麦田夜景全景：暗蓝麦浪，远处灯火。 */
export function fieldNightWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.56, seed: 'fnw', cloud: 0.3 })
  S.stars(c, { t, count: 90, area: [0, 0, c.w, c.h * 0.45], seed: 'fnws', alpha: 0.75 })
  S.moon(c, [c.w * 0.20, c.h * 0.18], c.h * 0.038, { strength: 0.65 })
  S.hills(c, P, { horizon: 0.56, layers: 3, t, seed: 'fnwh' })
  S.town(c, P, { horizon: 0.55, scale: 0.5, t, lights: 0.7, smoke: 0.3, seed: 'fnwt' })
  S.ground(c, P, { horizon: 0.56, t, seed: 'fnwg', grass: 0.3 })
  S.wheat(c, P, { t, horizon: 0.60, density: 200, seed: 'fnww', wind: 1.3 })
  S.motes(c, t, { count: 14, seed: 'fnwm', alpha: 0.3 })
}

// ===========================================================================
// 主歌2（6 镜）：进城
// ===========================================================================

/** 进城：高楼从两侧压过来。 */
export function cityEnter(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.70, seed: 'ce', cloud: 0.4 })
  // 楼群：从两侧往中间压
  S.cityBlocks(c, P, { t, horizon: 0.74, layers: 3, seed: 'cec', lit: 0.4, lights: 0.3, recede: -k * 0.15 })
  S.ground(c, P, { horizon: 0.70, t, seed: 'ceg', grass: 0 })
  // 前景：两侧的楼角，把画面框住（压迫感）
  for (const side of [0, 1]) {
    const x0 = side ? c.w * (0.86 - 0.04 * k) : -40
    const x1 = side ? c.w + 40 : c.w * (0.14 + 0.04 * k)
    c.poly([[x0, -40], [x1, -40], [x1 + (side ? 20 : -20), c.h + 40], [x0, c.h + 40]],
      shade(P.build[2], 0.3), { alpha: 0.94, blur: 3, edge: 0.1, seed: `cefg${side}`, layers: 2 })
  }
  // 她：小，走在中间
  S.person(c, c.w * 0.48, c.h * 0.96, c.h * 0.34, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'cegirl',
    cloth: [212, 118, 104], hair: [52, 38, 44], view: 'back',
  })
  S.motes(c, t, { count: 12, seed: 'cem', alpha: 0.3 })
}

/** 人潮：无数背影走过，她夹在中间。 */
export function cityCrowd(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.sky(c, P, { t, horizon: 0.62, seed: 'cc', cloud: 0.3 })
  S.cityBlocks(c, P, { t, horizon: 0.66, layers: 2, seed: 'ccc', lit: 0.35, lights: 0.25 })
  S.ground(c, P, { horizon: 0.62, t, seed: 'ccg', grass: 0 })
  // 人潮：分两层，远的慢近的快
  for (let layer = 0; layer < 2; layer++) {
    const depth = layer === 0 ? 0.7 : 1.0
    const count = layer === 0 ? 7 : 5
    for (let i = 0; i < count; i++) {
      const speed = (layer === 0 ? 30 : 55)
      const x = ((hash01(`ccx${layer}${i}`) * c.w + t * speed) % (c.w + 200)) - 100
      const h = c.h * (0.26 + 0.16 * depth) * (0.85 + hash01(`cch${layer}${i}`) * 0.3)
      S.person(c, x, c.h * (0.78 + 0.14 * depth), h, {
        kind: i % 2 ? 'boy' : 'girl', facing: 1, t, pose: 'walk',
        seed: `ccp${layer}${i}`,
        cloth: mix([140, 142, 150], [96, 100, 110], hash01(`ccc${layer}${i}`)),
        cloth2: [90, 94, 104], hair: [64, 60, 66],
        skin: [226, 206, 190], alpha: 0.55 + depth * 0.25, view: 'back',
      })
    }
  }
  // 她：穿红裙，显眼
  S.person(c, c.w * 0.46, c.h * 0.94, c.h * 0.44, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'ccgirl',
    cloth: [212, 118, 104], hair: [52, 38, 44], view: 'back',
  })
}

/** 行李箱特写：轮子碾过地砖。 */
export function suitcaseClose(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  S.ground(c, P, { horizon: 0.30, t, seed: 'scg', grass: 0 })
  // 地砖：一块块往后滑（她往前走）
  const tileW = c.w * 0.22
  const offset = (t * 90) % tileW
  for (let i = -1; i < 6; i++) {
    const x = i * tileW - offset
    c.poly([[x, c.h * 0.36], [x + tileW - 6, c.h * 0.36],
      [x + tileW + 30, c.h + 40], [x - 40, c.h + 40]],
      mix(P.ground, [160, 156, 152], 0.4 + (i % 2) * 0.1), {
        alpha: 0.6, blur: 4, edge: 0.06, seed: `sctile${i}`, layers: 2,
      })
  }
  // 箱子：右下，轮子在动
  const bx = c.w * 0.56, by = c.h * 0.78
  const bw = c.w * 0.20, bh = c.h * 0.44
  const shake = Math.sin(t * 12) * 2
  c.poly(rectPoints(bx - bw / 2, by - bh + shake, bx + bw / 2, by + shake),
    [150, 96, 78], { alpha: 0.92, blur: 4, edge: 0.22, wobble: 2, seed: 'sccase', layers: 2 })
  // 箱子上的纹路
  for (let i = 0; i < 3; i++) {
    const ly = by - bh * 0.7 + i * bh * 0.28 + shake
    c.ink([[bx - bw * 0.42, ly], [bx + bw * 0.42, ly]], [110, 70, 56], {
      width: 2, alpha: 0.4, t, seed: `scline${i}`, taper: false,
    })
  }
  // 拉杆
  c.ink([[bx, by - bh + shake], [bx + c.w * 0.008, by - bh - c.h * 0.16 + shake]],
    [96, 66, 56], { width: c.h * 0.012, alpha: 0.8, t, seed: 'scrod', taper: false })
  // 轮子
  for (const side of [-1, 1]) {
    c.blob(bx + side * bw * 0.36, by + shake, c.h * 0.032, [60, 56, 62], {
      alpha: 0.9, blur: 2, seed: `scwheel${side}`,
    })
  }
  // 她的腿和裙摆
  S.person(c, c.w * 0.36, c.h * 1.05, c.h * 0.85, {
    kind: 'girl', facing: 1, t, pose: 'walk', seed: 'scgirl',
    cloth: [212, 118, 104], hair: [52, 38, 44], view: 'side',
  })
  c.glow(c.w * 0.5, c.h * 0.3, c.w * 0.3, P.light, { strength: 0.14 })
}

/** 夜窗全景：整座城的灯，她站在窗前。 */
export function cityWindowWide(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.10), {
    alpha: 0.92, blur: 6, edge: 0, seed: 'cww', layers: 2,
  })
  const wx0 = c.w * 0.06, wy0 = c.h * 0.06
  const wx1 = c.w * 0.94, wy1 = c.h * 0.76
  c.poly(rectPoints(wx0, wy0, wx1, wy1), mix(P.sky[1], CREAM, 0.1), {
    alpha: 0.94, blur: 3, edge: 0.14, seed: 'cwwg', layers: 2,
  })
  S.cityBlocks(c, P, { t, horizon: 0.72, layers: 3, seed: 'cwwc', lit: 0.85, lights: 0.9 })
  // 窗框
  const frame = shade(P.sky[0], 0.28)
  for (let i = 1; i < 3; i++) {
    const x = wx0 + (wx1 - wx0) * i / 3
    c.poly(rectPoints(x - 5, wy0, x + 5, wy1), frame, {
      alpha: 0.8, blur: 1.5, edge: 0.26, seed: `cwwm${i}`,
    })
  }
  c.poly(rectPoints(wx0, (wy0 + wy1) / 2 - 5, wx1, (wy0 + wy1) / 2 + 5), frame, {
    alpha: 0.8, blur: 1.5, edge: 0.26, seed: 'cwwmh',
  })
  // 她：站在窗前，背影
  S.person(c, c.w * 0.30, c.h * 0.94, c.h * 0.56, {
    kind: 'girl', facing: 1, t, seed: 'cwwgirl',
    cloth: [96, 100, 128], hair: [50, 40, 46], alpha: 0.95, view: 'back',
  })
  c.glow(c.w * 0.5, c.h * 0.3, c.w * 0.32, P.light, { strength: 0.2 })
}

/** 玻璃雨：水珠往下滑。 */
export function cityWindowRain(c, t, p) {
  const P = pal(p)
  const k = prog(p)
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.16), {
    alpha: 0.94, blur: 6, edge: 0, seed: 'cwr', layers: 2,
  })
  // 窗外的灯：糊成一片光斑
  S.cityBlocks(c, P, { t, horizon: 0.68, layers: 2, seed: 'cwrc', lit: 0.9, lights: 1.0 })
  c.shadeArea(rectPoints(-40, -40, c.w + 40, c.h + 40), shade(P.sky[0], 0.2),
    { alpha: 0.35, blur: c.h * 0.06 })
  // 玻璃雨：大颗水珠
  S.rainGlass(c, { t, alpha: 0.7, seed: 'cwrg', count: 40 })
  // 拖尾的竖条（雨把灯光拉成线）
  const ctx = c.ctx
  ctx.save()
  for (let i = 0; i < 14; i++) {
    const x = hashRange(`cwrv${i}`, 0, c.w)
    const y = (hash01(`cwro${i}`) * c.h + t * hashRange(`cwrs${i}`, 40, 120)) % c.h
    ctx.globalAlpha = 0.18
    ctx.strokeStyle = rgb(mix(P.light, CREAM, 0.4))
    ctx.lineWidth = 2
    ctx.beginPath()
    ctx.moveTo(x, y - 80)
    ctx.lineTo(x, y)
    ctx.stroke()
  }
  ctx.restore()
  c.glow(c.w * 0.5, c.h * 0.4, c.w * 0.35, P.light, { strength: 0.18 })
}


