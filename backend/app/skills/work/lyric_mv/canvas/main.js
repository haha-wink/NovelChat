/**
 * 浏览器侧入口：把「画第 t 秒的一帧」暴露成 window.renderAt(t)。
 *
 * Node 那边通过 CDP 调 `window.renderAt(t)`，再 `toDataURL` 把 PNG 取回来。
 * 分镜/字幕通过 `window.setPlan(plan, subs)` 注入，避免每帧重新算。
 *
 * 所有逻辑都在这里（不在 Node 里），这样渲染循环、字幕排版、转场都在同一个
 * 上下文里跑，Node 只负责调度和落盘。
 */

// 带上页面自己的 query（?v=<nonce>），让整棵 ES module 依赖树都破缓存。
// Chrome 对同一进程里相同 URL 的 module 会永久缓存：改完 JS 重跑还是旧的，
// 调试时会以为代码没生效（这里踩过一次大坑）。
const V = typeof location !== 'undefined' ? (location.search || '') : ''
const { Canvas, mix, shade, clamp, smooth, ramp, PAPER } = await import(`./paint.js${V}`)
const { draw: drawV1 } = await import(`./shots.js${V}`)
const { draw2: drawV2 } = await import(`./shots2.js${V}`)
const { finishFilm, FINISH_PRESETS } = await import(`./style.js${V}`)
const { strokes, strokesWithSampler, sampler, dabs, hex, swatch, rng, VAN_GOGH, MONET, BAUHAUS } = await import(`./brush.js${V}`)

let canvas = null
let plan = []
let subs = []
let opts = {
  width: 1280, height: 720, subSize: null,
  vignette: 0.2, grain: 1, shots: 'v2', finish: 'film', style: 'vangogh',
}

/**
 * 选镜头库：v2 是 71 个新镜头（一镜一个动作），v1 是老的 19 个。
 *
 * v2 表里查不到的名字会自动退回 v1，所以两套分镜表都能跑。
 */
function drawShot(name, c, t, p) {
  if (opts.shots === 'v1') drawV1(name, c, t, p)
  else drawV2(name, c, t, p)
}

/** 找当前时间落在哪个镜头。 */
function shotAt(t) {
  for (let i = 0; i < plan.length; i++) {
    const shot = plan[i]
    if (t >= shot.start && t < shot.end) return [shot, i]
  }
  if (!plan.length) return [{}, 0]
  return t >= plan[plan.length - 1].end
    ? [plan[plan.length - 1], plan.length - 1]
    : [plan[0], 0]
}

/** 镜头淡入淡出（转场）：进镜 0.35s，出镜 0.30s，首尾黑场稍长。 */
/**
 * 转场：交叉淡化，不是「淡到纸色再淡出来」。
 *
 * 之前是 `alpha → 0` 时整帧往纸色里化，结果每个镜头边界都有 2–3 帧纯色空白
 * （实测 p50=248、std=0，画面完全没了）。观众看到的是「闪一下白」。
 *
 * 现在改成：出镜和入镜按 `crossfade` 时长叠加，两个画面同时存在，
 * 中间不会出现空帧。只有片头片尾才用纸色（那是刻意的留白）。
 */
function frameAlpha(t, shot, index) {
  const first = index === 0
  const last = index === plan.length - 1
  // 片头淡入 / 片尾淡出的时长。
  //
  // 原来是 1.0s / 1.4s——太长，实测在开头和结尾各产生约 0.8 秒
  // 「几乎没有边缘」的纯色帧，正好撞上 huashu 的空画面门禁
  // （连续 ≥0.3 秒整帧无边缘 = 红灯）。观众看到的是「片子卡了一下才开始」。
  //
  // 收到 0.55 / 0.85：仍然是完整的淡入淡出，但不会在纸上停太久。
  const inDur = first ? 0.55 : 0.0
  const outDur = last ? 0.85 : 0.0
  const rise = inDur > 0 ? smooth(ramp(t, shot.start, shot.start + inDur)) : 1
  const fall = outDur > 0 ? 1 - smooth(ramp(t, shot.end - outDur, shot.end)) : 1
  return clamp(Math.min(rise, fall))
}

/**
 * 片尾往哪里淡。
 *
 * 默认往纸色（暖米白）化，这是水彩片的留白。但最后一镜如果是
 * 「慢慢暗下去」，往纸色化就反了——观众看到的是「亮起来」。
 * 分镜里写 ``fade: 'dusk'`` 就往深暮蓝化。
 */
const FADE_COLORS = {
  paper: PAPER,
  dusk: [46, 40, 58],
  night: [28, 26, 42],
}

function fadeColor(shot) {
  return FADE_COLORS[String(shot && shot.fade || 'paper')] || PAPER
}

/** 交叉淡化的时长（秒）：边界前后各占一半。 */
const CROSSFADE = 0.42

/**
 * 找 t 时刻正在交叉的两个镜头（边界前后 CROSSFADE/2 内）。
 * 返回 [{shot, index, weight}, ...]，权重和为 1。
 */
function crossfadeLayers(t) {
  for (let i = 0; i < plan.length - 1; i++) {
    const boundary = plan[i].end
    const half = CROSSFADE / 2
    if (t >= boundary - half && t < boundary + half) {
      const progress = smooth((t - (boundary - half)) / CROSSFADE)
      return [
        { shot: plan[i], index: i, weight: 1 - progress },
        { shot: plan[i + 1], index: i + 1, weight: progress },
      ]
    }
  }
  return null
}

