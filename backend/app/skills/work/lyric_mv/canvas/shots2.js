/**
 * 镜头注册表 v2：把 71 个镜头名字映射到实现函数。
 *
 * v2 的 71 个镜头类型分成两个文件写（`shots2a.js` 前 36 个、
 * `shots2b.js` 后 37 个），这里合成一张表。
 *
 * 为什么不用一个大文件：单文件 2000+ 行改起来容易改坏（v1 就踩过
 * `sed` 把参数删掉、块注释没闭合的坑），拆开每个文件都好读好改。
 */

import * as A from './shots2a.js'
import * as B from './shots2b.js'
import * as SH from './sheetshot.js'
import { rectPoints } from './paint.js'
import { mood } from './palette.js'

/** 71 个 v2 镜头。 */
export const SHOTS2 = {
  // 设定图 / 草图（不是正片镜头，用 --plan 单独渲）
  character_sheet: SH.characterSheet,
  contact_sketch: SH.contactSketch,

  // 前奏
  sky_dawn: A.skyDawn,
  town_wide: A.townWide,
  road_walk: A.roadWalk,
  window_light: A.windowLight,
  title_card: A.titleCard,

  // 主歌1
  hands_close: A.handsClose,
  girl_close: A.girlClose,
  look_up: A.lookUp,
  field_wide: A.fieldWide,
  field_walk: A.fieldWalk,
  letter_hands: A.letterHands,
  letter_close: A.letterClose,
  boy_close: A.boyClose,

  // 副歌1
  two_backs_wide: A.twoBacksWide,
  two_backs_mid: A.twoBacksMid,
  hand_let_go: A.handLetGo,
  boy_back: A.boyBack,
  girl_walk_away: A.girlWalkAway,
  stars_wide: A.starsWide,
  constellation_draw: A.constellationDraw,
  constellation_bloom: A.constellationBloom,
  moon_close: A.moonClose,
  boy_look_up: A.boyLookUp,
  field_night_wide: A.fieldNightWide,

  // 主歌2
  city_enter: A.cityEnter,
  city_crowd: A.cityCrowd,
  suitcase_close: A.suitcaseClose,
  city_window_wide: A.cityWindowWide,
  city_window_rain: A.cityWindowRain,
  girl_window_close: A.girlWindowClose,

  // 副歌2
  rain_street: B.rainStreet,
  umbrella_close: B.umbrellaClose,
  puddle_reflect: B.puddleReflect,
  phone_screen: B.phoneScreen,
  subway_pass: B.subwayPass,
  escalator: B.escalator,
  train_depart: B.trainDepart,
  platform_empty: B.platformEmpty,
  smoke_close: B.smokeClose,
  rail_recede: B.railRecede,
  signal_light: B.signalLight,

  // 间奏2
  station_wide: B.stationWide,
  train_window_face: B.trainWindowFace,
  hands_on_glass: B.handsOnGlass,
  office_wide: B.officeWide,
  office_desk: B.officeDesk,
  office_girl: B.officeGirl,

  // 副歌3
  field_reunion_wide: B.fieldReunionWide,
  field_reunion_run: B.fieldReunionRun,
  embrace_close: B.embraceClose,
  sunset_wide: B.sunsetWide,
  silhouette_close: B.silhouetteClose,
  wheat_gold: B.wheatGold,

  // 尾声
  walk_together: B.walkTogether,
  hands_hold_close: B.handsHoldClose,
  sunset_deep: B.sunsetDeep,
  town_dusk: B.townDusk,
  road_dusk: B.roadDusk,
  stars_rise: B.starsRise,
  moon_rise: B.moonRise,
  field_dark: B.fieldDark,
  window_lit: B.windowLit,
  chimney_smoke: B.chimneySmoke,
  path_night: B.pathNight,
  silhouette_night: B.silhouetteNight,
  field_far: B.fieldFar,
  sky_night_wide: B.skyNightWide,

  // 尾奏
  two_backs_dusk: B.twoBacksDusk,
  wheat_wind: B.wheatWind,
  title_fade: B.titleFade,
  fade_out: B.fadeOut,
}

/**
 * 缺镜头时的兜底。
 *
 * 上一版退回 v1 的 `field_hold`——那是**另一套人物**（圆头豆豆眼），
 * 一旦触发就会在片子里突然换个人。现在改成画一个空景，
 * 没有人物总比换个人好。
 */
function fallback(c, t, p) {
  const P = mood(p.mood || 'memory')
  c.poly(rectPoints(-40, -40, c.w + 40, c.h + 40), P.sky[1], {
    alpha: 0.9, blur: 10, edge: 0, seed: 'fb', layers: 2,
  })
  c.poly(rectPoints(-40, c.h * 0.55, c.w + 40, c.h + 40), P.ground, {
    alpha: 0.7, blur: 12, edge: 0, seed: 'fb2', layers: 2,
  })
}

/**
 * 画一镜。
 *
 * 只查 v2 表。**不再退回 v1**——v1 是另一套人物和另一套画法，
 * 退回它等于在片子里换风格。查不到就画空景，宁可少一镜画面。
 */
export function draw2(name, c, t, p) {
  const key = String(name)
  const fn = SHOTS2[key]
  if (fn) return fn(c, t, p)
  return fallback(c, t, p)
}

/** 检查分镜表里有没有未实现的镜头名（渲染前先自检）。 */
export function missing(plan) {
  const out = new Set()
  for (const shot of plan || []) {
    const key = String(shot.shot || '')
    if (key && !SHOTS2[key]) out.add(key)
  }
  return [...out]
}

export default SHOTS2
