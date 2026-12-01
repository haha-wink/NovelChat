"""场景图元库：把「车站 / 车厢 / 月亮 / 星轨」这些反复出现的画面部件做成固定函数。

**为什么需要它**：之前每个镜头都由 LLM 从零手写 `stationFar()` / `platform()` /
`trainPass()`，结果同一条片子里 s0 的站台和 s5 的站台是两份代码——比例、颜色、
灭点全对不上，用户看到的就是「镜头之间连不起来、像色块拼贴」。

这里的做法是：**画法固定、参数化**。LLM 只决定「这一镜用哪些部件、参数怎么调、
镜头怎么动」，不再自己画矩形。这样：

* 同一个世界在所有镜头里长得一样（连贯）；
* 水彩质感由 p5.brush 的 wash/fill/bleed 参数统一控制（不再是一块死色）；
* 生成的代码量大幅下降，LLM 出错空间也小。

所有函数都挂在 ``window.SCENERY`` 上，注入到模板的 ``src/scenery.js``，
场景代码里直接 ``SCENERY.stationPlatform(...)`` 调用。
"""

from __future__ import annotations

#: 图元库 JS（注入 project/src/scenery.js，由 studio.html 在 core.js 之后加载）
SCENERY_JS = r"""
// scenery.js —— 固定场景图元（由 skills/work/animation/scenery.py 生成，勿手改）
// 设计原则：一个部件只画一次，全片复用；参数化位置/尺度/时间，LLM 只做调度。
(() => {
  const S = {};
  window.SCENERY = S;

  // ---------- 通用小工具 ----------
  const px = (k) => W * k, py = (k) => H * k;
  const clamp01 = (v) => Math.max(0, Math.min(1, v));

  // 水彩矩形：wash 铺色 + 可选描边（所有部件的基础笔触）
  S.washRect = function (x, y, w, h, col, o = {}) {
    paint(rectPts(x, y, w, h, o.j ?? 1.2), {
      wash: col, washOp: o.op ?? 240,
      fill: o.fill || null, fillOp: o.fillOp ?? 0,
      ink: o.ink === undefined ? PAL.ink : o.ink,
      sw: o.sw ?? 1.0, tex: o.tex ?? .5, bleed: o.bleed ?? .18,
    });
  };

  // ---------- 天空 ----------
  // kind: 'night' | 'dusk' | 'day' | 'indoor'
  S.sky = function (kind = 'night', o = {}) {
    const base = {
      night: [PAL.night, PAL.indigo],
      dusk: [mixCol(PAL.ochre, PAL.clay, .5), PAL.clayDk],
      day: [PAL.sky, PAL.skyLt || PAL.sky],
      indoor: [PAL.night, PAL.night],
    }[kind] || [PAL.night, PAL.indigo];
    paint(rectPts(-px(.12), -py(.2), W * 1.3, H * 1.4), {
      wash: base[0], washOp: 255, ink: null, tex: .45, bleed: .14,
    });
    paint(rectPts(-px(.12), py(.42), W * 1.3, H * .7), {
      wash: base[1], washOp: o.horizonOp ?? 190, ink: null, tex: .5, bleed: .22,
    });
  };

  // ---------- 月亮 ----------
  S.moon = function (x = .78, y = .16, r = 62, o = {}) {
    boilSeed('moon' + (o.seed || ''));
    glow(px(x), py(y), r * 2.2, '#FFF3C8', o.glow ?? .5);
    paint(ellPts(px(x), py(y), r, r, 30, .5), {
      wash: PAL.cream, washOp: 245, fill: '#FFF9E4', fillOp: 200,
      ink: null, tex: .3, bleed: .12,
    });
    // 月海：两三个淡斑，避免一块死白
    for (let i = 0; i < 3; i++) {
      boilSeed('maria' + i);
      paint(ellPts(px(x) - r * .25 + i * r * .3, py(y) - r * .2 + i * r * .28,
                   r * (.16 + i * .05), r * (.13 + i * .04), 16, .6), {
        wash: '#E8DCB8', washOp: 110, ink: null, tex: .3, bleed: .1,
      });
    }
  };

  // ---------- 星空 ----------
  S.stars = function (t, o = {}) {
    const n = o.count ?? 28, k = o.scale ?? 1;
    for (let i = 0; i < n; i++) {
      const h1 = hash(i * 3 + 1), h2 = hash(i * 7 + 5), h3 = hash(i * 11 + 9);
      const sx = (h1 * 1.15 - .05) * W, sy = (h2 * .44 + .02) * H;
      const tw = .55 + .45 * Math.sin(t * 1.7 + h3 * 9);
      const r = (1.2 + h3 * 2.6) * (.7 + .5 * tw) * k;
      boilSeed('star' + i);
      glow(sx, sy, r * 3.2, '#FFF6D8', .35 * tw * k);
      paint(ellPts(sx, sy, r, r, 12, .4), {
        wash: PAL.cream, washOp: 230 * tw, ink: null, tex: .2, bleed: .05,
      });
    }
  };

  // 流星：从 a 划到 b，p=0..1
  S.meteor = function (p, ax = .2, ay = .1, bx = .55, by = .3, o = {}) {
    if (p <= 0 || p >= 1) return;
    const x0 = px(ax) + (px(bx) - px(ax)) * p;
    const y0 = py(ay) + (py(by) - py(ay)) * p;
    const x1 = px(ax) + (px(bx) - px(ax)) * Math.max(0, p - .18);
    const y1 = py(ay) + (py(by) - py(ay)) * Math.max(0, p - .18);
    boilSeed('meteor');
    inkLine([[x1, y1], [x0, y0]], o.sw ?? 3.4, o.col || '#FFF6D8', 'ink', .2);
    glow(x0, y0, o.r ?? 70, o.col || '#FFF6D8', .55);
    paint(ellPts(x0, y0, 5, 5, 12, .5), { wash: '#FFFFFF', washOp: 250, ink: null, tex: .1 });
  };

  // ---------- 远景 ----------
  // 山脊：一条起伏的水彩剪影，depth 越小越远越淡
  S.ridge = function (o = {}) {
    const y = o.y ?? .58, amp = o.amp ?? .06, col = o.col || PAL.indigo;
    const pts = [[-px(.1), H]];
    const seg = 7;
    for (let i = 0; i <= seg; i++) {
      const x = -px(.1) + (W * 1.2) * (i / seg);
      const hh = Math.sin(i * 1.7 + (o.seed || 0)) * amp + Math.sin(i * .6) * amp * .5;
      pts.push([x, py(y) - hh * H]);
    }
    pts.push([W * 1.1, H]);
    boilSeed('ridge' + (o.seed || ''));
    paint(pts, {
      wash: col, washOp: o.op ?? 120, fill: col, fillOp: o.fillOp ?? 80,
      ink: null, tex: .6, bleed: .24,
    });
  };

  // 城镇剪影：一排高低不一的坡屋顶 + 零星暖窗
  S.town = function (o = {}) {
    const y = o.y ?? .62, col = o.col || PAL.indigo, n = o.houses ?? 7;
    for (let i = 0; i < n; i++) {
      boilSeed('house' + i);
      const bw = W * (.045 + hash(i + 2) * .04);
      const bh = H * (.035 + hash(i + 7) * .06);
      const x = W * .02 + i * W * .085;
      const base = py(y);
      paint(rectPts(x, base - bh, bw, bh, 1.4), {
        wash: col, washOp: o.op ?? 210, fill: col, fillOp: 110,
        ink: PAL.ink, sw: .9, tex: .5, bleed: .16,
      });
      // 坡屋顶：三角形，明显比墙窄一点，远看才是「屋顶」不是「楼」
      paint([[x - W * .008, base - bh],
             [x + bw / 2, base - bh - H * .035],
             [x + bw + W * .008, base - bh]], {
        wash: mixCol(col, PAL.ink, .3), washOp: 220, ink: PAL.ink, sw: .8,
        tex: .45, bleed: .14,
      });
      if (hash(i + 21) > .45) {
        const wx = x + bw * (.25 + hash(i + 31) * .4), wy = base - bh * .62;
        boilSeed('hwin' + i);
        paint(rectPts(wx, wy, W * .010, H * .015, .8), {
          wash: PAL.ochre, washOp: 220, fill: '#FFD98A', fillOp: 170,
          ink: null, tex: .3, bleed: .16,
        });
        glow(wx + W * .005, wy + H * .008, 22, '#FFC766', .3);
      }
    }
  };

  // ---------- 车站 ----------
  // 站台：一条带边缘高光的地面 + 瓷砖接缝（所有站台镜头共用同一比例）
  S.platform = function (o = {}) {
    const top = o.top ?? .70;
    boilSeed('platform');
    paint(rectPts(-px(.1), py(top), W * 1.2, H * (1 - top) + py(.05)), {
      wash: mixCol(PAL.indigo, PAL.night, .35), washOp: 250,
      fill: '#5A6486', fillOp: 110, ink: null, tex: .5, bleed: .2,
    });
    // 边缘高光（站台边那条亮线）
    paint(rectPts(-px(.1), py(top) - py(.004), W * 1.2, py(.012)), {
      wash: '#8C93AE', washOp: 210, ink: null, tex: .4, bleed: .12,
    });
    // 瓷砖接缝
    for (let i = 0; i < 8; i++) {
      boilSeed('tile' + i);
      paint(rectPts(px(.04) + i * px(.13), py(top) + py(.045), px(.08), py(.008), .8), {
        wash: '#7C86A4', washOp: 120, ink: null, tex: .4, bleed: .1,
      });
    }
  };

  // 铁轨：两条轨 + 枕木，往远处收（同一灭点）
  S.rails = function (o = {}) {
    const y = o.y ?? .885;
    boilSeed('rails');
    paint(rectPts(-px(.1), py(y), W * 1.2, py(.06)), {
      wash: mixCol(PAL.ink, PAL.indigo, .4), washOp: 220, ink: null, tex: .5, bleed: .15,
    });
    inkLine([[-px(.1), py(y + .015)], [W * 1.1, py(y + .01)]], 2.2, '#9AA3BE', 'ink', .3);
    inkLine([[-px(.1), py(y + .04)], [W * 1.1, py(y + .035)]], 2.2, '#9AA3BE', 'ink', .3);
    for (let i = 0; i < 13; i++) {
      const sx = i * W * .085 - W * .03;
      inkLine([[sx, py(y + .013)], [sx + W * .018, py(y + .039)]], 1.1, '#7C86A4', 'inkfine', .3);
    }
  };

  // 站房：远景一栋带窗的候车室（带屋顶挑檐）
  // 关键：屋顶要「坡」而不是平顶，否则一排方块看着像现代写字楼
  S.stationHouse = function (o = {}) {
    const x = o.x ?? .02, y = o.y ?? .50, w = o.w ?? .36, h = o.h ?? .20;
    const left = px(x), top = py(y), width = px(w), height = py(h);
    const roofH = height * (o.roof ?? .55);
    boilSeed('sthouse');
    // 墙体
    S.washRect(left, top, width, height, mixCol(PAL.night, PAL.indigo, .7), {
      op: 235, fill: PAL.indigo, fillOp: 120, sw: 1.2, tex: .5, bleed: .18,
    });
    // 坡屋顶：一个宽梯形盖在墙顶上（不是平的挑檐）
    paint([[left - width * .04, top],
           [left + width * .50, top - roofH],
           [left + width * 1.04, top],
           [left + width * .96, top + roofH * .12],
           [left + width * .04, top + roofH * .12]], {
      wash: mixCol(PAL.clay, PAL.ink, .55), washOp: 240,
      fill: PAL.clayDk, fillOp: 120, ink: PAL.ink, sw: 1.4, tex: .5, bleed: .16,
    });
    // 屋檐下的暖光（候车室亮着）
    paint(rectPts(left + width * .05, top + roofH * .18, width * .9, height * .10), {
      wash: PAL.ochre, washOp: 90, ink: null, tex: .4, bleed: .2,
    });
    // 候车室窗：小方窗，不排成整齐一排（避免办公楼感）
    const windows = o.windows ?? [[.10, .40], [.34, .46], [.62, .38], [.80, .50]];
    for (let i = 0; i < windows.length; i++) {
      const [fx, fy] = windows[i];
      boilSeed('shwin' + i);
      const wx = left + width * fx, wy = top + height * fy;
      paint(rectPts(wx, wy, width * .11, height * .22, 1), {
        wash: PAL.ochre, washOp: 215, fill: '#FFD98A', fillOp: 180,
        ink: PAL.ink, sw: .9, tex: .4, bleed: .2,
      });
      glow(wx + width * .055, wy + height * .11, 42, '#FFC766', .32);
    }
    // 墙根一条暗影，让房子落地
    paint(rectPts(left, top + height * .92, width, height * .10), {
      wash: mixCol(PAL.ink, PAL.indigo, .5), washOp: 150, ink: null, tex: .4, bleed: .18,
    });
  };

  // 站灯：一根杆 + 暖黄灯罩 + 地面光斑（flick 给 0.85~1.15 的呼吸）
  S.lamp = function (x = .18, o = {}) {
    const baseY = o.baseY ?? .70, topY = o.topY ?? .46, flick = o.flick ?? 1;
    boilSeed('lamp' + Math.round(x * 1000));
    inkLine([[px(x), py(baseY)], [px(x), py(topY)]], o.sw ?? 3, PAL.ink, 'ink', .3);
    inkLine([[px(x), py(topY)], [px(x + .02), py(topY - .02)]], 2.5, PAL.ink, 'ink', .3);
    const lx = px(x + .02), ly = py(topY - .015);
    glow(lx, ly, 120 * flick, '#FFC766', .55);
    glow(lx, ly, 60 * flick, '#FFE3A8', .7);
    paint(ellPts(lx, ly, 12, 10, 14, .5), {
      wash: PAL.ochre, washOp: 250, fill: '#FFE9B0', fillOp: 220,
      ink: PAL.ink, sw: 1, tex: .3, bleed: .15,
    });
    // 地面光斑
    paint(ellPts(lx, py(baseY + .02), px(.05), py(.014), 20, .6), {
      wash: PAL.ochre, washOp: 60, ink: null, tex: .4, bleed: .2,
    });
  };

  // 列车：p=0..1 从右往左开过；停车时 p 传 -1 表示静止在画面上
  S.train = function (p, o = {}) {
    const moving = p >= 0 && p <= 1;
    if (p >= 0 && (p <= 0 || p >= 1)) return;
    const tx = moving ? lerp(W * 1.1, -W * .55, p) : (o.x ?? .10) * W;
    const ty = o.y ?? .60, tw = o.w ?? .55, th = o.h ?? .14;
    boilSeed('train');
    // 车身
    paint(rectPts(tx, py(ty), px(tw), py(th), 2), {
      wash: mixCol(PAL.indigo, PAL.ink, .5), washOp: 240,
      fill: '#3A4470', fillOp: 150, ink: PAL.ink, sw: 1.2, tex: .5, bleed: .15,
    });
    // 车顶线
    inkLine([[tx, py(ty)], [tx + px(tw), py(ty)]], 2.4, PAL.ink, 'ink', .25);
    // 车厢窗（暖黄小方块 + 光晕）
    for (let i = 0; i < 6; i++) {
      boilSeed('tw' + i);
      const wx = tx + px(tw * .07) + i * px(tw * .155);
      paint(rectPts(wx, py(ty + .025), px(tw * .10), py(.06), 1), {
        wash: PAL.ochre, washOp: 225, fill: '#FFD98A', fillOp: 190,
        ink: PAL.ink, sw: .8, tex: .35, bleed: .2,
      });
      glow(wx + px(tw * .05), py(ty + .055), 40, '#FFC766', .4);
    }
    // 车窗下沿的一条暗带，让车身有厚度
    paint(rectPts(tx, py(ty + .10), px(tw), py(.03)), {
      wash: mixCol(PAL.indigo, PAL.ink, .7), washOp: 180, ink: null, tex: .4, bleed: .12,
    });
    return tx;
  };

  // ---------- 室内 / 车厢 ----------
  // 车窗框：一扇能看到外面夜色的窗（雨丝可选）
  S.window = function (o = {}) {
    const x = o.x ?? .22, y = o.y ?? .20, w = o.w ?? .56, h = o.h ?? .48;
    boilSeed('win');
    // 窗外：夜色 + 掠过的灯
    paint(rectPts(px(x), py(y), px(w), py(h), 1.5), {
      wash: mixCol(PAL.night, PAL.indigo, .3), washOp: 250, ink: null, tex: .4, bleed: .1,
    });
    if (o.outside !== false) {
      for (let i = 0; i < 5; i++) {
        boilSeed('pass' + i);
        const lx = px(x) + px(w) * hash(i + 5);
        paint(ellPts(lx, py(y + h * (.25 + hash(i + 9) * .4)), px(.006), py(.006), 10, .5), {
          wash: PAL.ochre, washOp: 200, ink: null, tex: .2, bleed: .1,
        });
      }
      // 窗外远处的城：让窗里有内容，不是一块纯蓝
      for (let i = 0; i < 4; i++) {
        boilSeed('owin' + i);
        const bx = px(x) + px(w) * (.06 + i * .24);
        const bw = px(w) * (.10 + hash(i + 17) * .06);
        const bh = px(h) * (.10 + hash(i + 23) * .10);
        paint(rectPts(bx, py(y + h * .70) - bh, bw, bh, 1), {
          wash: mixCol(PAL.indigo, PAL.night, .35), washOp: 230,
          fill: PAL.indigo, fillOp: 100, ink: null, tex: .5, bleed: .18,
        });
        if (hash(i + 29) > .5) {
          paint(rectPts(bx + bw * .3, py(y + h * .70) - bh * .6, bw * .22, bh * .22, .8), {
            wash: PAL.ochre, washOp: 210, fill: '#FFD98A', fillOp: 160,
            ink: null, tex: .3, bleed: .16,
          });
        }
      }
    }
    // 雨丝
    if (o.rain) {
      for (let i = 0; i < 22; i++) {
        boilSeed('rain' + i);
        const rx = px(x) + px(w) * hash(i + 2);
        const ry = py(y) + py(h) * hash(i + 13);
        inkLine([[rx, ry], [rx - px(.008), ry + py(.03)]], 1.4, '#9DB4C8', 'ink', .25);
      }
    }
    // 窗框
    const fr = o.frame ?? 1;
    paint(rectPts(px(x) - px(.012) * fr, py(y) - py(.012) * fr,
                  px(w) + px(.024) * fr, py(h) + py(.024) * fr), {
      wash: null, ink: PAL.ink, sw: 4.2 * fr, tex: 0, bleed: 0, fill: null,
    });
    inkLine([[px(x + w / 2), py(y)], [px(x + w / 2), py(y + h)]], 3.0 * fr, PAL.ink, 'ink', 0);
    inkLine([[px(x), py(y + h * .52)], [px(x + w), py(y + h * .52)]], 3.0 * fr, PAL.ink, 'ink', 0);
  };

  // 车厢内壁：上下两条暗带 + 座椅剪影 + 侧窗框
  S.carriageInterior = function (o = {}) {
    // 车顶与地板：两条暗带把画面框成「车厢内部」
    paint(rectPts(-px(.1), -py(.2), W * 1.2, H * .34), {
      wash: mixCol(PAL.night, PAL.ink, .55), washOp: 250, ink: null, tex: .4, bleed: .12,
    });
    paint(rectPts(-px(.1), py(.76), W * 1.2, H * .34), {
      wash: mixCol(PAL.indigo, PAL.ink, .5), washOp: 250, ink: null, tex: .45, bleed: .14,
    });
    // 车顶灯：一条暖光带，让车厢里不是全黑
    glow(px(.5), py(.10), px(.34), '#FFD98A', .30);
    // 座椅
    if (o.seats !== false) {
      for (let i = 0; i < 3; i++) {
        boilSeed('seat' + i);
        paint(rectPts(px(.04) + i * px(.33), py(.70), px(.17), py(.13), 1.6), {
          wash: mixCol(PAL.indigo, PAL.clay, .25), washOp: 230,
          fill: PAL.clayDk, fillOp: 90, ink: PAL.ink, sw: 1.1, tex: .45, bleed: .15,
        });
        // 椅背
        paint(rectPts(px(.04) + i * px(.33), py(.60), px(.17), py(.11), 1.4), {
          wash: mixCol(PAL.clayDk, PAL.ink, .25), washOp: 210, ink: PAL.ink, sw: 1, tex: .45, bleed: .14,
        });
      }
    }
  };

  // 车窗（车厢侧窗）：默认尺寸做成一扇窄窗，四边有车壁，不是整面墙
  S.carriageWindow = function (o = {}) {
    const x = o.x ?? .26, y = o.y ?? .18, w = o.w ?? .48, h = o.h ?? .44;
    boilSeed('carwin');
    // 窗外夜色
    paint(rectPts(px(x), py(y), px(w), py(h), 1.2), {
      wash: mixCol(PAL.night, PAL.indigo, .25), washOp: 255, ink: null, tex: .35, bleed: .08,
    });
    // 窗外掠过的城镇与灯（横向流动）
    for (let i = 0; i < 5; i++) {
      boilSeed('cw' + i);
      const bx = px(x) + px(w) * (.04 + i * .22);
      const bw = px(w) * (.10 + hash(i + 13) * .07);
      const bh = px(h) * (.08 + hash(i + 19) * .12);
      paint(rectPts(bx, py(y + h * .78) - bh, bw, bh, 1), {
        wash: mixCol(PAL.indigo, PAL.night, .3), washOp: 235,
        fill: PAL.indigo, fillOp: 110, ink: null, tex: .5, bleed: .16,
      });
      if (hash(i + 27) > .35) {
        paint(rectPts(bx + bw * .3, py(y + h * .78) - bh * .62, bw * .24, bh * .24, .8), {
          wash: PAL.ochre, washOp: 215, fill: '#FFD98A', fillOp: 170,
          ink: null, tex: .3, bleed: .16,
        });
      }
    }
    // 雨丝
    if (o.rain) {
      for (let i = 0; i < 18; i++) {
        boilSeed('crain' + i);
        const rx = px(x) + px(w) * hash(i + 2);
        const ry = py(y) + py(h) * hash(i + 11);
        inkLine([[rx, ry], [rx - px(.006), ry + py(.026)]], 1.3, '#AFC6D8', 'ink', .25);
      }
    }
    // 窗框：粗金属框 + 圆角
    const fr = o.frame ?? 1;
    paint(rectPts(px(x) - px(.012) * fr, py(y) - py(.012) * fr,
                  px(w) + px(.024) * fr, py(h) + px(.024) * fr), {
      wash: null, ink: PAL.ink, sw: 4.5 * fr, tex: 0, bleed: 0, fill: null,
    });
    // 玻璃反光：一道斜高光
    paint([[px(x) + px(w) * .08, py(y + h * .92)],
           [px(x) + px(w) * .34, py(y + h * .06)],
           [px(x) + px(w) * .46, py(y + h * .06)],
           [px(x) + px(w) * .20, py(y + h * .92)]], {
      wash: '#BFD8E8', washOp: 46, ink: null, tex: .2, bleed: .3,
    });
  };

  // 电视屏：老式 CRT，屏里可放内容（由调用方画在 screenArea 里）
  S.tvScreen = function (o = {}) {
    const x = o.x ?? .30, y = o.y ?? .22, w = o.w ?? .40, h = o.h ?? .40;
    boilSeed('tv');
    // 机身
    paint(rectPts(px(x) - px(.03), py(y) - py(.03), px(w) + px(.06), py(h) + py(.06), 2.2), {
      wash: mixCol(PAL.ink, PAL.indigo, .3), washOp: 245,
      fill: '#2A3040', fillOp: 160, ink: PAL.ink, sw: 1.6, tex: .4, bleed: .14,
    });
    // 屏幕底光
    paint(rectPts(px(x), py(y), px(w), py(h), 1.2), {
      wash: '#4E6E8A', washOp: 240, ink: PAL.ink, sw: 1.2, tex: .3, bleed: .1,
    });
    glow(px(x + w / 2), py(y + h / 2), px(w) * .55, '#9FD3E8', .22);
    // 扫描线
    for (let i = 0; i < 7; i++) {
      boilSeed('scan' + i);
      inkLine([[px(x), py(y + h * (i / 7))], [px(x + w), py(y + h * (i / 7))]],
              1.1, '#8FB8CE', 'inkfine', 0);
    }
    return { x: px(x), y: py(y), w: px(w), h: py(h) };
  };

  // ---------- 角色 ----------
  // 角色站位：left/center/right/duo，返回 {x, y, u}（全片统一的构图比例）
  S.spot = function (where = 'center', o = {}) {
    const y = py(o.y ?? .80);
    const u = H * (o.u ?? .028);
    const map = {
      left: [.30, u], center: [.50, u], right: [.70, u],
      duo: [.38, u * .96], duo2: [.64, u * .96],
      trio: [.26, u * .92], trio2: [.50, u * .92], trio3: [.74, u * .92],
    };
    const [xr, size] = map[where] || map.center;
    return { x: px(xr), y, u: size };
  };

  // 画一个角色（自动 boilSeed，避免两个角色互相干扰）
  S.figure = function (name, where = 'center', o = {}) {
    // castByName 由 generated.js 提供；scenery.js 先加载，所以只能在调用时取
    const lookup = (typeof window.castByName === 'function') ? window.castByName
                 : (typeof castByName === 'function' ? castByName : null);
    const c = lookup ? lookup(name) : null;
    if (!c) return null;
    const at = S.spot(where, o);
    boilSeed('fig' + (o.seed || name) + where);
    const mood = (o.feel && typeof feel === 'function') ? feel(o.feel, o.t ?? 0) : {};
    castFigure(c, at.x + (o.dx || 0) * at.u, at.y + (o.dy || 0) * at.u, at.u, {
      ...mood, ...(o.opts || {}),
    });
    return at;
  };

  // 角色影子（站台上角色脚下的椭圆）
  S.figureShadow = function (at, o = {}) {
    if (!at) return;
    boilSeed('figshadow');
    paint(ellPts(at.x, at.y + at.u * .15, at.u * 3.2, at.u * .9, 20, .6), {
      wash: PAL.ink, washOp: 70, ink: null, tex: .3, bleed: .2,
    });
  };

  // ---------- 母题道具 ----------
  // 小白花：发间/掌心/空中三种状态
  S.flower = function (x, y, r = 16, o = {}) {
    boilSeed('flower' + (o.seed || ''));
    const petals = o.petals ?? 5;
    for (let i = 0; i < petals; i++) {
      const a = (i / petals) * Math.PI * 2 + (o.rot ?? 0);
      paint(ellPts(x + Math.cos(a) * r * .62, y + Math.sin(a) * r * .62, r * .52, r * .44, 14, .5), {
        wash: PAL.cream, washOp: o.op ?? 250, fill: '#FFFFFF', fillOp: 180,
        ink: PAL.ink, sw: .9, tex: .3, bleed: .12,
      });
    }
    paint(ellPts(x, y, r * .38, r * .38, 14, .4), {
      wash: PAL.ochre, washOp: 250, fill: '#F2C46B', fillOp: 200,
      ink: PAL.ink, sw: .8, tex: .3, bleed: .1,
    });
    if (o.glow) glow(x, y, r * 3, '#FFF6D8', o.glow);
  };

  // 飘落的花瓣（p=0..1 从上到下）
  S.fallingPetal = function (p, x0 = .5, o = {}) {
    if (p <= 0 || p >= 1) return;
    const y = py(.10) + (py(.80) - py(.10)) * p;
    const x = px(x0) + Math.sin(p * Math.PI * 2.4) * px(.06);
    boilSeed('petal');
    paint(ellPts(x, y, px(.006), px(.004), 12, .6, p * 3), {
      wash: PAL.cream, washOp: 240, fill: '#FFFFFF', fillOp: 160,
      ink: PAL.ink, sw: .7, tex: .3, bleed: .14,
    });
  };

  // ---------- 天气 / 氛围 ----------
  S.rain = function (o = {}) {
    const n = o.count ?? 40, k = o.scale ?? 1;
    for (let i = 0; i < n; i++) {
      boilSeed('rain' + i);
      const rx = hash(i * 5 + 1) * W;
      const ry = (hash(i * 3 + 7) * H + (o.t || 0) * 900) % (H * 1.1) - H * .05;
      inkLine([[rx, ry], [rx - px(.01) * k, ry + py(.035) * k]], 1.3 * k, '#9DB4C8', 'ink', .25);
    }
  };

  S.petals = function (o = {}) {
    for (let i = 0; i < (o.count ?? 12); i++) {
      const p = ((o.t || 0) * .25 + hash(i + 3)) % 1;
      S.fallingPetal(p, .1 + hash(i + 11) * .8, {});
    }
  };

  // ---------- 镜头运动 ----------
  // 推：从 z0 推到 z1（p=0..1），中心可选
  S.push = function (p, o = {}) {
    const z0 = o.z0 ?? 1.0, z1 = o.z1 ?? 1.12;
    camBegin(px(o.cx ?? .5), py(o.cy ?? .52), lerp(z0, z1, ease(p)), o.rot ?? 0);
  };
  // 横移：从 x0 移到 x1（比例坐标）
  S.pan = function (p, o = {}) {
    const x0 = o.x0 ?? .47, x1 = o.x1 ?? .53;
    camBegin(px(lerp(x0, x1, ease(p))), py(o.cy ?? .52), o.z ?? 1.04, o.rot ?? 0);
  };
  // 摇：从 y0 摇到 y1（上摇/下摇）
  S.tilt = function (p, o = {}) {
    const y0 = o.y0 ?? .30, y1 = o.y1 ?? .55;
    camBegin(px(o.cx ?? .5), py(lerp(y0, y1, ease(p))), o.z ?? 1.05, o.rot ?? 0);
  };
  S.end = function () { camEnd(); };

  // 转场：擦除（0..1）
  S.wipe = function (p, cols) { brushWipe(clamp01(p), cols); };
})();
"""

__all__ = ["SCENERY_JS"]