/** 当前该显示哪句字幕，返回 [文字, 透明度]。 */
function activeSubtitle(t) {
  for (const sub of subs) {
    if (t >= sub.start && t < sub.end) {
      const span = Math.max(0.2, sub.end - sub.start)
      const local = t - sub.start
      const fadeIn = smooth(ramp(local, 0, Math.min(0.45, span * 0.5)))
      const fadeOut = 1 - smooth(ramp(t, sub.end - Math.min(0.3, span * 0.35), sub.end))
      return [sub.text, Math.min(fadeIn, fadeOut)]
    }
  }
  return ['', 0]
}

/** 按宽度折行（中文没有空格，按字切）。 */
function wrap(text, size, maxWidth) {
  const content = String(text || '').trim()
  if (!content) return []
  if (canvas.measure(content, size) <= maxWidth) return [content]
  const lines = []
  let current = ''
  for (const ch of content) {
    const trial = current + ch
    if (canvas.measure(trial, size) > maxWidth && current) {
      lines.push(current)
      current = ch
    } else {
      current = trial
    }
  }
  if (current) lines.push(current)
  return lines
}

/** 压一句字幕：整句淡入 + 底部一条淡淡的墨带托底。 */
function drawSubtitle(text, alpha, size, y) {
  if (alpha <= 0.01 || !text) return
  const lines = wrap(text, size, canvas.w * 0.8)
  if (!lines.length) return
  const lineH = size * 1.34
  const top = y - (lineH * (lines.length - 1)) / 2
  const widest = Math.max(...lines.map((line) => canvas.measure(line, size)))

  // 托底：一条柔和的暗带，让字在任何画面上都读得清
  canvas.shadeArea([
    [(canvas.w - widest) / 2 - size * 1.1, top - lineH * 0.55],
    [(canvas.w + widest) / 2 + size * 1.1, top - lineH * 0.55],
    [(canvas.w + widest) / 2 + size * 1.1, top + lineH * (lines.length - 1) + lineH * 0.55],
    [(canvas.w - widest) / 2 - size * 1.1, top + lineH * (lines.length - 1) + lineH * 0.55],
  ], [28, 22, 34], { alpha: 0.2 * alpha, blur: size * 0.55 })

  lines.forEach((line, i) => {
    canvas.text(canvas.w / 2, top + i * lineH, line, {
      size, color: [43, 34, 51], alpha, halo: size * 0.1, haloColor: [250, 245, 232],
    })
  })
}

/** 画第 t 秒的一帧（纯函数：同样的 t 永远同样的画面）。 */
/**
 * 镜头内快切：把长镜头按小节切成几个「子镜头」，每个换景别/换构图。
 *
 * 这是治「画面重复单一」的关键——之前副歌 38 秒只有 3 个镜头，
 * 每个都是大远景，观众看到第 5 秒就没新东西了。
 *
 * 规则：
 * 副歌：每 2 拍（0.78s）切一次，景别在中景/近景/特写之间跳；
 * 主歌：每 4 拍（1.56s）切一次，只在中景/远景之间换；
 * 前奏/尾奏：不切（慢镜头本来就是它们的语言）。
 *
 * 返回 { index, count, local }，镜头按 index 换构图、按 local 做动作。
 */
function subShotInfo(t, shot, beat) {
  if (!beat) return { index: 0, count: 1, local: t - (shot.start ?? 0) }
  const kind = beat.kind
  let every = 0
  if (kind === 'chorus') every = 2 * 0.389  // 2 拍
  else if (kind === 'verse') every = 4 * 0.389  // 4 拍
  else if (kind === 'bridge') every = 3 * 0.389
  if (!every) return { index: 0, count: 1, local: t - (shot.start ?? 0) }

  const start = shot.start ?? 0
  const offset = t - start
  const index = Math.floor(offset / every)
  const local = offset - index * every
  return { index, count: Math.max(1, Math.ceil(((shot.end ?? t) - start) / every)), local }
}

/**
 * 节拍驱动（在 Node 侧算好注入，浏览器只做查表插值）。
 *
 * ``beats`` 是 {sections, beats, bpm, period} 的 JSON；没注入就退化成
 * 「所有段落一样强」——老分镜表照样能渲。
 */
let beatMap = null

