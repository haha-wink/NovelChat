/**
 * 场景库（Canvas 版）：天空、远山、麦田、小镇、城市、火车、站台、人物。
 *
 * 和 lib/scenes.py 一一对应，画法规则相同：
 * 水彩平涂走离屏柔边，墨线会沸腾，远处的东西更小更淡，光用加法。
 *
 * 性能约定（这份代码里最要紧的一条）：
 * **每次 wash 都会开一次离屏贴图**，所以「一笔画整个画面」和「一百笔画整个画面」
 * 差 100 倍。背景这种大面积的东西一次画完，只有人物/道具才拆成多笔。
 */

const V = typeof location !== 'undefined' ? (location.search || '') : ''
const {
  Canvas, mix, shade, warm, rgb, hash01, hashRange, jit, clamp, smooth,
  ramp, rectPoints, ellipsePoints, arcPoints, hillPoints, bboxOf,
  INK, INK_SOFT, CREAM, PAPER, FONT_STACK,
} = await import(`./paint.js${V}`)

// ======================================================================
// 人物
// ======================================================================

/**
 * 画一个人（手绘水彩小像）。返回关键点，方便别的镜头接手势。
 *
 * ``height`` 是从脚底到头顶的像素高；宽按人形比例自动推。
 * 不是剪影：有发色、衣服、脸，只是笔触化。
 */
