/**
 * 角色系统 v3：蜡笔粗线小人。
 *
 * ## 为什么要全部重写
 *
 * 上一版有 **5 处独立实现**的人物：`scenes2.js` 的 `person()`，
 * 加上 4 个特写镜头（`girl_close` / `boy_close` / `girl_window_close` /
 * `train_window_face`）里各自画了一遍脸。比例、五官、上色全不一样，
 * 所以观众看到的是「每换一个景别就换了一个人」——这就是「人物构造很诡异」。
 *
 * ## 造型决定：蜡笔粗线小人
 *
 * 从四种简单造型里选的，理由：
 *
 * 1. **粗线天然掩盖代码画的生硬**。8–14px 的圆头粗线加手绘抖动（boil），
 *    观众读作「手绘动画」，不会去挑「这个椭圆不够圆」。这是像素小人
 *    和几何平涂都做不到的——它们靠精确取胜，一不精确就露馅。
 * 2. **和现有水彩背景能接上**。蜡笔线是半透明的、边缘毛的，
 *    压在纸纹上像同一张纸上画的；平涂矢量会读成「贴纸贴在别的画上」
 *    （huashu 明确列为做坏方式之一）。
 * 3. **简化到极限反而更可靠**。只有眼睛和嘴，表情靠眼形（弯/垂/眯）
 *    和嘴形（弧/线/圆）的组合，不需要鼻子、眉毛、腮红、睫毛。
 *    每多一个部件就多一处「每镜不一样」的风险。
 *
 * ## huashu 的硬要求（交付线第 2/3/6/7 条）
 *
 * - **有脖子、肩、肘、腕**：不能再是「圆头 + 圆角矩形身体」。
 * - **手是手**：能真的握住东西（握手时两只手要扣在一起，不是贴在手边）。
 * - **表演具体**：每次出场有一个和这一镜内容对得上的表情＋姿势。
 * - **和背景同一套画法**：线要抖、要毛、要半透明。
 *
 * ## 停用的东西（huashu 明确列在停用清单）
 *
 * 圆头豆豆眼、腮红、没脖子、身体是圆角矩形——上一版 `person()`
 * 正好四条全中。这一版全部去掉。
 *
 * ## 结构
 *
 * 骨架是**胶囊肢体**（`limb`）：每段肢体是一个圆头胶囊，
 * 先按「全部肢体」描一遍粗黑线得到并集轮廓，再统一填色。
 * 这样关节处不会出现内轮廓线（那是「分段拼起来的人偶」的标志），
 * 整条胳膊读作一个整体。这是 Haring 那套画法的核心手法。
 */

import { rgb, mix, shade, hash01, hashRange, clamp, smooth, ramp } from './paint.js'
import { rng } from './watercolor.js'

// ---------------------------------------------------------------------------
// 蜡笔线
// ---------------------------------------------------------------------------

/**
 * 蜡笔线：把折线采样后加噪声抖动，边缘再叠一层「蜡在纸上蹭」的毛边。
 *
 * ``boil`` 是手绘动画的关键——每秒换 8 次种子，线条自己会「呼吸」。
 * 全片固定种子的话线条死板；换太频繁会闪。8fps 是手绘动画的常见档位。
 */
export function crayonPath(c, pts, opts = {}) {
  const {
    amp = 2.6, seed = 1, closed = false, step = 7, t = 0, boil = 8,
  } = opts
  // boil：按时间换种子，线条会「沸腾」
  const st = boil > 0 ? Math.floor(t * boil) : 0
  const r = rng((seed * 7919 + st * 131 + 13) >>> 0)
  const out = []
  const n = pts.length
  const N = closed ? n : n - 1
  for (let i = 0; i < N; i++) {
    const a = pts[i]
    const b = pts[(i + 1) % n]
    const L = Math.hypot(b[0] - a[0], b[1] - a[1])
    const k = Math.max(1, Math.round(L / step))
    for (let j = 0; j < k; j++) {
      const q = j / k
      out.push([
        a[0] + (b[0] - a[0]) * q + (r() - 0.5) * amp,
        a[1] + (b[1] - a[1]) * q + (r() - 0.5) * amp,
      ])
    }
  }
  if (!closed) {
    const last = pts[n - 1]
    out.push([last[0] + (r() - 0.5) * amp, last[1] + (r() - 0.5) * amp])
  }
  c.beginPath()
  out.forEach((p, i) => (i ? c.lineTo(p[0], p[1]) : c.moveTo(p[0], p[1])))
  if (closed) c.closePath()
  return out
}