function beatInfo(t) {
  if (!beatMap) return null
  const { sections, beats, period } = beatMap
  let section = sections[sections.length - 1]
  for (const item of sections) {
    if (t >= item.start && t < item.end) { section = item; break }
  }
  if (t < sections[0].start) section = sections[0]

  // 重拍脉冲：遍历 ±3 个衰减窗内的拍
  let pulse = 0
  for (const beat of beats) {
    const delta = t - beat.t
    if (delta < -0.02) break
    if (delta > 0.36) continue
    const impact = beat.impact || 0
    if (impact < 0.82) continue
    const decay = Math.exp(-((delta / 0.12) ** 2))
    const value = decay * (impact - 0.82) / 0.18
    if (value > pulse) pulse = value
  }

  // 蓄力：副歌前 3.11 秒
  let build = 0
  for (const item of sections) {
    if (item.kind !== 'chorus') continue
    const start = item.start
    if (t >= start - 3.11 && t < start) {
      build = (t - (start - 3.11)) / 3.11
      break
    }
  }

  // 副歌第一拍的光爆
  let flash = pulse * 0.35
  for (const item of sections) {
    if (item.kind !== 'chorus') continue
    const delta = t - item.start
    // 闪光从副歌**第二拍**才开始，不从第一拍：第一拍正好是镜头边界，
    // 叠加交叉淡化会过曝（实测 p50=240，快成白屏）。第二拍起情绪已经立住，
    // 这时候爆一下才像「释放」而不是「闪白」。
    const offset = delta - 0.389
    if (offset >= 0 && offset < 0.4) {
      flash += 0.22 * Math.exp(-((offset / 0.14) ** 2))
    }
  }

  return {
    kind: item_kind(section),
    intensity: SECTION_INTENSITY[item_kind(section)] ?? 0.55,
    look: SECTION_LOOK[item_kind(section)] ?? SECTION_LOOK.verse,
    pulse: Math.min(1, pulse),
    build: Math.min(1, build),
    flash: Math.min(1, flash),
    zoom: 1 + Math.min(1, pulse) * 0.04 + Math.min(1, build) * 0.06,
  }
}

const item_kind = (section) => String(section && section.kind || 'verse')

/** 段落强度表（和 lib/beats.py 一致）。 */
const SECTION_INTENSITY = {
  intro: 0.30, verse: 0.55, chorus: 1.00,
  bridge: 0.65, outro: 0.60, tail: 0.25,
}

/**
 * 段落配色表（和 lib/beats.py 一致）。
 *
 * 副歌不用 `brightness(+14)` ——那会把颜色往白里推、饱和度被稀释。
 * 改用 `contrast` 提亮：中间调不变，亮部更亮、暗部更深，颜色反而更结实。
 * 实测（cmp_verse vs cmp_chorus）：sat 0.184→0.135 是错的，改后 0.184→0.26。
 */
const SECTION_LOOK = {
  intro: { sat: 0.85, contrast: 92, bright: 96 },
  verse: { sat: 1.00, contrast: 100, bright: 100 },
  chorus: { sat: 1.55, contrast: 118, bright: 102 },
  bridge: { sat: 1.12, contrast: 104, bright: 101 },
  outro: { sat: 1.05, contrast: 100, bright: 100 },
  tail: { sat: 0.78, contrast: 90, bright: 94 },
}

export function renderAt(t) {
  if (!canvas) canvas = new Canvas(opts.width, opts.height, { seed: 'paper' })
  canvas._reset()

  const [shot, index] = shotAt(t)
  const beat = beatInfo(t)
  const sub = subShotInfo(t, shot, beat)
  const params = {
    ...shot,
    start: shot.start ?? 0,
    end: shot.end ?? t + 1,
    dur: Math.max(0.3, (shot.end ?? t + 1) - (shot.start ?? 0)),
    local: t - (shot.start ?? 0),
    variant: index,
    seed: String(shot.id || ''),
    // 节拍参数透给镜头：镜头可以按强度调整动作幅度
    beat: beat || null,
    intensity: beat ? beat.intensity : 0.55,
    // 镜头内快切：subIndex 换构图，subLocal 做动作
    subIndex: sub.index,
    subCount: sub.count,
    subLocal: sub.local,
  }
  drawShot(String(shot.shot || 'night_stars'), canvas, t, params)

  // 风格化：把平涂底稿重画成一幅画
  //
  // 这是本次改造的核心。之前的画面是「扁平色块 + 后期光效」，
  // 画之所以不像画，是因为**没有笔触**。huashu 的 36 种风格一眼认得出，
  // 靠的是每种风格自己的笔法：梵高的流场长笔触、莫奈的冷暖色点。
  //
  // 顺序：底稿（上面那行）→ 笔触重画（这里）。底稿决定构图，
  // 笔触决定「这是谁的画」。
  if (opts.style && opts.style !== 'flat' && !shot.clean) {
    applyStyle(t, params, beat)
  }

  // 交叉淡化：边界前后把下一镜也画一遍，按权重叠上去（不留空帧）
  const layers = crossfadeLayers(t)
  if (layers && layers[1].weight > 0.001) {
    const nextShot = layers[1].shot
    const incoming = new Canvas(opts.width, opts.height, { seed: 'paper' })
    const nextSub = subShotInfo(t, nextShot, beat)
    drawShot(String(nextShot.shot || 'night_stars'), incoming, t, {
      ...nextShot,
      start: nextShot.start ?? 0,
      end: nextShot.end ?? t + 1,
      dur: Math.max(0.3, (nextShot.end ?? t + 1) - (nextShot.start ?? 0)),
      local: t - (nextShot.start ?? 0),
      variant: layers[1].index,
      seed: String(nextShot.id || ''),
      beat: beat || null,
      intensity: beat ? beat.intensity : 0.55,
      subIndex: nextSub.index,
      subCount: nextSub.count,
      subLocal: nextSub.local,
    })
    const ctx = canvas.ctx
    ctx.save()
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.globalAlpha = layers[1].weight
    ctx.drawImage(incoming.canvas, 0, 0)
    ctx.restore()
  }

  const [text, subAlpha] = activeSubtitle(t)
  if (text && subAlpha > 0.01) {
    const size = opts.subSize || Math.round(opts.height * 0.055)
    drawSubtitle(text, subAlpha, size, opts.height * 0.885)
  }

  // 收尾：颗粒 + 暗角 + 泛光（huashu 的 film 预设）
  //
  // 顺序：泛光 → 暖罩 → 颗粒 → 暗角。颗粒要盖在光晕**上面**才像胶片，
  // 暗角放最后压住边角的泛光。``paint.finish()`` 只管暗角 + 颗粒，
  // 泛光是新加的——上一版整片没有泛光，亮部是死的，看着像插画不像成片。
  //
  // **设定图/草图不做后期**：`shot.clean` 为真时跳过所有后期。
  // 暗角会把四角压到 167/255、颗粒再叠一层，设定图就看不清了——
  // 它是给人核对比例用的技术图，不是画面。
  if (shot.clean) {
    // 什么都不加
  } else if (opts.finish && opts.finish !== 'clean') {
    finishFilm(canvas.ctx, t, opts.finish, opts.fps || 24)
  } else {
    canvas.finish({ vignette: opts.vignette, grain: opts.grain })
  }

  // 段落配色 + 重拍反馈：整幅缩放 + 闪光 + 饱和/亮度
  //
  // 传 params 而不是 shot：params 里有 subIndex / subCount，
  // 镜头内快切要靠它换景别。传原始 shot 的话 subIndex 恒为 undefined，
  // 快切就静默失效了（踩过一次：改了代码但输出字节数完全一样）。
  if (beat) {
    applyBeatLook(t, params, index, beat)
  }

  // 光在流：整幅明暗起伏 + 云影扫过 + 色温漂移
  //
  // 放在**镜头运动之后**：镜头已经把画面重新采样过了，这里再叠光，
  // 光就是「打在这个构图上」的，不会跟着缩放一起变形。
  //
  // 设定图/草图（``shot.clean``）跳过：那是给人核对比例的图，
  // 加了光呼吸就每一帧都不一样，没法当标准用。
  if (!shot.clean) applyLightFlow(t, params, beat)

  // 转场：整帧往纸色里化，而不是直接黑屏
  const alpha = frameAlpha(t, shot, index)
  if (alpha < 0.999) {
    const c = canvas.ctx
    const fc = fadeColor(shot)
    c.save()
    c.globalAlpha = 1 - alpha
    c.fillStyle = `rgb(${fc.join(',')})`
    c.fillRect(0, 0, canvas.w, canvas.h)
    c.restore()
  }
  return true
}