export function person(c, x, groundY, height, opts = {}) {
  const {
    kind = 'girl', facing = 1, t = 0, phase = 0, pose = 'stand',
    seed = 'p', skin = [246, 214, 190], hair = [58, 44, 52],
    cloth = [196, 122, 108], cloth2 = [120, 138, 170], alpha = 1,
    look = 0, armLift = 0, outline = true,
  } = opts
  if (height < 8) return {}

  const hw = height * 0.205
  const headR = height * 0.115
  const headY = groundY - height + headR * 1.02
  const neckY = headY + headR * 0.92
  const hipY = groundY - height * 0.45
  const shoulderY = neckY + headR * 0.3

  // 呼吸 / 走路的重心起伏
  let bob = Math.sin(t * 2.1 + phase) * height * 0.012
  if (pose === 'walk') bob = Math.abs(Math.sin(t * 3.4 + phase)) * height * 0.03
  const bodyY = -bob

  const edge = kind === 'girl' ? shade(cloth, 0.42) : shade(cloth, 0.45)
  const edgeAlpha = 0.55 * alpha

  // ---- 腿 ----
  const legColor = shade(skin, 0.1)
  const swing = pose === 'walk' ? Math.sin(t * 3.4 + phase) * height * 0.085 : 0
  for (const side of [-1, 1]) {
    const footX = x + side * hw * 0.36 + swing * side
    c.ink([
      [x + side * hw * 0.22, hipY + bodyY],
      [x + side * hw * 0.32, groundY - height * 0.22],
      [footX, groundY - height * 0.02],
    ], legColor, {
      width: Math.max(2, height * 0.032), alpha: 0.9 * alpha, t,
      seed: `${seed}leg${side}`, boil: height * 0.006, taper: false,
    })
    c.blob(footX, groundY - height * 0.015, height * 0.03, shade(cloth, 0.55), {
      alpha: 0.85 * alpha, blur: height * 0.006, seed: `${seed}shoe${side}`, squash: 0.6,
    })
  }

  // ---- 身体（先填色后描边）----
  if (kind === 'girl') {
    const hem = hw * 1.55
    const waist = groundY - height * 0.3
    const bodyShape = [
      [x - hw * 0.66, shoulderY + bodyY],
      [x + hw * 0.66, shoulderY + bodyY],
      [x + hw * 0.74, hipY + bodyY],
      [x + hem, waist],
      [x - hem, waist],
      [x - hw * 0.74, hipY + bodyY],
    ]
    c.poly(bodyShape, cloth, {
      alpha: 0.8 * alpha, blur: height * 0.02, wobble: height * 0.012,
      edge: 0.3, seed: `${seed}dress`,
    })
    if (outline) {
      c.ink(bodyShape, edge, {
        width: Math.max(2, height * 0.02), alpha: edgeAlpha, t,
        seed: `${seed}dressline`, boil: height * 0.004, closed: true,
      })
    }
    const sway = Math.sin(t * 1.6 + phase) * hw * 0.16
    c.ink([
      [x - hem, waist],
      [x - hw * 0.45 + sway, waist + height * 0.03],
      [x + hw * 0.55 + sway, waist + height * 0.02],
      [x + hem, waist],
    ], edge, {
      width: Math.max(1.5, height * 0.014), alpha: edgeAlpha * 0.8, t,
      seed: `${seed}hem`, boil: height * 0.004,
    })
    c.ink([
      [x - hw * 0.3, shoulderY + bodyY],
      [x, shoulderY + bodyY + headR * 0.28],
      [x + hw * 0.3, shoulderY + bodyY],
    ], edge, {
      width: Math.max(1.5, height * 0.013), alpha: edgeAlpha * 0.9, t,
      seed: `${seed}collar`, boil: height * 0.003,
    })
  } else {
    const torso = rectPoints(x - hw * 0.7, shoulderY + bodyY, x + hw * 0.7, hipY + bodyY)
    c.poly(torso, cloth, {
      alpha: 0.8 * alpha, blur: height * 0.018, wobble: height * 0.01,
      edge: 0.28, seed: `${seed}shirt`,
    })
    const legs = rectPoints(x - hw * 0.62, hipY + bodyY, x + hw * 0.62, groundY - height * 0.14)
    c.poly(legs, cloth2, {
      alpha: 0.78 * alpha, blur: height * 0.018, wobble: height * 0.01,
      edge: 0.26, seed: `${seed}pants`,
    })
    if (outline) {
      c.ink(torso, edge, {
        width: Math.max(2, height * 0.02), alpha: edgeAlpha, t,
        seed: `${seed}shirtline`, boil: height * 0.004, closed: true,
      })
      c.ink(legs, shade(cloth2, 0.45), {
        width: Math.max(2, height * 0.018), alpha: edgeAlpha * 0.9, t,
        seed: `${seed}pantsline`, boil: height * 0.004, closed: true,
      })
    }
  }

  // ---- 手臂 ----
  const armSwing = pose === 'walk' ? Math.sin(t * 3.4 + phase) * height * 0.05 : 0
  const hands = {}
  for (const side of [-1, 1]) {
    if (pose === 'hold' && side === facing) {
      hands[side] = null
      continue
    }
    const lift = armLift * height * 0.3 * (side === facing ? 1 : 0.2)
    const handX = x + side * hw * 0.94 + armSwing * side
    let handY = shoulderY + height * 0.26 - lift + bodyY
    if (pose === 'look_up') handY = shoulderY + height * 0.31 + bodyY
    c.ink([
      [x + side * hw * 0.6, shoulderY + height * 0.04 + bodyY],
      [x + side * hw * 0.88, shoulderY + height * 0.16 - lift * 0.6 + bodyY],
      [handX, handY],
    ], shade(skin, 0.18), {
      width: Math.max(2, height * 0.028), alpha: 0.95 * alpha, t,
      seed: `${seed}arm${side}`, boil: height * 0.006, taper: false,
    })
    c.blob(handX, handY, height * 0.032, skin, {
      alpha: 0.95 * alpha, blur: height * 0.008, seed: `${seed}hand${side}`, wobble: 0.05,
    })
    hands[side] = [handX, handY]
  }

  // ---- 头：后发 → 脸 → 刘海 ----
  const headC = [x, headY + bodyY]
  if (kind === 'girl') {
    c.blob(x - facing * headR * 0.1, headY + bodyY - headR * 0.1, headR * 1.16, hair, {
      alpha: 0.92 * alpha, blur: headR * 0.16, seed: `${seed}backhair`, wobble: 0.09, squash: 1.05,
    })
    for (const side of [-1, 1]) {
      const sway = Math.sin(t * 1.9 + phase + side) * headR * 0.09
      c.poly([
        [x + side * headR * 0.92, headY + bodyY - headR * 0.25],
        [x + side * headR * 1.1, headY + bodyY + headR * 1.55],
        [x + side * headR * 0.55 + sway, headY + bodyY + headR * 2.15],
        [x + side * headR * 0.46, headY + bodyY + headR * 0.45],
      ], hair, {
        alpha: 0.88 * alpha, blur: headR * 0.12, wobble: headR * 0.08,
        edge: 0.18, seed: `${seed}hairside${side}`,
      })
    }
  } else {
    c.blob(x, headY + bodyY - headR * 0.16, headR * 1.06, hair, {
      alpha: 0.92 * alpha, blur: headR * 0.15, seed: `${seed}backhair`, wobble: 0.09,
    })
  }

  c.blob(headC[0], headC[1], headR, skin, {
    alpha: 0.97 * alpha, blur: headR * 0.1, seed: `${seed}head`, wobble: 0.05,
  })

  // 刘海（盖住额头一小块，脸就出来了）
  const fringe = kind === 'girl'
    ? [
      [x - headR * 1.02, headY + bodyY - headR * 0.18],
      [x - headR * 0.86, headY + bodyY - headR * 0.92],
      [x, headY + bodyY - headR * 1.1],
      [x + headR * 0.86, headY + bodyY - headR * 0.9],
      [x + headR * 1.02, headY + bodyY - headR * 0.14],
      [x + headR * 0.4, headY + bodyY - headR * 0.34],
      [x, headY + bodyY - headR * 0.44],
      [x - headR * 0.42, headY + bodyY - headR * 0.32],
    ]
    : [
      [x - headR * 1.0, headY + bodyY - headR * 0.22],
      [x - headR * 0.9, headY + bodyY - headR * 0.95],
      [x, headY + bodyY - headR * 1.08],
      [x + headR * 0.9, headY + bodyY - headR * 0.95],
      [x + headR * 1.0, headY + bodyY - headR * 0.2],
      [x + headR * 0.55, headY + bodyY - headR * 0.5],
      [x - headR * 0.1, headY + bodyY - headR * 0.62],
      [x - headR * 0.6, headY + bodyY - headR * 0.46],
    ]
  c.poly(fringe, hair, {
    alpha: 0.94 * alpha, blur: headR * 0.08, wobble: headR * 0.05,
    edge: 0.2, seed: `${seed}fringe`,
  })

  // ---- 脸 ----
  if (height > 46) {
    const eyeY = headY + bodyY + headR * (pose !== 'look_up' ? 0.1 : -0.1)
    const eyeDX = headR * 0.36
    const eyeR = Math.max(1.4, headR * 0.085)
    const blink = Math.sin(t * 1.6 + phase * 3.1) > 0.94 ? 0.15 : 1
    for (const side of [-1, 1]) {
      const ex = x + side * eyeDX + facing * headR * 0.06 + look * headR * 0.16
      if (blink < 0.4) {
        c.ink([[ex - eyeR, eyeY], [ex + eyeR, eyeY]], INK, {
          width: Math.max(1.2, headR * 0.055), alpha: 0.85 * alpha, t,
          seed: `${seed}blink${side}`, boil: headR * 0.015, taper: false,
        })
      } else {
        c.blob(ex, eyeY, eyeR, INK, {
          alpha: 0.85 * alpha, blur: headR * 0.02, seed: `${seed}eye${side}`,
          wobble: 0, edge: 0,
        })
      }
    }
    if (kind === 'girl') {
      const blush = 0.3 + 0.2 * Math.sin(t * 0.9 + phase)
      for (const side of [-1, 1]) {
        c.blob(x + side * headR * 0.62, eyeY + headR * 0.34, headR * 0.17, [232, 150, 148], {
          alpha: blush * alpha, blur: headR * 0.1, seed: `${seed}blush${side}`, wobble: 0.1,
        })
      }
    }
    const mouthY = headY + bodyY + headR * 0.48
    const smile = 0.35 + 0.22 * Math.sin(t * 1.1 + phase)
    c.ink(arcPoints(x + facing * headR * 0.06, mouthY, headR * 0.24, headR * 0.14 * smile,
      0.18 * Math.PI, 0.82 * Math.PI, 6), [150, 84, 84], {
      width: Math.max(1.2, headR * 0.05), alpha: 0.7 * alpha, t,
      seed: `${seed}mouth`, boil: headR * 0.012,
    })
  }

  return {
    head: headC,
    headR,
    shoulder: [x, shoulderY + bodyY],
    hand: hands[facing] || [x + facing * hw * 0.94, shoulderY + height * 0.26 + bodyY],
    hip: [x, hipY + bodyY],
    ground: [x, groundY],
    height,
    width: hw,
  }
}