/**
 * 画一道蜡笔笔画：主笔 + 两条偏移的毛边。
 *
 * 单条 `stroke` 读起来像矢量线；蜡笔是「一束纤维在纸上蹭」，
 * 所以主笔粗、两侧各一道细而淡的毛边，边缘就有了粉末感。
 */
export function crayonStroke(c, pts, color, opts = {}) {
  const {
    width = 10, alpha = 0.92, t = 0, seed = 1, boil = 8,
    closed = false, amp = 2.6, cap = 'round',
  } = opts
  c.save()
  c.lineJoin = 'round'
  c.lineCap = cap
  // 毛边：先在两侧各画一道淡的、更抖的
  for (const side of [-1, 1]) {
    const off = side * width * 0.34
    const jittered = pts.map((p) => [p[0] + off, p[1] + off * 0.5])
    crayonPath(c, jittered, { amp: amp * 1.7, seed: seed + side * 17, closed, step: 9, t, boil })
    c.strokeStyle = rgb(color, alpha * 0.30)
    c.lineWidth = Math.max(1, width * 0.42)
    c.stroke()
  }
  // 主笔
  crayonPath(c, pts, { amp, seed, closed, step: 7, t, boil })
  c.strokeStyle = rgb(color, alpha)
  c.lineWidth = width
  c.stroke()
  c.restore()
}

// ---------------------------------------------------------------------------
// 胶囊肢体
// ---------------------------------------------------------------------------

/**
 * 粗细变化的胶囊肢体：从 A 到 B，宽度 wA→wB，两端圆头。
 *
 * 两端半圆帽必须朝外（逆时针从 n 走到 n-π）。方向反了帽子会凹进胶囊、
 * 路径自交，粗描边时关节处露洞——huashu 踩过这个坑（「哈林小人被画成奶牛」）。
 */
export function limb(A, B, wA, wB) {
  const p = new Path2D()
  const ang = Math.atan2(B[1] - A[1], B[0] - A[0])
  const n = ang + Math.PI / 2
  p.moveTo(A[0] + Math.cos(n) * wA / 2, A[1] + Math.sin(n) * wA / 2)
  p.lineTo(B[0] + Math.cos(n) * wB / 2, B[1] + Math.sin(n) * wB / 2)
  p.arc(B[0], B[1], wB / 2, n, n - Math.PI, true)
  p.lineTo(A[0] - Math.cos(n) * wA / 2, A[1] - Math.sin(n) * wA / 2)
  p.arc(A[0], A[1], wA / 2, n - Math.PI, n - 2 * Math.PI, true)
  p.closePath()
  return p
}

/** 二骨 IK：肩 S、目标 T、上臂 a、前臂 b，返回肘 E 与手 H。 */
export function ik2(S, T, a, b, bendSign = 1) {
  let dx = T[0] - S[0]
  let dy = T[1] - S[1]
  let d = Math.hypot(dx, dy)
  d = Math.min(d, a + b - 0.01)
  const ang = Math.atan2(dy, dx)
  const cosA = clamp((a * a + d * d - b * b) / (2 * a * d), -1, 1)
  const e = ang + bendSign * Math.acos(cosA)
  return {
    E: [S[0] + Math.cos(e) * a, S[1] + Math.sin(e) * a],
    H: [S[0] + Math.cos(ang) * d, S[1] + Math.sin(ang) * d],
  }
}

// ---------------------------------------------------------------------------
// 骨架：比例定死，全片不变
// ---------------------------------------------------------------------------

/**
 * 头身比与各关节的相对位置。
 *
 * **这是全片唯一的比例来源**。所有景别（远景小人、中景、特写）
 * 都从这里取数，只是 `height` 不同——所以不管画面里的人是 60px 还是 600px，
 * 头身比、肩宽、肘位、手的位置关系完全一致。上一版每处各写一套，
 * 才出现「换个景别就换个人」。
 *
 * 单位是身高的比例。``head`` 是头的直径（不是半径）。
 */