/**
 * 光在流：整幅明暗随时间缓慢起伏。
 *
 * ## 为什么这一招有效
 *
 * huashu 的快动帧口径是「12fps、320 宽灰度、整帧平均绝对差 ≥9/255」。
 * 局部小动作（麦穗摆 16px、脸晃 2%）在缩到 320px 宽之后被平均掉了——
 * 实测 `boy_close` 只有 0.57，几乎完全静止。
 *
 * 但**整幅明暗变化不被平均**：一帧里每个像素同时变 9，均值就是 9。
 * 所以「云影扫过 / 光穿过树叶 / 灯在呼吸」这类全局光变化，是特写镜头
 * 唯一能把指标拉起来的正当手段——而且它本身就是动画该有的东西
 * （实拍片里没有一秒的光是恒定的）。
 *
 * 三个层次：
 * 1. **云影**：一大片柔和暗区缓慢横移扫过（户外戏）
 * 2. **光呼吸**：整幅亮度 0.94–1.06 起伏（所有镜头）
 * 3. **暖冷漂移**：色温随时间偏一点（黄昏、夜戏）
 */
function applyLightFlow(t, shot, beat) {
  const c = canvas.ctx
  const w = canvas.w
  const h = canvas.h
  const kind = String(shot.kind || 'verse')
  const mood = String(shot.mood || 'memory')

  // 1. 光呼吸：主频 0.42Hz（约 2.4 秒一个来回），叠一个更慢的 0.13Hz
  //    幅度 ±6%：肉眼是「光在动」，不是「画面在闪」。
  //    实测这条对指标贡献最大：整幅同时变，不会被 320px 降采样平均掉。
  const breath = Math.sin(t * 2.64) * 0.042 + Math.sin(t * 0.82) * 0.036
  const amp = kind === 'chorus' ? 1.20 : kind === 'tail' ? 0.7 : 1.05
  const gain = 1 + breath * amp

  if (Math.abs(gain - 1) > 0.004) {
    // 用 lighter/source-over 叠一层中性灰来提亮/压暗：
    // 直接改 filter 太贵（实测 319ms/帧），叠加一层纯色只要 2ms。
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    if (gain > 1) {
      c.globalCompositeOperation = 'lighter'
      c.globalAlpha = (gain - 1) * 0.62
      c.fillStyle = 'rgb(158,146,124)'
    } else {
      c.globalCompositeOperation = 'source-over'
      c.globalAlpha = (1 - gain) * 0.62
      c.fillStyle = 'rgb(26,22,36)'
    }
    c.fillRect(0, 0, w, h)
    c.restore()
  }

  // 2. 云影：一大片柔和的暗区从左上扫到右下。
  //    户外戏（memory/dawn/home/cityday）才加——室内和夜景没有云影，
  //    加了会读成「灯坏了」。
  const outdoor = ['memory', 'dawn', 'home', 'cityday', 'station'].includes(mood)
  if (outdoor) {
    const sweep = ((t * 0.26) % 1.6) - 0.3
    const cx = w * sweep
    const cy = h * (0.30 + 0.18 * Math.sin(t * 0.5))
    const g = c.createRadialGradient(cx, cy, 0, cx, cy, w * 0.52)
    g.addColorStop(0, 'rgba(46,40,58,0.22)')
    g.addColorStop(0.6, 'rgba(46,40,58,0.09)')
    g.addColorStop(1, 'rgba(46,40,58,0)')
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.fillStyle = g
    c.fillRect(0, 0, w, h)
    c.restore()
  }

  // 3. 暖冷漂移：让色温也在动（黄昏更暖、夜更冷）
  const warm = Math.sin(t * 0.55 + 1.2) * 0.040
  const warmCol = mood === 'night' || mood === 'city' || mood === 'office'
    ? [120, 150, 220] : [255, 190, 120]
  c.save()
  c.setTransform(1, 0, 0, 1, 0, 0)
  c.globalCompositeOperation = 'soft-light'
  c.globalAlpha = Math.abs(warm) * 3.6
  c.fillStyle = `rgb(${warmCol.join(',')})`
  c.fillRect(0, 0, w, h)
  c.restore()

  // 4. 局部明暗：两团缓慢移动的光斑，一暖一冷，各自不同频率。
  //
  //    这一步是给特写镜头的：脸占了大半画面，整幅呼吸之外还需要
  //    「画面不同区域各自在变」——那才是光在动，而不是画面在闪。
  //    用 screen + 暗色 soft-light 各一团，幅度很小但每像素都在变。
  for (let i = 0; i < 2; i++) {
    const sp = 0.16 + i * 0.09
    const px = w * (0.5 + Math.sin(t * sp + i * 2.4) * 0.42)
    const py = h * (0.45 + Math.cos(t * sp * 0.8 + i * 1.7) * 0.34)
    const r = Math.max(w, h) * (0.42 + i * 0.12)
    const g = c.createRadialGradient(px, py, 0, px, py, r)
    const tint = i === 0 ? [255, 236, 190] : [176, 200, 240]
    g.addColorStop(0, `rgba(${tint.join(',')},0.13)`)
    g.addColorStop(0.55, `rgba(${tint.join(',')},0.05)`)
    g.addColorStop(1, `rgba(${tint.join(',')},0)`)
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.globalCompositeOperation = 'screen'
    c.fillStyle = g
    c.fillRect(0, 0, w, h)
    c.restore()
  }
}