// ======================================================================
// 背景零件
// ======================================================================

/** 天空：横向分带渐变（一次画完，不分笔）。 */
export function sky(c, pal, opts = {}) {
  const { t = 0, horizon = 0.62, bands = 26, seed = 'sky' } = opts
  const [top, mid, low] = pal.sky
  const hy = c.h * horizon
  const ctx = c.ctx
  const g = ctx.createLinearGradient(0, 0, 0, hy + 6)
  g.addColorStop(0, rgb(top))
  g.addColorStop(0.55, rgb(mid))
  g.addColorStop(1, rgb(low))
  ctx.save()
  ctx.fillStyle = g
  ctx.fillRect(-4, -4, c.w + 8, hy + 10)
  ctx.restore()

  // 地平线附近揉一层雾
  c.wash((d, wob, s) => {
    d.beginPath()
    d.rect(-30, hy - c.h * 0.1, c.w + 60, c.h * 0.14)
  }, mix(low, CREAM, 0.35), {
    alpha: 0.3, blur: c.h * 0.05, edge: 0, seed: `${seed}fog`,
    bbox: { x: -30, y: hy - c.h * 0.1, w: c.w + 60, h: c.h * 0.14 },
  })
}

export function sun(c, center, radius, color, opts = {}) {
  const { strength = 0.9 } = opts
  c.glow(center[0], center[1], radius * 2.6, color, { strength: strength * 0.7 })
  c.blob(center[0], center[1], radius, mix(color, CREAM, 0.55), {
    alpha: 0.55, blur: radius * 0.35, seed: 'sun', wobble: 0.03,
  })
}