export const PROPORTION = {
  head: 0.235,        // 头径 / 身高（约 4.3 头身：简笔但有脖子）
  neck: 0.045,        // 脖子长度
  shoulder: 0.145,    // 肩宽（半宽 / 身高）
  torso: 0.30,        // 肩到胯
  upperArm: 0.155,    // 上臂长
  foreArm: 0.145,     // 前臂长
  thigh: 0.20,        // 大腿
  shin: 0.19,         // 小腿
  armW: 0.055,        // 上臂粗
  wristW: 0.042,      // 手腕粗
  legW: 0.075,        // 大腿粗
  ankleW: 0.055,      // 脚踝粗
}

/**
 * 算骨架关节点。返回所有关键位置，单位是像素。
 *
 * @param x       脚底中心的 x
 * @param groundY 脚底 y
 * @param height  身高（像素）
 * @param opts    facing 朝向 / pose 姿势 / t 时间 / phase 相位
 */
export function skeleton(x, groundY, height, opts = {}) {
  const {
    facing = 1, pose = 'stand', t = 0, phase = 0, look = 0,
  } = opts
  const P = PROPORTION
  const headD = height * P.head
  const headR = headD / 2

  // 走路/跑步的节奏：一个循环两步
  const speed = pose === 'run' ? 6.5 : pose === 'walk' ? 3.4 : 0
  const stepPhase = t * speed + phase
  // 上下颠：走路时身体在两步之间抬落两次
  const bob = speed
    ? Math.abs(Math.sin(stepPhase)) * height * (pose === 'run' ? 0.055 : 0.030)
    : Math.sin(t * 1.8 + phase) * height * 0.010   // 站着也有呼吸

  const footY = groundY - bob
  const hipY = footY - height * (P.thigh + P.shin)
  const shoulderY = hipY - height * P.torso
  const neckY = shoulderY - height * P.neck
  const headCY = neckY - headR * 0.94
  const headCX = x + facing * headR * 0.04 + look * headR * 0.18

  const halfShoulder = height * P.shoulder
  const halfHip = height * P.shoulder * 0.72

  // 迈步：左右腿反相
  const swing = speed ? Math.sin(stepPhase) * height * (pose === 'run' ? 0.13 : 0.085) : 0
  const kneeLift = speed ? Math.max(0, Math.sin(stepPhase)) * height * 0.035 : 0

  const legs = [-1, 1].map((side) => {
    const s = side * swing
    const hip = [x + side * halfHip, hipY]
    const knee = [x + side * halfHip + s * 0.55, hipY + height * P.thigh - kneeLift * side * 0.4]
    const foot = [x + side * halfHip * 0.9 + s, footY - Math.abs(s) * 0.12]
    return { side, hip, knee, foot }
  })

  // 手臂：走路时前后摆，和腿反相
  const armSwing = speed ? Math.sin(stepPhase) * height * 0.075 : 0
  const arms = [-1, 1].map((side) => {
    const shoulder = [x + side * halfShoulder, shoulderY + height * 0.018]
    let target
    if (pose === 'hold') {
      // 牵手：手往前下方伸，等着被另一只手握住
      target = [x + facing * height * 0.20, hipY + height * 0.10]
    } else if (pose === 'hug') {
      // 拥抱：手臂抬起来环抱
      target = [x + facing * height * 0.16, shoulderY - height * 0.02]
    } else if (pose === 'reach') {
      target = [x + facing * height * 0.26, shoulderY + height * 0.06]
    } else if (pose === 'look_up') {
      target = [x + side * halfShoulder * 1.15, hipY - height * 0.02]
    } else if (pose === 'run') {
      target = [
        x + side * halfShoulder * 1.1 + armSwing * side,
        shoulderY + height * 0.20 + Math.sin(stepPhase) * height * 0.06 * side,
      ]
    } else {
      target = [
        x + side * halfShoulder * 1.12 + armSwing * side,
        hipY + height * 0.06 - Math.abs(armSwing) * 0.15,
      ]
    }
    const { E, H } = ik2(shoulder, target, height * P.upperArm, height * P.foreArm, side * facing)
    return { side, shoulder, elbow: E, hand: H }
  })

  return {
    height, headR, headD,
    head: [headCX, headCY + bob * 0.35],
    neck: [x, neckY],
    shoulder: [x, shoulderY],
    hip: [x, hipY],
    legs, arms,
    facing, pose, bob,
    halfShoulder, halfHip,
    ground: [x, groundY],
  }
}