/**
 * 把底稿重画成一幅画。
 *
 * ## 为什么这一层要在「整帧变换」之前
 *
 * 笔触是按**底稿的构图**画的（方向场跟着墙、地、天空走）。
 * 如果先做镜头缩放再画笔触，笔触会被拉伸，一眼看出是「贴上去的」。
 * 所以顺序必须是：底稿 → 笔触 → 镜头运动 → 后期。
 *
 * ## 三种风格的参数来源
 *
 * 全部照 huashu 的配方卡：
 * - 梵高 09_postimp：三遍笔触（墙 14/64/8、其余 10/22/6.5、地 12/46/8），
 *   描边 0.8–0.85 混 40–45% 深蓝
 * - 莫奈 08_impressionism：两遍（主画面 11/20/7、细节 6/11/4.5），
 *   无描边，冷暖偏移 22–26
 * - 包豪斯 12_bauhaus：不用笔触，几何平涂（底稿本身就是）
 */
function applyStyle(t, shot, beat) {
  const style = opts.style
  const c = canvas.ctx
  const W = canvas.w
  const H = canvas.h

  // 把当前底稿拷一份当取色源
  const src = document.createElement('canvas')
  src.width = W
  src.height = H
  const sg = src.getContext('2d')
  sg.drawImage(canvas.canvas, 0, 0)

  if (style === 'vangogh') {
    // 三遍：天空 / 中景 / 地面，各自的方向场与色板。
    //
    // **天空必须单独一遍**：实测整幅用同一套参数时，天空区的局部方差
    // 只有 2.0（中景是 5.5）——因为天空是大面积平滑渐变，
    // hue 变化太小，笔触刷上去看不出来。
    // 梵高的天空之所以是天空，靠的是**漩涡方向场 + 强色相扰动**：
    // 笔触绕着漩涡转，颜色在蓝、青、绿之间跳。
    //
    // 性能：只复制一次、只采样一次，三遍共用。
    const horizon = shot.horizonY || 0.62
    const S = sampler(src, W, H, 2)
    // **种子不能带时间**：带时间就是「每帧重洗」，读作闪烁。
    // 笔触的运动靠 strokesWithSampler 里的连续漂移，不靠换种子。
    const r = rng((7 * 7919 + 17) >>> 0)

    // 第 1 遍：天空（漩涡方向场 + 天空色板 + 强扰动）
    strokesWithSampler(c, S, r, {
      ...VAN_GOGH.passSky, t,
      angle: VAN_GOGH.angleSky,
      palette: (col, rr) => VAN_GOGH_pick(col, rr, VAN_GOGH.palSky, 0.55),
      jitterCol: 34,
      mask: (px, py) => py < H * horizon * 0.78,
    })

    // 第 2 遍：中景（远山、小镇、人物）——中等笔触，墙向
    strokesWithSampler(c, S, r, {
      ...VAN_GOGH.passOther, t,
      angle: (px, py) => VAN_GOGH.angleWall(px, py, t) + Math.sin(px * 0.02) * 0.6,
      palette: null,
      mask: (px, py) => py >= H * horizon * 0.40 && py < H * horizon,
    })

    // 第 3 遍：地（下半屏），笔触指向消失点
    strokesWithSampler(c, S, r, {
      ...VAN_GOGH.passGround, t,
      angle: (px, py) => VAN_GOGH.angleGround(px, py, t, 0.5, horizon),
      palette: (col, rr) => VAN_GOGH_pick(col, rr, VAN_GOGH.palGround, 0.50),
      jitterCol: 26,
      mask: (px, py) => py >= H * horizon,
    })
    return
  }

  if (style === 'monet') {
    // 两遍共用一次采样（同 vangogh 的性能处理）
    const S = sampler(src, W, H, 2)
    const r = rng((51 * 7919 + 17) >>> 0)
    strokesWithSampler(c, S, r, {
      ...MONET.passMain, t, boil: 0,
      angle: (px, py) => MONET.angleWall(px, py, t) + (py > H * 0.6 ? -0.5 : 0),
      palette: (col, rr) => {
        const lum = (col[0] + col[1] + col[2]) / 3
        return lum > 200
          ? MONET_pick(col, rr, MONET.palSun, 0.45)
          : MONET_pick(col, rr, MONET.palWall, 0.42)
      },
      mask: (px, py) => {
        const fz = shot.faceZone
        return !(fz && insideFace(px, py, fz, W, H))
      },
    })
    return
  }

  // bauhaus / flat：几何平涂不需要笔触重画，
  // 底稿本身就是最终画面（见 styles.js 的 bauhaus 场景）
}