export function moon(c, center, radius, color = [250, 240, 208], opts = {}) {
  const { strength = 1 } = opts
  c.glow(center[0], center[1], radius * 3.4, color, { strength: 0.55 * strength })
  c.blob(center[0], center[1], radius, color, {
    alpha: 0.92, blur: radius * 0.16, seed: 'moon', wobble: 0.04,
  })
  c.blob(center[0] - radius * 0.3, center[1] - radius * 0.25, radius * 0.22, shade(color, 0.1), {
    alpha: 0.35, blur: radius * 0.12, seed: 'moonc1',
  })
  c.blob(center[0] + radius * 0.22, center[1] + radius * 0.3, radius * 0.16, shade(color, 0.08), {
    alpha: 0.3, blur: radius * 0.1, seed: 'moonc2',
  })
}

/** 星星：一次画完（小圆点直接 fillRect，不走 wash）。 */
export function stars(c, opts = {}) {
  const {
    t = 0, count = 70, area = [0, 0, 1280, 430],
    color = [255, 246, 214], seed = 'star', alpha = 0.9,
  } = opts
  const [x0, y0, x1, y1] = area
  const ctx = c.ctx
  ctx.save()
  for (let i = 0; i < count; i++) {
    const sx = hashRange(`${seed}${i}x`, x0, x1)
    const sy = hashRange(`${seed}${i}y`, y0, y1)
    const size = hashRange(`${seed}${i}s`, 0.8, 2.6)
    const twinkle = 0.55 + 0.45 * Math.sin(t * (0.9 + hash01(`${seed}${i}w`) * 2.2)
      + hash01(`${seed}${i}p`) * 6.28)
    const a = alpha * twinkle * hashRange(`${seed}${i}a`, 0.35, 1)
    ctx.globalAlpha = clamp(a)
    ctx.fillStyle = rgb(color)
    ctx.beginPath()
    ctx.arc(sx, sy, size, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
  // 大一点的星子加一圈光（走加法，一次一批）
  ctx.save()
  ctx.globalCompositeOperation = 'lighter'
  for (let i = 0; i < count; i += 7) {
    const sx = hashRange(`${seed}${i}x`, x0, x1)
    const sy = hashRange(`${seed}${i}y`, y0, y1)
    c.glow(sx, sy, 14, color, { strength: 0.12 })
  }
  ctx.restore()
}

/** 麦浪：一排排会摆的麦穗，越近越大。 */
export function wheat(c, pal, opts = {}) {
  const {
    t = 0, horizon = 0.62, density = 150, seed = 'wheat', wind = 1,
  } = opts
  const hy = c.h * horizon
  const ctx = c.ctx
  ctx.save()
  ctx.lineCap = 'round'
  for (let i = 0; i < density; i++) {
    const depth = hash01(`${seed}d${i}`)
    const y = hy + depth * (c.h - hy) * 1.05
    const x = hashRange(`${seed}x${i}`, -20, c.w + 20)
    const scale = 0.5 + depth * 1.5
    const sway = Math.sin(t * 1.7 + x * 0.012 + depth * 3) * 9 * scale * wind
    const height = 26 * scale
    const color = mix(shade(pal.ground, 0.05), [226, 196, 128], 0.45 + depth * 0.4)
    ctx.globalAlpha = 0.55 + depth * 0.3
    ctx.strokeStyle = rgb(color)
    ctx.lineWidth = Math.max(1, 2.2 * scale)
    ctx.beginPath()
    ctx.moveTo(x, y)
    ctx.quadraticCurveTo(x + sway * 0.4, y - height * 0.6, x + sway, y - height)
    ctx.stroke()
    // 麦穗头
    ctx.globalAlpha = 0.55 + depth * 0.35
    ctx.fillStyle = rgb([236, 206, 138])
    ctx.beginPath()
    ctx.ellipse(x + sway, y - height, 2.6 * scale, 4 * scale, 0, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
}

export function ground(c, pal, opts = {}) {
  const { horizon = 0.62, seed = 'ground', t = 0 } = opts
  const hy = c.h * horizon
  c.poly(rectPoints(-40, hy - 4, c.w + 40, c.h + 40), pal.ground, {
    alpha: 0.62, blur: c.h * 0.05, edge: 0.1, seed: `${seed}base`,
  })
  c.poly(rectPoints(-40, c.h * 0.86, c.w + 40, c.h + 40), pal.ground2, {
    alpha: 0.42, blur: c.h * 0.06, edge: 0, seed: `${seed}near`,
  })
}

export function hills(c, pal, opts = {}) {
  const { horizon = 0.62, layers = 2, t = 0, seed = 'hill' } = opts
  const hy = c.h * horizon
  for (let layer = layers; layer >= 1; layer--) {
    const depth = layer / layers
    const baseY = hy - depth * c.h * 0.1
    let color = mix(pal.hill2, pal.hill, 1 - depth)
    color = mix(color, pal.sky[2], depth * 0.45)
    const pts = hillPoints(c.w, baseY, c.h * (0.035 + 0.05 * depth),
      `${seed}${layer}`, 7, Math.sin(t * 0.2) * 0.4)
    c.poly(pts, color, {
      alpha: 0.55 - depth * 0.12, blur: c.h * 0.02, edge: 0.14,
      wobble: 4, seed: `${seed}w${layer}`,
    })
  }
}

/** 远处的小镇：一排小房子 + 树。 */
export function town(c, pal, opts = {}) {
  const {
    horizon = 0.62, t = 0, scale = 1, seed = 'town', lights = 0,
  } = opts
  const hy = c.h * horizon
  const baseY = hy + c.h * 0.012
  const body = mix(pal.hill2, [206, 196, 186], 0.35)
  const roof = mix(pal.accent, [150, 110, 100], 0.35)
  const ctx = c.ctx
  let x = -30
  let index = 0
  while (x < c.w + 30) {
    const w = hashRange(`${seed}w${index}`, 46, 108) * scale
    const h = hashRange(`${seed}h${index}`, 34, 92) * scale
    if (hash01(`${seed}t${index}`) > 0.72) {
      // 树
      c.blob(x + w * 0.4, baseY - h * 0.35, h * 0.42, mix(body, [110, 140, 110], 0.5), {
        alpha: 0.55, blur: 6 * scale, seed: `${seed}tree${index}`,
      })
      c.ink([[x + w * 0.4, baseY], [x + w * 0.4, baseY - h * 0.4]], shade(body, 0.3), {
        width: 2 * scale, alpha: 0.5, t, seed: `${seed}trunk${index}`,
      })
    } else {
      c.poly(rectPoints(x, baseY - h, x + w, baseY), body, {
        alpha: 0.62, blur: 4 * scale, edge: 0.12, wobble: 2, seed: `${seed}b${index}`,
      })
      c.poly([
        [x - 6 * scale, baseY - h],
        [x + w / 2, baseY - h - hashRange(`${seed}r${index}`, 14, 34) * scale],
        [x + w + 6 * scale, baseY - h],
      ], roof, {
        alpha: 0.66, blur: 4 * scale, edge: 0.15, wobble: 2, seed: `${seed}roof${index}`,
      })
      if (lights > 0) {
        for (let k = 0; k < 2; k++) {
          if (hash01(`${seed}l${index}${k}`) < lights) {
            const wx = x + w * (0.25 + 0.45 * k)
            c.glow(wx, baseY - h * 0.55, 16 * scale, [255, 214, 140], { strength: 0.55 * lights })
          }
        }
      }
    }
    x += w + hashRange(`${seed}g${index}`, 4, 26) * scale
    index++
  }
}

/** 大城市：三层楼群，窗户是暖色小灯。 */
export function cityBlocks(c, pal, opts = {}) {
  const {
    t = 0, horizon = 0.62, layers = 3, seed = 'city', lit = 0.7, contrast = 1,
    lights = 0,
  } = opts
  const hy = c.h * horizon
  const build = pal.build || [
    mix(pal.sky[2], shade(pal.hill2, 0.35), 0.5),
    shade(pal.hill2, 0.3), shade(pal.hill2, 0.55),
  ]
  const ctx = c.ctx
  for (let layer = layers; layer >= 1; layer--) {
    const depth = layer / layers
    const near = 1 - depth
    const baseY = hy + c.h * (0.02 + 0.05 * near)
    const stop = Math.min(build.length - 1, Math.max(0, Math.round(near * (build.length - 1))))
    const color = build[stop]
    let x = -40
    let index = 0
    while (x < c.w + 40) {
      const w = hashRange(`${seed}${layer}w${index}`, 40, 130) * (0.6 + depth * 0.6)
      const h = hashRange(`${seed}${layer}h${index}`, 60, 300) * (0.5 + depth * 0.8)
      c.poly(rectPoints(x, baseY - h, x + w, baseY + 6), color, {
        alpha: 0.86 + near * 0.12, blur: 2 + near * 3, edge: 0.18,
        wobble: 1.5, seed: `${seed}${layer}b${index}`,
      })
      c.ink([[x, baseY - h], [x + w, baseY - h]], shade(color, 0.35), {
        width: 2, alpha: 0.35 + near * 0.25, t, seed: `${seed}${layer}top${index}`,
        boil: 0.6, taper: false,
      })
      // 窗（一次画完，不走 wash）。
      // ``lights`` 越大：灯越多、越亮、越大——城市夜戏全靠这层暖光立起来。
      const cols = Math.max(1, Math.floor(w / (14 + 8 * (1 - depth))))
      const rows = Math.max(1, Math.floor(h / (20 + 10 * (1 - depth))))
      const winSize = (2.6 + lights * 2.4) * (0.7 + depth * 0.7)
      ctx.save()
      ctx.fillStyle = rgb(mix(pal.light, [255, 214, 140], 0.45))
      for (let cc = 0; cc < cols; cc++) {
        for (let rr = 0; rr < rows; rr++) {
          const key = `${seed}${layer}${index}${cc}${rr}`
          if (hash01(key) > lit) continue
          const wx = x + 6 + (w - 12) * (cc + 0.5) / cols
          const wy = baseY - h + 8 + (h - 16) * (rr + 0.5) / rows
          const flick = 0.7 + 0.3 * Math.sin(t * 0.7 + hash01(`${key}f`) * 6.28)
          ctx.globalAlpha = clamp(0.55 + lights * 0.4) * flick * (0.55 + near * 0.45)
          ctx.fillRect(wx - winSize / 2, wy - winSize / 2, winSize, winSize)
        }
      }
      ctx.restore()
      // 灯多的时候给整片楼加一层暖光晕，远处看就是「一片灯海」
      if (lights > 0.5) {
        for (let cc = 0; cc < 5; cc++) {
          const gx = x + w * (cc + 0.5) / 5
          c.glow(gx, baseY - h * 0.45, w * 0.30, [255, 206, 132],
            { strength: 0.10 * lights * (0.4 + near * 0.6) })
        }
      }
      x += w + hashRange(`${seed}${layer}g${index}`, 2, 16)
      index++
    }
  }
}

/** 火车：车厢 + 车窗 + 轮子 + 烟。 */
export function train(c, opts = {}) {
  const {
    t = 0, x = 0, y = 0, scale = 1, body = [70, 84, 104],
    moving = 0, seed = 'train', smoke = 1,
  } = opts
  const w = 520 * scale
  const h = 150 * scale
  const roofY = y - h
  c.poly(rectPoints(x, roofY, x + w, y), body, {
    alpha: 0.85, blur: 4 * scale, edge: 0.22, wobble: 2, seed: `${seed}body`,
  })
  c.poly(rectPoints(x, roofY - 10 * scale, x + w, roofY + 6 * scale), shade(body, 0.25), {
    alpha: 0.85, blur: 3 * scale, edge: 0.15, seed: `${seed}roof`,
  })
  for (let i = 0; i < 6; i++) {
    const wx = x + w * (0.06 + i * 0.155)
    const ww = w * 0.1
    c.poly(rectPoints(wx, roofY + h * 0.2, wx + ww, roofY + h * 0.62),
      mix(body, [250, 226, 170], 0.72), {
        alpha: 0.9, blur: 2 * scale, edge: 0.2, seed: `${seed}win${i}`,
      })
  }
  for (let i = 0; i < 3; i++) {
    const cx = x + w * (0.14 + i * 0.34)
    c.blob(cx, y, h * 0.2, shade(body, 0.4), {
      alpha: 0.9, blur: 2 * scale, seed: `${seed}wheel${i}`,
    })
    c.blob(cx, y, h * 0.09, mix(body, [200, 196, 190], 0.6), {
      alpha: 0.9, blur: 1.5 * scale, seed: `${seed}hub${i}`,
    })
  }
  for (let i = 0; i < 6; i++) {
    const k = i / 5
    const rise = (t * 0.55 + k) % 1
    const sx = x + w * 0.1 - rise * 90 * scale
    const sy = roofY - 12 * scale - rise * 120 * scale
    c.blob(sx, sy, (16 + rise * 40) * scale * smoke, mix(CREAM, body, 0.25), {
      alpha: (1 - rise) * 0.55 * smoke, blur: (8 + rise * 12) * scale,
      seed: `${seed}smoke${i}`, wobble: 0.18,
    })
  }
}

/** 站台：地面 + 雨棚柱 + 一排暖灯。 */
export function platform(c, pal, opts = {}) {
  const { horizon = 0.72, t = 0, seed = 'plat', lamps = 3, lampLight = 1 } = opts
  const hy = c.h * horizon
  c.poly(rectPoints(-40, hy, c.w + 40, c.h + 40), mix(pal.ground, [120, 120, 124], 0.35), {
    alpha: 0.72, blur: c.h * 0.02, edge: 0.08, seed: `${seed}floor`,
  })
  c.ink([[-20, hy + 6], [c.w + 20, hy + 8]], shade(pal.ground, 0.35), {
    width: 3, alpha: 0.5, t, seed: `${seed}edge`,
  })
  for (let i = 0; i < lamps; i++) {
    const x = c.w * (0.18 + i * 0.32)
    const top = c.h * 0.1
    c.poly(rectPoints(x - 6, top, x + 6, hy), shade(pal.ground, 0.35), {
      alpha: 0.55, blur: 3, edge: 0.2, seed: `${seed}p${i}`,
    })
    const ly = top + c.h * 0.04
    c.glow(x, ly, 90, pal.light, { strength: 0.45 * lampLight })
    c.blob(x, ly, 12, mix(pal.light, CREAM, 0.6), {
      alpha: 0.85, blur: 5, seed: `${seed}lamp${i}`,
    })
    // 灯光洒在站台上（用椭圆而不是 squash 过的 glow）
    c.poly(ellipsePoints(x, hy + c.h * 0.1, 150, c.h * 0.075, 18),
      mix(pal.light, pal.ground, 0.35), {
        alpha: 0.22 * lampLight, blur: c.h * 0.03, edge: 0, seed: `${seed}pool${i}`,
      })
  }
}

/** 玻璃上的雨：会往下滑的水珠 + 拖尾。 */
export function rainGlass(c, opts = {}) {
  const {
    t = 0, color = [214, 228, 240], alpha = 0.5, seed = 'glass', slant = 0.1,
  } = opts
  const ctx = c.ctx
  ctx.save()
  ctx.strokeStyle = rgb(color)
  ctx.fillStyle = rgb(color)
  for (let i = 0; i < 26; i++) {
    const bx = hashRange(`${seed}${i}x`, 0, c.w)
    const speed = hashRange(`${seed}${i}v`, 24, 90)
    const y = (hash01(`${seed}${i}o`) * (c.h + 120) + t * speed) % (c.h + 120) - 60
    const r = hashRange(`${seed}${i}r`, 2, 6)
    ctx.globalAlpha = alpha * 0.5
    ctx.lineWidth = Math.max(1, r * 0.7)
    ctx.beginPath()
    ctx.moveTo(bx, y - r * 9)
    ctx.lineTo(bx + slant * 6, y)
    ctx.stroke()
    ctx.globalAlpha = alpha * 0.85
    ctx.beginPath()
    ctx.arc(bx, y, r, 0, Math.PI * 2)
    ctx.fill()
  }
  ctx.restore()
  for (let i = 0; i < 26; i += 4) {
    const bx = hashRange(`${seed}${i}x`, 0, c.w)
    const speed = hashRange(`${seed}${i}v`, 24, 90)
    const y = (hash01(`${seed}${i}o`) * (c.h + 120) + t * speed) % (c.h + 120) - 60
    c.glow(bx, y, 14, [240, 248, 255], { strength: alpha * 0.25 })
  }
}

/** 手绘心形。 */
export function heart(c, center, size, color, opts = {}) {
  const { alpha = 0.7, t = 0, seed = 'heart', beat = 1 } = opts
  const [cx, cy] = center
  const pulse = 1 + 0.06 * Math.sin(t * 4.2) * beat
  const r = size * 0.34 * pulse
  c.blob(cx - r * 0.78, cy - r * 0.35, r, color, {
    alpha, blur: size * 0.05, seed: `${seed}a`, wobble: 0.08,
  })
  c.blob(cx + r * 0.78, cy - r * 0.35, r, color, {
    alpha, blur: size * 0.05, seed: `${seed}b`, wobble: 0.08,
  })
  c.poly([[cx - r * 1.52, cy - r * 0.12], [cx + r * 1.52, cy - r * 0.12], [cx, cy + r * 1.75]],
    color, { alpha, blur: size * 0.05, edge: 0.18, wobble: size * 0.02, seed: `${seed}c` })
}

/** 录取通知单：一张纸 + 折线 + 一枚红章。 */
export function envelope(c, center, size, opts = {}) {
  const {
    t = 0, paperColor = [250, 244, 230], inkColor = INK, alpha = 1, seed = 'env',
  } = opts
  const [cx, cy] = center
  const w = size * 1.5
  const h = size
  c.poly(rectPoints(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2), paperColor, {
    alpha: 0.95 * alpha, blur: 2, edge: 0.25, wobble: 1.5, seed: `${seed}paper`,
  })
  for (let i = 0; i < 4; i++) {
    const y = cy - h * 0.26 + i * h * 0.16
    const len = w * (i === 0 ? 0.62 : 0.48)
    c.ink([[cx - w * 0.34, y], [cx - w * 0.34 + len, y]], mix(inkColor, paperColor, 0.45), {
      width: Math.max(2, h * 0.045), alpha: 0.55 * alpha, t,
      seed: `${seed}line${i}`, boil: 0.4, taper: false,
    })
  }
  c.blob(cx + w * 0.28, cy + h * 0.26, h * 0.13, [188, 82, 74], {
    alpha: 0.55 * alpha, blur: 1.6, seed: `${seed}stamp`, wobble: 0.12,
  })
}

/** 车站背景：天空 + 远山 + 铁轨。 */
export function trainStationBg(c, pal, opts = {}) {
  const { t = 0, night = false, seed = 'st' } = opts
  sky(c, pal, { t, horizon: 0.7, seed: `${seed}sky` })
  hills(c, pal, { horizon: 0.7, layers: 2, t, seed: `${seed}hill` })
  const hy = c.h * 0.72
  for (let i = 0; i < 2; i++) {
    const offset = i * 26
    c.ink([[-40, hy + offset], [c.w + 40, hy + offset - 6]], shade(pal.ground, 0.45), {
      width: 4, alpha: 0.55, t, seed: `${seed}rail${i}`, taper: false,
    })
  }
  for (let i = 0; i < 26; i++) {
    const x = (c.w * i) / 25 - 20
    c.ink([[x, hy - 8], [x + 3, hy + 34]], shade(pal.ground, 0.35), {
      width: 3, alpha: 0.35, t, seed: `${seed}sl${i}`, taper: false,
    })
  }
}