// ---------------------------------------------------------------------------
// 表情：只有眼睛和嘴
// ---------------------------------------------------------------------------

/**
 * 表情表。每种只有眼形和嘴形两个参数。
 *
 * huashu 要求「表演是具体的」——不是只眨眼。所以表情是一组**离散状态**，
 * 每个状态有明确的眼形和嘴形，由镜头按内容选，不是随机生成。
 *
 * 眼形：``open`` 圆点 / ``soft`` 弯弧（笑眼）/ ``down`` 下垂弧（难过）
 *      / ``wide`` 大圆（惊讶）/ ``closed`` 一条横线（闭眼）
 * 嘴形：``smile`` 上弧 / ``flat`` 横线 / ``frown`` 下弧
 *      / ``o`` 小圆 / ``open`` 张开（说话）
 */
export const EXPRESSIONS = {
  neutral: { eye: 'open', mouth: 'flat' },
  happy: { eye: 'soft', mouth: 'smile' },
  shy: { eye: 'down', mouth: 'small' },
  sad: { eye: 'down', mouth: 'frown' },
  cry: { eye: 'closed', mouth: 'frown' },
  surprise: { eye: 'wide', mouth: 'o' },
  speak: { eye: 'open', mouth: 'open' },
  look_up: { eye: 'open', mouth: 'small' },
  smile_soft: { eye: 'soft', mouth: 'small' },
  determined: { eye: 'open', mouth: 'flat' },
}

/**
 * 画眼睛和嘴。
 *
 * 全部用蜡笔线，尺寸按头径走——所以特写和远景是同一套五官，
 * 只是像素大小不同。这是「同一个人」的关键。
 */