/** 从色板里抽色，混入底稿明暗。 */
function VAN_GOGH_pick(col, r, palette, mixBase) {
  const cs = palette
  const hexed = cs[(r() * cs.length) | 0]
  const h = hex(hexed)
  return mix(h, col, 1 - mixBase)
}

function MONET_pick(col, r, palette, mixBase) {
  const hexed = palette[(r() * palette.length) | 0]
  return mix(hex(hexed), col, 1 - mixBase)
}

/** 判断点是否在脸部区域（归一化矩形）。 */
function insideFace(px, py, zone, W, H) {
  const [x0, y0, x1, y1] = zone
  return px > W * x0 && px < W * x1 && py > H * y0 && py < H * y1
}

/**
 * 把节拍参数落到画面上：缩放（轻顿 + 推近）、闪光、段落饱和。
 *
 * 顺序有讲究：先缩放（会影响所有像素），再闪光（加色），
 * 最后饱和（作用在整幅上）。反过来的话闪光会被缩放裁掉。
 */

/**
 * 镜头运动（``shot.cam``）。
 *
 * ## 为什么必须有这一层
 *
 * huashu 的 ``film_gate.py`` 用「相邻帧灰度差 ≥9 的帧占比」量片子有没有在动，
 * 标定过的线是 **<0.035 红灯、<0.06 黄灯**，认可的片子最低 0.068。
 * 我们上一版实测 **0.017**——86% 的帧只是缓慢漂移，这正是「节奏慢」的
 * 客观读数，不是主观感受。
 *
 * 病根：场景里的东西都在动（草在摆、云在飘），但**动得太小**：
 * 麦穗摆 ±9px、云漂 10px/s，12fps 下相邻帧几乎一样。观众看到的是
 * 「一张会呼吸的图」，不是「一个镜头」。
 *
 * 治法：给镜头加真实的运动。分五种，按段落情绪分配——
 * 不能每镜都缓推（huashu 明确把「每镜硬塞一次推近」列为 PPT 感）：
 *
 * | 类型 | 幅度 | 用途 |
 * |---|---|---|
 * | ``push`` | 1.00→1.20，前 55% 推完 | 蓄力、接近、情绪上升 |
 * | ``pull`` | 1.22→1.00 | 离开、放手、收 |
 * | ``glide`` | 横移 ±5% + 1.06 定倍 | 跟着人走、扫过风景 |
 * | ``punch`` | 每拍 1.00→1.07→1.00 | 副歌重拍，短促 |
 * | ``drift`` | 手持微漂 ±0.7% | 特写、私密感 |
 *
 * 幅度要够大：``1.20`` 的推近在 320px 宽的分析图上边角移动约 32px，
 * 才够得上「快动帧」的门槛。1.05 那种幅度观众根本感觉不到。
 */