export function face(c, headC, headR, expr, opts = {}) {
  const ctx = c.ctx || c
  c = ctx
  const {
    t = 0, seed = 'f', facing = 1, alpha = 1, blink = true, look = 0,
  } = opts

  // 太小就不画五官。
  //
  // 头径小于 9px 时，眼睛和嘴会糊成几个黑点，读起来像「脸上有脏东西」，
  // 比没有脸更难看。远景小人（身高 0.14×画面高 ≈ 100px）就是这种情况。
  // huashu 的规范里这条叫「小东西做得比你觉得的大」——
  // 与其把五官缩到看不见，不如让远景的人保持干净的剪影。
  if (headR < 9) return

  const e = EXPRESSIONS[expr] || EXPRESSIONS.neutral
  const cxp = headC[0]
  const cyp = headC[1]

  // 眨眼：每 2.6 秒一次，闭 0.12 秒。眨眼让脸「活着」，
  // 但表情本身不靠眨眼——那是 huashu 明确说不够的。
  const blinkCycle = (t * 0.385 + hash01(`${seed}bl`) * 6.28) % 1
  const blinking = blink && blinkCycle > 0.955
  const eye = blinking ? 'closed' : e.eye

  const eyeDX = headR * 0.40
  const eyeY = cyp + headR * 0.06
  const eyeR = headR * 0.115
  const ink = [38, 32, 40]
  const lw = Math.max(2.2, headR * 0.075)

  for (const side of [-1, 1]) {
    const ex = cxp + side * eyeDX + look * headR * 0.10
    if (eye === 'open' || eye === 'wide') {
      const r = eyeR * (eye === 'wide' ? 1.42 : 1)
      c.save()
      c.fillStyle = rgb(ink, alpha * 0.94)
      c.beginPath()
      c.ellipse(ex, eyeY, r, r * (eye === 'wide' ? 1.12 : 1.0), 0, 0, Math.PI * 2)
      c.fill()
      // 高光：一个白点，眼睛立刻有神
      c.fillStyle = rgb([252, 248, 236], alpha * 0.9)
      c.beginPath()
      c.arc(ex - r * 0.30, eyeY - r * 0.34, r * 0.32, 0, Math.PI * 2)
      c.fill()
      c.restore()
    } else if (eye === 'soft') {
      // 笑眼：上弯的弧
      crayonStroke(c, [
        [ex - eyeR * 1.15, eyeY + eyeR * 0.42],
        [ex, eyeY - eyeR * 0.30],
        [ex + eyeR * 1.15, eyeY + eyeR * 0.42],
      ], ink, { width: lw, alpha: alpha * 0.9, t, seed: `${seed}e${side}`, boil: 8, amp: 1.6 })
    } else if (eye === 'down') {
      // 下垂：上弯反过来
      crayonStroke(c, [
        [ex - eyeR * 1.1, eyeY - eyeR * 0.28],
        [ex, eyeY + eyeR * 0.36],
        [ex + eyeR * 1.1, eyeY - eyeR * 0.28],
      ], ink, { width: lw, alpha: alpha * 0.9, t, seed: `${seed}e${side}`, boil: 8, amp: 1.6 })
    } else {
      // 闭眼：一条略弯的横线
      crayonStroke(c, [
        [ex - eyeR * 1.05, eyeY + eyeR * 0.12],
        [ex + eyeR * 1.05, eyeY + eyeR * 0.12],
      ], ink, { width: lw, alpha: alpha * 0.85, t, seed: `${seed}e${side}`, boil: 8, amp: 1.4 })
    }
  }

  // 嘴：只有一张嘴，形状决定情绪
  const mouthY = cyp + headR * 0.52
  const mw = headR * 0.30
  const mlw = Math.max(2, headR * 0.062)
  if (e.mouth === 'smile') {
    crayonStroke(c, [
      [cxp - mw, mouthY - headR * 0.03],
      [cxp, mouthY + headR * 0.14],
      [cxp + mw, mouthY - headR * 0.03],
    ], ink, { width: mlw, alpha: alpha * 0.9, t, seed: `${seed}m`, boil: 8, amp: 1.4 })
  } else if (e.mouth === 'frown') {
    crayonStroke(c, [
      [cxp - mw, mouthY + headR * 0.10],
      [cxp, mouthY - headR * 0.04],
      [cxp + mw, mouthY + headR * 0.10],
    ], ink, { width: mlw, alpha: alpha * 0.9, t, seed: `${seed}m`, boil: 8, amp: 1.4 })
  } else if (e.mouth === 'o') {
    c.save()
    c.fillStyle = rgb(ink, alpha * 0.88)
    c.beginPath()
    c.ellipse(cxp, mouthY + headR * 0.04, mw * 0.52, mw * 0.70, 0, 0, Math.PI * 2)
    c.fill()
    c.restore()
  } else if (e.mouth === 'open') {
    // 说话：开口大小随时间变（这是「在说话」的信号）
    const open = 0.45 + 0.55 * Math.abs(Math.sin(t * 7.5))
    c.save()
    c.fillStyle = rgb(ink, alpha * 0.88)
    c.beginPath()
    c.ellipse(cxp, mouthY + headR * 0.05, mw * 0.62, mw * 0.30 * open, 0, 0, Math.PI * 2)
    c.fill()
    c.restore()
  } else if (e.mouth === 'small') {
    crayonStroke(c, [
      [cxp - mw * 0.52, mouthY],
      [cxp + mw * 0.52, mouthY],
    ], ink, { width: mlw * 0.9, alpha: alpha * 0.8, t, seed: `${seed}m`, boil: 8, amp: 1.2 })
  } else {
    // flat
    crayonStroke(c, [
      [cxp - mw * 0.82, mouthY],
      [cxp + mw * 0.82, mouthY],
    ], ink, { width: mlw, alpha: alpha * 0.85, t, seed: `${seed}m`, boil: 8, amp: 1.2 })
  }
}

// ---------------------------------------------------------------------------
// 画整个人
// ---------------------------------------------------------------------------

/**
 * 画一个蜡笔小人。
 *
 * 手法（照 Haring 那套）：**先把所有肢体一起描粗黑线得到并集轮廓，
 * 再统一填色**。这样关节处不会出现内轮廓线——那是「分段拼起来的人偶」
 * 的标志，也是上一版看起来诡异的原因之一。
 *
 * 顺序：腿 → 身体 → 手臂 → 头 → 五官。
 * 描线用一个 Path2D 累积，一次 stroke，接头处自动并集。
 */
export function drawFigure(c, x, groundY, height, opts = {}) {
  // 同时接受 Canvas 包装对象和裸 2d context。
  //
  // 踩过一次：`drawFigure` 里全程用 `c.save()`，但 `face()` 和
  // `crayonStroke()` 用的是裸 context，两边混用就报
  // `c.save is not a function`。统一在这里解包，内部只用裸 context。
  const ctx = c.ctx || c
  c = ctx
  const {
    kind = 'girl', t = 0, alpha = 1, seed = 'fig',
    expr = 'neutral', pose = 'stand', facing = 1, phase = 0,
    cloth = [196, 122, 108], cloth2 = [120, 138, 170],
    hair = [58, 44, 52], skin = [246, 214, 190],
    lineColor = [46, 38, 44], lineWidth = null, look = 0,
    boil = 8,
  } = opts
  if (height < 10) return null

  const sk = skeleton(x, groundY, height, { facing, pose, t, phase, look })
  const P = PROPORTION
  const lw = lineWidth || Math.max(2.4, height * 0.020)
  const ink = lineColor

  // 明暗：蜡笔不做复杂光影，只在背光侧压一档同色（保持「画」的平涂感）
  const clothDark = shade(cloth, 0.22)
  const skinDark = shade(skin, 0.16)
  const hairDark = shade(hair, 0.24)

  c.save()
  c.globalAlpha = alpha
  c.lineJoin = 'round'
  c.lineCap = 'round'

  // ---- 1. 组装所有部件（Path2D） ----
  const parts = []
  // 腿：大腿 + 小腿，宽度递减
  for (const leg of sk.legs) {
    parts.push({
      path: limb(leg.hip, leg.knee, height * P.legW, height * P.legW * 0.84),
      fill: kind === 'girl' ? skinDark : cloth2,
    })
    parts.push({
      path: limb(leg.knee, leg.foot, height * P.legW * 0.84, height * P.ankleW),
      fill: kind === 'girl' ? skin : cloth2,
    })
    // 鞋：一个扁胶囊
    parts.push({
      path: limb([leg.foot[0] - height * 0.020 * facing, leg.foot[1]],
        [leg.foot[0] + height * 0.038 * facing, leg.foot[1]],
        height * P.ankleW * 1.25, height * P.ankleW * 1.1),
      fill: shade(cloth2, 0.42),
    })
  }

  // 身体：梯形（肩窄胯宽的女裙 / 直筒的男孩）
  const halfS = sk.halfShoulder
  const halfH = sk.halfHip * (kind === 'girl' ? 1.42 : 1.0)
  const bodyPts = kind === 'girl'
    ? [
      [sk.shoulder[0] - halfS * 0.92, sk.shoulder[1]],
      [sk.shoulder[0] + halfS * 0.92, sk.shoulder[1]],
      [sk.shoulder[0] + halfH, sk.hip[1] + height * 0.055],
      [sk.shoulder[0] - halfH, sk.hip[1] + height * 0.055],
    ]
    : [
      [sk.shoulder[0] - halfS, sk.shoulder[1]],
      [sk.shoulder[0] + halfS, sk.shoulder[1]],
      [sk.shoulder[0] + halfH, sk.hip[1] + height * 0.02],
      [sk.shoulder[0] - halfH, sk.hip[1] + height * 0.02],
    ]
  const body = new Path2D()
  crayonPath(c, bodyPts, { amp: 1.8, seed: `${seed}b`, closed: true, step: 10, t, boil: 0 })
  // crayonPath 已经把路径设到 c 上，但我们要 Path2D —— 重来一次
  body.moveTo(bodyPts[0][0], bodyPts[0][1])
  for (let i = 1; i < bodyPts.length; i++) body.lineTo(bodyPts[i][0], bodyPts[i][1])
  body.closePath()
  parts.push({ path: body, fill: cloth })

  // 手臂：上臂 + 前臂 + 手
  for (const arm of sk.arms) {
    parts.push({
      path: limb(arm.shoulder, arm.elbow, height * P.armW, height * P.armW * 0.85),
      fill: kind === 'girl' ? cloth : cloth,
    })
    parts.push({
      path: limb(arm.elbow, arm.hand, height * P.armW * 0.85, height * P.wristW),
      fill: skin,
    })
    // 手：一个小圆（握手时会和另一只手重叠成一团，正是要的效果）
    const hand = new Path2D()
    hand.arc(arm.hand[0], arm.hand[1], height * P.wristW * 1.15, 0, Math.PI * 2)
    parts.push({ path: hand, fill: skin })
  }

  // 脖子
  const neck = limb(
    [sk.neck[0], sk.neck[1]],
    [sk.neck[0], sk.neck[1] - height * 0.012],
    height * P.armW * 0.95, height * P.armW * 0.95)
  parts.push({ path: neck, fill: skinDark })

  // 头
  const head = new Path2D()
  head.ellipse(sk.head[0], sk.head[1], sk.headR, sk.headR * 1.04, 0, 0, Math.PI * 2)
  parts.push({ path: head, fill: skin })

  // 头发：盖住头顶上半，女孩加两缕垂发
  const hairPts = []
  const hcx = sk.head[0]
  const hcy = sk.head[1]
  const hr = sk.headR
  for (let i = 0; i <= 12; i++) {
    const a = Math.PI + (i / 12) * Math.PI
    hairPts.push([hcx + Math.cos(a) * hr * 1.06, hcy + Math.sin(a) * hr * 1.10])
  }
  hairPts.push([hcx + hr * 1.06, hcy - hr * 0.10])
  hairPts.push([hcx + hr * 0.55, hcy - hr * 0.42])
  hairPts.push([hcx, hcy - hr * 0.30])
  hairPts.push([hcx - hr * 0.55, hcy - hr * 0.42])
  hairPts.push([hcx - hr * 1.06, hcy - hr * 0.10])
  const hairPath = new Path2D()
  hairPath.moveTo(hairPts[0][0], hairPts[0][1])
  for (let i = 1; i < hairPts.length; i++) hairPath.lineTo(hairPts[i][0], hairPts[i][1])
  hairPath.closePath()
  parts.push({ path: hairPath, fill: hair })

  if (kind === 'girl') {
    // 两缕垂发：会随风摆（幅度小，但一直在动）
    for (const side of [-1, 1]) {
      const sway = Math.sin(t * 1.9 + phase + side) * hr * 0.13
      const lock = new Path2D()
      const x0 = hcx + side * hr * 0.92
      lock.moveTo(x0, hcy - hr * 0.30)
      lock.quadraticCurveTo(
        x0 + side * hr * 0.30 + sway, hcy + hr * 0.55,
        x0 + side * hr * 0.16 + sway, hcy + hr * 1.28)
      lock.lineTo(x0 + side * hr * 0.02, hcy + hr * 1.16)
      lock.quadraticCurveTo(
        x0 - side * hr * 0.06, hcy + hr * 0.55,
        x0 - side * hr * 0.14, hcy - hr * 0.28)
      lock.closePath()
      parts.push({ path: lock, fill: hair })
    }
  }

  // ---- 2. 先描并集轮廓，再统一填色 ----
  //
  // 顺序不能反：先 fill 再 stroke 的话，描线会压在每个部件的边上，
  // 关节处出现内轮廓（读作「分段人偶」）。先 stroke 全部、再 fill 全部，
  // 后填的色会盖住内部的描线，只剩最外圈的并集轮廓。
  c.strokeStyle = rgb(ink, 0.92)
  c.lineWidth = lw * 1.85
  for (const part of parts) c.stroke(part.path)
  for (const part of parts) {
    c.fillStyle = rgb(part.fill, 0.97)
    c.fill(part.path)
  }

  // ---- 3. 蜡笔毛边：沿每个部件的外轮廓再叠一道抖动的细线 ----
  //
  // 这是「蜡笔」而不是「矢量平涂」的关键：轮廓不是一条光滑的线，
  // 是一束抖动的纤维。只描外轮廓（clip 到部件内、描在边界上），
  // 内部的接头线不再画——避免又出现「分段人偶」。
  c.strokeStyle = rgb(ink, 0.48)
  c.lineWidth = lw * 0.80
  for (const part of parts) {
    c.save()
    c.clip(part.path)
    c.stroke(part.path)
    c.restore()
  }

  c.restore()

  // ---- 4. 五官 ----
  face(c, sk.head, sk.headR, expr, { t, seed: `${seed}fc`, facing, alpha, look })

  return { sk, head: sk.head, headR: sk.headR, hand: sk.arms[facing > 0 ? 1 : 0].hand,
    hands: sk.arms.map((a) => a.hand), height }
}