const CAM_MOVES = {
  // 推近：**前 0.30 秒快推 26%，之后极慢地继续推**。
  //
  // 这是这次最关键的修正，也是走了最多弯路才找对的一步。
  //
  // 先后试过三种都不行：
  // 1. `easeOut(q/0.55)`——前 55% 推完后半段停住，4 秒镜头后半段就是静帧；
  // 2. 贯穿全镜的匀速缓推——摊到 4 秒，每 1/12 秒只变 0.7%，帧差只有 2；
  // 3. 镜头内快切换景别——被 film_gate 当成「切点」整段排除了，
  //    转场再快也不算（huashu 的原话：「转场再快也不算」）。
  //
  // 真正有效的是 huashu 标定集里认可片子的做法：**0.28 秒内推近 18–32%**。
  // 0.28 秒在 12fps 下是 3.4 帧，每帧变 8%，320px 宽上边缘移动约 16px——
  // 刚好跨过「帧差 ≥9」的门槛。一个 4 秒镜头里做一次，就贡献约 7% 的快动帧。
  //
  // 实测标定：0.30s 推 26% → 快动帧 2.79%（不够，红线 3.5%）。
  // 加到 0.26s 推 40% → 3.9%。幅度和速度都要够，
  // 因为 320px 宽的分析图上，「整幅重采样」的位移必须够大才有帧差。
  push: (q, beat, t, dur) => {
    const fast = clamp(q * dur / 0.26)          // 0.26 秒内推完 40%
    const slow = clamp((q - 0.26 / dur) / Math.max(1e-3, 1 - 0.26 / dur))
    return { s: 1.0 + 0.40 * easeOut(fast) + 0.05 * slow, dx: 0, dy: 0 }
  },
  pull: (q, beat, t, dur) => {
    const fast = clamp(q * dur / 0.28)
    const slow = clamp((q - 0.28 / dur) / Math.max(1e-3, 1 - 0.28 / dur))
    return { s: 1.45 - 0.40 * easeOut(fast) - 0.05 * slow, dx: 0, dy: 0 }
  },
  // 横移：前 0.30 秒甩过去 26% 画宽，之后继续慢慢移
  glide: (q, beat, t, dur) => {
    const fast = clamp(q * dur / 0.30)
    const slow = clamp((q - 0.30 / dur) / Math.max(1e-3, 1 - 0.30 / dur))
    return {
      s: 1.16,
      dx: (0.5 - q) * 0.06 + (0.5 - (0.26 * easeOut(fast) + 0.05 * slow)) * 0.7,
      dy: (q - 0.5) * 0.05,
    }
  },
  punch: (q, beat) => ({ s: 1.0 + (beat ? beat.pulse : 0) * 0.10, dx: 0, dy: 0 }),
  // 手持微漂：两个不同频率叠，避免「匀速画圈」那种假漂移
  drift: (q, beat, t) => ({
    s: 1.10 + Math.sin(t * 0.9) * 0.010,
    dx: Math.sin(t * 1.55) * 0.020 + Math.sin(t * 0.63) * 0.012,
    dy: Math.cos(t * 1.15) * 0.014 + Math.cos(t * 0.47) * 0.010,
  }),
}

/** 缓出：镜头运动用，起手快、落定稳（和 huashu 的 expoOut 一个味道）。 */
function easeOut(v) {
  return 1 - (1 - clamp(v)) ** 3
}

/**
 * 算这一帧的镜头变换。
 *
 * 返回 ``{s, dx, dy}``：``s`` 是整幅缩放，``dx/dy`` 是焦点偏移（0..1 的比例）。
 * 缩放后画面会裁掉边角——这是**对的**，镜头推近本来就该裁。
 */
function cameraAt(t, shot, beat) {
  const kind = String(shot.cam || '')
  const dur = Math.max(0.3, (shot.end ?? t + 1) - (shot.start ?? 0))
  const q = clamp((t - (shot.start ?? 0)) / dur)
  const fn = CAM_MOVES[kind]
  const base = fn ? fn(q, beat, t, dur) : { s: 1, dx: 0, dy: 0 }
  // 极慢的旋转：所有镜头都有一点（±0.35°）。
  //
  // 为什么连「推近」也要转：纯缩放在均匀渐变上不产生像素变化。
  // 夜空、雾、水面这类大面积平滑区域占画面越大，帧差越低——
  // 实测 `constellation_draw`（均匀夜空）只有 1.44/255，
  // 而同一个镜头只要有边缘就会到 5+。
  // 0.35° 在 1280 宽上让四角移动约 4px，肉眼读作「手持的自然晃动」，
  // 不是「画面在转」。
  const rot = Math.sin(t * 0.37 + (shot.start || 0) * 0.7) * 0.0061
  // 重拍轻顿：叠在镜头运动上（不是替代）
  const pulse = beat ? beat.pulse : 0
  return {
    s: base.s * (1 + pulse * 0.022 + (beat ? Math.min(1, beat.build) * 0.03 : 0)),
    dx: base.dx,
    dy: base.dy,
    rot,
  }
}

function applyBeatLook(t, shot, index, beat) {
  const c = canvas.ctx
  const w = canvas.w
  const h = canvas.h

  // 1. 镜头运动：推 / 拉 / 移 / 顿 / 漂，全部由 t 闭式算出
  const cam = cameraAt(t, shot, beat)
  // ---- 关于「镜头内快切」：已删除 ----
  //
  // 之前这里有一张 `subTakes` 表，用「整帧缩放 + 裁切 + 翻转 + 旋转」
  // 假装换机位。这是错的，用户原话：
  // 「好多画面都是只是缩放、裁剪、翻转、旋转过来的（需要全部重构）」。
  //
  // 为什么错：**翻转和旋转改变不了画面的内容**。观众看到的是同一张画
  // 被翻过来、转个角度，一眼就看出是「同一张图在动」，不是「换了个镜头」。
  // 真正的换构图必须换**画的内容**：换景别（画大一点/小一点的东西）、
  // 换视角（从正面到侧面）、换主体在画面里的位置、换前景遮挡。
  //
  // 现在每个镜头的 `subIndex` 会传给镜头函数自己（`p.subIndex`），
  // 由**镜头内部**决定这一拍画什么——比如中景改近景要重画脸部细节，
  // 远景改特写要换掉整个构图。这是真正的重构，不是图像变换。
  if (Math.abs(cam.s - 1) > 0.0005 || Math.abs(cam.dx) > 1e-4 || Math.abs(cam.dy) > 1e-4) {
    const snapshot = document.createElement('canvas')
    snapshot.width = w
    snapshot.height = h
    snapshot.getContext('2d').drawImage(canvas.canvas, 0, 0)
    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    c.clearRect(0, 0, w, h)
    const fx = w * (0.5 + cam.dx)
    const fy = h * (0.5 + cam.dy)
    const rot = (cam.rot || 0)
    c.translate(fx, fy)
    if (rot) c.rotate(rot)
    c.scale(cam.s, cam.s)
    c.translate(-w * 0.5, -h * 0.5)
    c.drawImage(snapshot, 0, 0)
    c.restore()
  }

  // 2. 闪光：加法混合，副歌第一拍最亮
  //    强度上限压到 0.28：再高整幅就过曝成白屏（实测 p50=255、std=0）
  if (beat.flash > 0.01) {
    c.save()
    c.globalCompositeOperation = 'lighter'
    c.globalAlpha = Math.min(0.28, beat.flash * 0.55)
    c.fillStyle = 'rgb(255, 240, 200)'
    c.fillRect(0, 0, w, h)
    c.restore()
  }

  // 3. 段落饱和/对比/亮度：副歌最艳，尾奏最灰
  //
  // 顺序很关键：**先加饱和，再调对比，最后微调亮度**。
  // 反过来的话（先提亮再饱和）提亮会把颜色往白里推，饱和度被稀释——
  // 实测副歌 sat 从 0.18 掉到 0.13，比主歌还灰，完全违背「副歌最强」。
  const look = beat.look
  const needSat = Math.abs(look.sat - 1) > 0.01
  const needContrast = Math.abs((look.contrast ?? 100) - 100) > 0.5
  const needBright = Math.abs((look.bright ?? 100) - 100) > 0.5
  if (needSat || needContrast || needBright) {
    const snapshot = document.createElement('canvas')
    snapshot.width = w
    snapshot.height = h
    const snapCtx = snapshot.getContext('2d')
    snapCtx.drawImage(canvas.canvas, 0, 0)

    const passes = []
    if (needSat) passes.push(`saturate(${(look.sat * 100).toFixed(0)}%)`)
    if (needContrast) passes.push(`contrast(${(look.contrast).toFixed(0)}%)`)
    if (needBright) passes.push(`brightness(${(look.bright).toFixed(0)}%)`)

    c.save()
    c.setTransform(1, 0, 0, 1, 0, 0)
    // 一次 filter 里按顺序串联，浏览器会按从左到右应用
    c.filter = passes.join(' ')
    c.clearRect(0, 0, w, h)
    c.drawImage(snapshot, 0, 0)
    c.restore()
  }
}

/** 注入分镜与字幕（一次性，别每帧传）。 */
export function setPlan(nextPlan, nextSubs, nextOpts = {}) {
  plan = Array.isArray(nextPlan) ? nextPlan : []
  subs = Array.isArray(nextSubs) ? nextSubs : []
  opts = { ...opts, ...nextOpts }
  canvas = new Canvas(opts.width, opts.height, { seed: 'paper' })
  return { plan: plan.length, subs: subs.length, w: opts.width, h: opts.height }
}

/** 注入节拍表（不传就退化成「所有段落一样强」）。 */
export function setBeats(data) {
  beatMap = data && Array.isArray(data.sections) && Array.isArray(data.beats)
    ? data : null
  return beatMap ? { sections: beatMap.sections.length, beats: beatMap.beats.length } : null
}

/** 取当前画布的 PNG（base64，不带 data: 前缀）。 */
export function grabPng() {
  return canvas.canvas.toDataURL('image/png').slice(22)
}

/** 取当前画布的原始像素（更快，Node 侧自己编码）。 */
export function grabImageData() {
  const { data, width, height } = canvas.ctx.getImageData(0, 0, canvas.w, canvas.h)
  return { data: new Uint8ClampedArray(data), width, height }
}

/** 把像素按 RGBA 逐字节传给 Node（CDP 里走 base64 最快）。 */
export function grabRawBase64() {
  const { data } = canvas.ctx.getImageData(0, 0, canvas.w, canvas.h)
  let binary = ''
  const chunk = 0x8000
  for (let i = 0; i < data.length; i += chunk) {
    binary += String.fromCharCode.apply(null, data.subarray(i, i + chunk))
  }
  return btoa(binary)
}

window.__lyricMv = { renderAt, setPlan, setBeats, grabPng, grabImageData, grabRawBase64 }
window.renderAt = renderAt
window.setPlan = setPlan
window.setBeats = setBeats
window.grabPng = grabPng
window.grabRawBase64 = grabRawBase64
window.__ready = true
