"""场景作者：按 STORYBOARD.md 让 LLM 为每个镜头写 p5 场景代码（Phase 2）。

painted-animation 的效果来自「每个镜头都是一段手写场景代码」：用模板的
``paint()`` / ``inkLine()`` / ``clawd()`` / ``camBegin()`` 画水彩画面，而不是
关键词背景。本模块把这一步做成可自动跑的管线：

1. 分镜按 3 句一组切开，每组让 DeepSeek 写 3 个镜头函数
   （``window.__SCENE_SHOTS["s0"]`` 这种），一次输出不会太长被截断。
2. 每个片段都校验：``node --check`` 语法、禁用 API（Math.random / text / document /
   fetch…）、必须铺背景、主角必须走 ``castFigure``。不通过带错误重试一次；
   仍失败就换一张「保底水彩镜头」，不让整条片卡死。
3. 拼成 ``src/scenes/generated.js``：角色卡 + 镜头函数 + ``shots([...])`` + 字幕 overlay。

字幕不交给模型画（p5 的 WEBGL 画布上 ``text()`` 在无头 Chrome 不可靠），
由本模块在文件末尾统一挂 ``window.overlayHook``。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

#: 单次输出上限
MAX_CHUNK_BYTES = 45000

#: 每次让模型写几个镜头（一句一个镜头）
ROWS_PER_CALL = 3

#: 禁止出现在生成代码里的东西（会让渲染不确定/能被滥用）
_FORBIDDEN = (
    ("Math.random", "不要用 Math.random；随机数用 hash(i) / boilSeed('key')"),
    ("document.", "不要碰 document / DOM"),
    ("window.location", "不要碰 window.location"),
    ("fetch(", "不要发网络请求"),
    ("require(", "运行环境没有 require"),
    ("import ", "不要写 ES import（文件直接用 <script> 加载）"),
    ("localStorage", "不要碰 localStorage"),
    ("console.", "不要留 console 调试输出"),
)

#: 匹配 p5 的 text( 调用（字幕走 overlayHook，模型不许画字）
_TEXT_CALL = re.compile(r"(?<![\w.])text\s*\(")

API_DOC = r"""
## 运行环境
- 一个 1920×1080（W×H）的 p5.js WEBGL 画布，坐标原点在左上角。
- 全局已有：W H T DUR PAL 以及下面这些函数。
- 镜头函数签名 `(t, lt, dur)`：t = 全片时间，lt = 本镜已过秒数，dur = 本镜长度。
  必须画满整幅（含背景），并且是 t 的纯函数：同一 t 必须画出同一帧，不能跨帧存状态。

## 颜色 / 常量
PAL = { paper:'#F3EBDC', ink:'#2B2233', clay:'#D97757', clayDk:'#A84D33', clayLt:'#F2A283',
        night:'#1F2550', indigo:'#2F3C7A', rose:'#E27A92', ochre:'#E8AA38', sap:'#6E9F58',
        teal:'#3A9C98', violet:'#7B5CA8', cream:'#FFF5E2', sky:'#8EC3E6' }
mixCol(a, b, k)   // 两个颜色按 k 混合
clamp(x, a=0, b=1) / lerp(a,b,x) / ease(x) / easeOut(x) / backOut(x)
seg(t,a,b)        // t 在 [a,b] 里的进度 0..1
frac(x) / hash(i) // hash 返回 0..1 的确定随机数（随机就用它）
jit(a)            // 抖动 ±a（手绘感；必须配合 boilSeed）
boilSeed('名字')  // 每个独立元素画之前调用，让线稿按 12fps 呼吸而不乱抖

## 画形状
rectPts(x,y,w,h,j) / ellPts(cx,cy,rx,ry,n=28,j,rot) / rrPts(x,y,w,h,r,j) / starPts(cx,cy,r,inner,n,rot)
这些返回点集；用 paint(点集, 选项) 画：
paint(pts, {
  wash:'#RRGGBB', washOp:255,     // 水彩底色
  fill:'#RRGGBB', fillOp:170,     // 内部填充
  bleed:.1, tex:.4, border:.35,   // 颜料扩散 / 纸纹 / 边缘
  ink:PAL.ink, sw:1,              // 墨线描边（null = 不描边）
  curv:.5
})
inkLine([[x,y],[x,y],...], sw=1, col=PAL.ink, 'ink'|'inkfine', curv=.5)  // 墨线
glow(x, y, r, '#FFC766', a=1)  // 发光（星星/灯/魔法；唯一不是颜料的笔触）
flash(k, '#FFFDF6')  // 全屏闪白，k 0..1
iris(cx, cy, r, PAL.ink)  // 圆形遮罩/开场收尾

## 角色（必须用角色卡，不要自己画人）——支持同框多角色
castPick('female'|'male')      // 兜底取一个角色卡
castByName('角色名')            // 按分镜里写的名字取角色卡（优先用它；取不到就 castPick 兜底）
castByKey('c0')                // 按 key 取
castFigure(c, x, y, u, { ...clawd 参数 })  // 在 (x,y) 地面点画一个角色；同一镜可调用多次画多人
  常用参数：{ view:'front'|'q'|'side', flip:true, walk:相位, aL:0..1, aR:0..1,
             mouth:'smile', eyes:'happy', blush:.4, emote:'heart', emoteK:1 }
  动作：jump(t,t0,t1,h) / take(t,t0) / stroll(t,t0,t1,x0,x1,u) 返回可直接展开的参数
  表情：feel('happy'|'sad'|'surprised', t) / emotions(t, keys)
  不要给角色换颜色（配色就是角色卡）。
  尺寸：u 取 H*0.026~H*0.032（角色高度约画面的 1/4~1/3），放在画面下三分之一；
  两个角色同框时左右错开（例如 x=W*0.36 / W*0.64），不要叠在一起；
  分镜 row 里写了哪些角色（cast 字段），这一镜就必须把每个角色各画一次。

## 场景图元库 SCENERY（**优先用它，不要自己画站台/铁轨/列车**）
已经装好一套固定部件，全片共用同一套比例和笔触。直接调用，不要重写：
  SCENERY.sky('night'|'dusk'|'day'|'indoor', {horizonOp})
  SCENERY.moon(x=.78, y=.16, r=62, {glow,seed})       // 含月海斑纹
  SCENERY.stars(t, {count:28, scale:1})               // 会自己闪烁
  SCENERY.meteor(p, ax,ay,bx,by, {sw,col,r})          // 流星 p=0..1
  SCENERY.ridge({y:.58, amp:.06, col, op, fillOp, seed})   // 远山脊
  SCENERY.town({y:.62, col, houses:7})                // 城镇剪影+暖窗
  SCENERY.platform({top:.70})                          // 站台地面+边缘高光+瓷砖
  SCENERY.rails({y:.885})                              // 铁轨+枕木
  SCENERY.stationHouse({x:.02,y:.50,w:.36,h:.20})      // 站房+挑檐+候车窗
  SCENERY.lamp(x=.18, {baseY:.70, topY:.46, flick:1})  // 站灯+光斑
  SCENERY.train(p, {y:.60,w:.55,h:.14})                // p=0..1 开过；p=-1 静止(给 {x})
  SCENERY.window({x,y,w,h, rain:true, outside:true, frame:1})  // 车窗（含雨丝/窗外灯）
  SCENERY.carriageInterior({seats:true})               // 车厢内壁+座椅
  SCENERY.tvScreen({x:.30,y:.22,w:.40,h:.40})          // CRT 电视，返回屏幕区 {x,y,w,h}
  SCENERY.spot('left'|'center'|'right'|'duo'|'duo2'|'trio'|'trio2'|'trio3')  // 站位→{x,y,u}
  SCENERY.figure('角色名', 'center', {feel:'happy', t, opts:{view:'q'}, dy, dx})  // 画角色
  SCENERY.figureShadow(at)                             // 角色脚下影子
  SCENERY.flower(x, y, r=16, {petals:5, glow, seed})   // 小白花（母题道具）
  SCENERY.fallingPetal(p, x0=.5)                       // 飘落花瓣 p=0..1
  SCENERY.rain({count:40, scale:1, t})                 // 雨丝
  SCENERY.petals({count:12, t})                        // 飘花瓣
  SCENERY.push(p, {z0,z1,cx,cy}) / SCENERY.pan(p,{x0,x1,cy,z}) / SCENERY.tilt(p,{y0,y1,cx,z})
  SCENERY.end()                                        // 对应 camEnd()
  SCENERY.wipe(p, cols)                                // 水彩擦除转场
  SCENERY.washRect(x,y,w,h,col,{op,fill,fillOp,ink,sw,tex,bleed,j})

**重要**：同一支片子里，站台/铁轨/站房/月亮/星空必须用上面这些函数画。
自己画矩形拼站台会导致镜头之间对不上（比例、颜色、灭点各不相同），
用户看到的就是「像色块拼贴、连不起来」。只有在图元库里确实没有的
特殊物件（电视里的鱼、某个专属道具）才自己画。

## 背景锁定（整片同一个世界）
- 全片共享背景：按 spec 里的 background_lock（set/invariant）画同一套远景、地面、天色；
  每个镜头只换机位、角色调度和前景，不要每镜换一个世界。
- 背景元素用同一个绘制方式（同一套配色/纹理），时段变化只改光和色温。
- **连贯性**：镜头之间用同样的 SCENERY 部件 + 同样的参数范围（例如 platform 的 top
  一律 .70，rails 的 y 一律 .885），只改机位和角色位置。

## 镜头 / 转场
camBegin(cx, cy, zoom, rot) ... camEnd()  // 推拉摇移：在镜头里画，坐标仍用 1920×1080
brushWipe(p)  // 水彩擦除转场：p 0→.5 盖上、.5→1 擦开
转场写法：A 镜结尾 lt > dur-0.35 时 brushWipe((lt-(dur-0.35))/0.7)；B 镜开头 lt < 0.35 时 brushWipe(.5+lt/0.7)

## 硬规则
- 不许画文字（没有 text()）；字幕由外面统一画。
- 不许 Math.random / document / fetch / import / require / console。
- 每个独立元素前 boilSeed('稳定名字')；随机数一律 hash(i)。
- 每个镜头先铺满背景（paint(rectPts(-200,-200,W+400,H+400), {wash:..., ink:null})），再画中景、角色、前景。
- 每个镜头控制在 ~35 行、~45 次 paint/ink 调用以内（性能）。
- 所有变量必须先声明（const/let）；不要用没定义过的 p/q/k 之类。
- 只输出 JS 代码本体，不要 markdown 围栏、不要解释、不要注释。
"""

SYSTEM = (
    "你是 painted-animation 项目里的 p5.js 场景工程师，用 p5.brush 画水彩手绘动画。"
    "你写的每个镜头都是时间的纯函数，必须能在无头 Chrome 里逐帧渲染。"
)

_CODE_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def _llm(messages: list[dict], *, timeout: int = 180, max_tokens: int = 4200) -> str:
    """调一次 DeepSeek（同步）；测试里可以 monkeypatch 这个函数。"""
    from core.config import get_settings
    from openai import OpenAI

    settings = get_settings()
    key = str(settings.deepseek_api_key or "").strip()
    if not key:
        raise RuntimeError("没有配置 DeepSeek Key，无法生成场景代码")
    client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=timeout)
    response = client.chat.completions.create(
        model=settings.deepseek_model,
        messages=messages,
        max_tokens=max_tokens,
        temperature=0.55,
    )
    return response.choices[0].message.content or ""


def _clean(raw: str) -> str:
    code = str(raw or "").strip()
    if code.startswith("```"):
        code = _CODE_FENCE.sub("", code).strip()
    start = code.find("(function")
    if start > 0:
        code = code[start:]
    return code.strip()


def _row_payload(index: int, row: dict) -> dict:
    cast_names = row.get("cast") or []
    return {
        "key": f"s{index}",
        "t0": round(float(row.get("t0") or 0), 2),
        "t1": round(float(row.get("t1") or 0), 2),
        "lyric": str(row.get("lyric") or ""),
        "beat": str(row.get("beat") or ""),
        "set": str(row.get("set") or row.get("place") or ""),
        "cast": [str(name) for name in cast_names],
        "blocking": str(row.get("blocking") or ""),
        "event": str(row.get("event") or row.get("action") or ""),
        "camera": str(row.get("camera") or ""),
        "fx": str(row.get("fx") or ""),
    }


def _cast_payload(cast: list[dict]) -> list[dict]:
    return [
        {
            "name": item.get("name"),
            "role": item.get("role"),
            "gender": item.get("gender") or "",
            "colors": item.get("look") or {},
            "flower": bool(item.get("flower")),
            "prop": item.get("prop") or "",
        }
        for item in cast or []
    ]


def _batch_prompt(
    board: dict, cast: list[dict], rows: list[tuple[int, dict]], note: str,
) -> list[dict]:
    spec = board.get("spec") if isinstance(board.get("spec"), dict) else {}
    lock = spec.get("background_lock") or board.get("background_lock") or {}
    lead = (cast[0].get("name") if cast else "") or "主角"
    total = float(board.get("duration") or rows[-1][1].get("t1") or 12)
    payload = [_row_payload(index, row) for index, row in rows]
    keys = [item["key"] for item in payload]
    lines = "\n".join(
        f'  window.__SCENE_SHOTS["{item["key"]}"] = function (t, lt, dur) {{ ... }};'
        for item in payload
    )
    user = (
        f"{API_DOC}\n\n## 这支 MV\n"
        f"- 片长：{total:.2f}s；主角：{lead}（castByName + castFigure）\n"
        f"- 背景锁定：{json.dumps(lock, ensure_ascii=False)}\n"
        f"- 角色卡：{json.dumps(_cast_payload(cast), ensure_ascii=False)}\n"
        f"- 这几句的分镜（一句一个镜头，时间就是绝对秒数）："
        f"{json.dumps(payload, ensure_ascii=False)}\n\n"
        f"## 这次要写的镜头（{len(payload)} 个，key 固定）\n"
        "只输出下面这种结构，每个 key 一个镜头函数：\n"
        "(function(){\n"
        "  // 可以在这里放这一组镜头共用的小辅助函数\n"
        "  window.__SCENE_SHOTS = window.__SCENE_SHOTS || {};\n"
        f"{lines}\n"
        "})();\n"
        "要求：**先用 SCENERY 部件铺同一个世界**（SCENERY.sky / ridge / platform / rails / "
        "stationHouse / lamp 按背景锁定选），再画角色和前景；"
        "row 的 cast 里有几个人就用 SCENERY.figure 画几个人（左右错开，位置用 "
        "SCENERY.spot('duo')/('duo2')）；"
        "row 的 fx 写了特效（闪白/擦除/发光等）就在该镜里表现出来；"
        "镜头之间用 SCENERY.wipe 或 brushWipe 转场；不要写字幕；不要贴 emoji 或飘心，除非分镜写了。\n"
        "**连贯性硬要求**：站台/铁轨/站房/月亮/星空一律走 SCENERY，"
        "参数取同一个小范围（platform.top 固定 .70、rails.y 固定 .885、"
        "月亮位置固定 .78/.16），这样 12 个镜头才是同一个世界。"
        "不要自己用 rectPts 拼站台或铁轨——那样每个镜头都不一样，观众会觉得画面在跳。"
    )
    if note:
        user += f"\n这一版要满足的修改：{note[:500]}\n"
    user += "\n只输出上面的代码本体。"
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]


def _expected_cast_counts(rows: list[tuple[int, dict]]) -> dict[str, int]:
    return {
        f"s{index}": len([name for name in (row.get("cast") or []) if str(name).strip()])
        for index, row in rows
    }


def _cast_count_in_shot(code: str, key: str, next_key: str | None) -> int:
    start = code.find(f'__SCENE_SHOTS["{key}"]')
    if start < 0:
        start = code.find(f"__SCENE_SHOTS['{key}']")
    if start < 0:
        return 0
    end = len(code)
    if next_key:
        for marker in (f'__SCENE_SHOTS["{next_key}"]', f"__SCENE_SHOTS['{next_key}']"):
            found = code.find(marker, start + 1)
            if found > 0:
                end = min(end, found)
    return code[start:end].count("castFigure")


def _validate_chunk(code: str, cast: list[dict], keys: list[str],
                    rows: list[tuple[int, dict]] | None = None) -> list[str]:
    problems: list[str] = []
    if len(code.encode("utf-8")) > MAX_CHUNK_BYTES:
        problems.append("输出太长（>45KB）")
    for token, hint in _FORBIDDEN:
        if token in code:
            problems.append(hint)
    if _TEXT_CALL.search(code):
        problems.append("不要在场景里画文字（text() 在无头 Chrome 不可靠）")
    for key in keys:
        if not re.search(r'__SCENE_SHOTS\s*\[\s*["\']' + re.escape(key) + r'["\']\s*\]', code):
            problems.append(f"缺少镜头 {key}（要按格式注册 window.__SCENE_SHOTS[\"{key}\"]）")
    if not re.search(r"rectPts\(-?\d", code):
        problems.append("镜头要先铺满背景（用 paint(rectPts(...))）")
    unknown = _undeclared(code)
    if unknown:
        problems.append("用了没声明过的变量：" + "、".join(unknown) + "（先 const/let 声明）")
    if rows:
        expected = _expected_cast_counts(rows)
        ordered = [f"s{index}" for index, _row in rows]
        for position, key in enumerate(ordered):
            need = expected.get(key, 0)
            if need <= 0:
                continue
            next_key = ordered[position + 1] if position + 1 < len(ordered) else None
            got = _cast_count_in_shot(code, key, next_key)
            if got < need:
                problems.append(
                    f"镜头 {key} 要画 {need} 个角色（分镜 cast 写了），"
                    f"实际只出现 {got} 次 castFigure")

    node = shutil.which("node")
    if node:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "chunk.js"
            path.write_text(code, encoding="utf-8")
            completed = subprocess.run(
                [node, "--check", str(path)],
                capture_output=True, text=True, timeout=60,
            )
            if completed.returncode != 0:
                tail = (completed.stderr or completed.stdout or "").strip()[-400:]
                problems.append(f"JS 语法错误：{tail}")
    return problems


#: 允许直接用的全局名（模板/浏览器/p5 提供）
_GLOBALS = set("""
W H T DUR PAL STYLE PIXEL CAM
clamp lerp ease easeOut backOut seg frac hash jit boilSeed random randomSeed
rectPts ellPts rrPts starPts paint paintAt inkLine glow flash iris camBegin camEnd toScreen
brushWipe shots drawWorld letter sfx through ribbon centred mixCol
castPick castFigure castByName castByKey castAll clawd jump take stroll feel emotions turn spinView
// 下面这几个是 scene_author 自己注入到 generated.js 顶部的全局
// （见 author() 里的 payload 拼装），场景代码当然可以直接用。
// 以前白名单漏了它们，导致每次写 SCENERY.xxx / CAST[i] 都被判
// 「用了没声明过的变量」-> 校验必失败 -> 重试 -> 退回保底镜头，
// 一次生成白花好几分钟。这是最贵的一个 bug。
SCENERY CAST LINES CAPTION_SWAP
Math PI TWO_PI abs sin cos tan asin acos atan atan2 sqrt pow exp log min max floor ceil round sign
Object Array JSON Number String Boolean Date Error Set Map isNaN isFinite parseInt parseFloat
Infinity NaN true false null undefined this window document console
const let var function return if else for while do break continue new typeof in of
function prototype
push pop translate rotate scale fill noFill stroke noStroke strokeWeight
rect ellipse line triangle bezier background color red green blue alpha frameCount
width height deltaTime millis map dist sin cos atan2
window
""".split())

_IDENT = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_DECL = re.compile(r"(?:const|let|var|function)\s+([A-Za-z_$][A-Za-z0-9_$]*)")
_PARAMS = re.compile(r"function\s*[A-Za-z_$]*\s*\(([^)]*)\)")
_ARROW = re.compile(r"\(([^)]*)\)\s*=>")


def _declared(code: str) -> set[str]:
    names: set[str] = set()
    names.update(_DECL.findall(code))
    # 解构：const [a, b] = ... / const {a, b} = ...
    for match in re.finditer(r"(?:const|let|var)\s*[\[\{]([^\]\}]*)[\]\}]", code):
        for part in match.group(1).split(","):
            name = part.split(":")[-1].split("=")[0].strip()
            if _IDENT.fullmatch(name or ""):
                names.add(name)
    for group in _PARAMS.findall(code) + _ARROW.findall(code):
        names.update(part.strip().split("=")[0].strip() for part in group.split(",") if part.strip())
    # for (let i = 0; ...) / for (const x of y)
    for match in re.finditer(r"for\s*\(\s*(?:const|let|var)\s+([^;)]+)", code):
        for part in match.group(1).split(","):
            name = part.split("=")[0].strip()
            if _IDENT.fullmatch(name or ""):
                names.add(name)
    # catch (e)
    for match in re.finditer(r"catch\s*\(\s*([A-Za-z_$][A-Za-z0-9_$]*)", code):
        names.add(match.group(1))
    # 单参数箭头：x => x * 2
    for match in re.finditer(r"(?<![\w$.])([A-Za-z_$][A-Za-z0-9_$]*)\s*=>", code):
        names.add(match.group(1))
    return names


def _undeclared(code: str) -> list[str]:
    """粗略找“用了但没声明、也不在白名单”的变量名（模型常犯）。"""
    declared = _declared(code)
    body = re.sub(r"//[^\n]*", "", code)
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)
    body = re.sub(r"'(?:\\.|[^'\\])*'", "''", body)
    body = re.sub(r'"(?:\\.|[^"\\])*"', '""', body)
    suspects: list[str] = []
    for match in re.finditer(r"(?<![.\w$])([A-Za-z_$][A-Za-z0-9_$]*)", body):
        name = match.group(1)
        if name in declared or name in _GLOBALS:
            continue
        # 属性名 / 对象键：x: 形式
        rest = body[match.end():match.end() + 2]
        if rest.startswith(":"):
            continue
        if name not in suspects:
            suspects.append(name)
    return suspects[:6]


def _runtime_check(project: Path, t0: float) -> tuple[bool, str]:
    """真渲一帧看有没有 ReferenceError/TypeError（node --check 查不出这类）。"""
    project = Path(project).resolve()
    node = shutil.which("node")
    if not node or not (project / "node_modules").exists():
        return True, ""
    try:
        from . import engine as animation_engine

        chrome = animation_engine._find_chrome()
        env = animation_engine._job_env(Path(project))
    except Exception:  # noqa: BLE001 - 拿不到引擎环境就跳过（不影响出片）
        return True, ""
    cmd = [node, "render.mjs", f"--sheet={max(0.0, float(t0)):.2f}",
           "--cols=1", "--w=320", "--out=out/check/_author_check.jpg"]
    if chrome:
        cmd.append(f"--chrome={chrome}")
    try:
        completed = subprocess.run(
            cmd, cwd=str(project), capture_output=True, text=True,
            timeout=240, env=env, encoding="utf-8", errors="replace",
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"试渲失败：{exc}"
    blob = (completed.stdout or "") + "\n" + (completed.stderr or "")
    bad = ("page error" in blob.lower() or "ReferenceError" in blob
           or "TypeError" in blob or "SyntaxError" in blob)
    if completed.returncode != 0 or bad:
        return False, blob.strip()[-400:]
    return True, ""


_FALLBACK_JS = """(function(){
  window.__SCENE_SHOTS = window.__SCENE_SHOTS || {};
  window.__SCENE_SHOTS["__KEY__"] = function (t, lt, dur) {
    boilSeed('fallback-bg');
    paint(rectPts(-200, -200, W + 400, H + 400), { wash: mixCol(PAL.night, PAL.indigo, .28), ink: null });
    paint(ellPts(W * .5, H * 1.02, W * .85, H * .5, 32, 12), { fill: PAL.indigo, fillOp: 120, bleed: .25, tex: .6, ink: null });
    paint(ellPts(W * .22, H * .24, 90, 90, 24, 2), { wash: PAL.cream, fill: PAL.ochre, fillOp: 40, ink: PAL.ink, sw: .8 });
    for (let i = 0; i < 26; i++) {
      boilSeed('fb-star' + i);
      paint(starPts(hash(i) * W, hash(i + 40) * H * .55, 2 + 4 * hash(i + 90), .35, 4), { wash: PAL.cream, ink: null });
    }
    const c = castPick('female');
    if (c) castFigure(c, W * .5, H * .84, H * .042, { view: 'front', aR: .3, mouth: 'smile', eyes: 'closed' });
  };
})();"""


_SUBTITLE_JS = r"""
// ---------- 字幕：统一画在 composite 的 overlayHook（清晰层） ----------
(function () {
  const FONT = 'Microsoft YaHei, SimHei, PingFang SC, Noto Sans SC, sans-serif';
  window.overlayHook = function (ctx, t) {
    let line = null;
    for (const item of LINES) if (t >= item[0] && t < item[1]) line = item;
    if (!line || !line[2]) return;
    const text = String(line[2]);
    const size = Math.round(H * 0.042);
    ctx.save();
    ctx.fillStyle = 'rgba(8, 12, 17, 0.86)';
    ctx.fillRect(0, H * 0.875, W, H * 0.085);
    ctx.font = 'bold ' + size + 'px "Kaiti SC", "KaiTi", "STKaiti", ' + FONT;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillStyle = '#f2e7d3';
    if (CAPTION_SWAP && text.indexOf('经理') >= 0) {
      drawSwap(ctx, text, size, t, line);
    } else {
      ctx.fillText(text, W / 2, H * 0.917);
    }
    ctx.restore();
  };
})();
"""

_SUBTITLE_SWAP_JS = r"""
// 「经理」划掉改成「锦鲤」：只在唱到这句时启用
function drawSwap(ctx, text, size, t, line) {
  const cy = H * 0.917;
  const from = '经理', to = '锦鲤';
  const k = clamp((t - line[0]) / Math.max(0.6, (line[1] - line[0]) * 0.6));
  ctx.fillText(text.replace(from, '        '), W / 2, cy);
  const x = W / 2 - size * 0.5 * from.length;
  ctx.fillText(from, x, cy);
  ctx.strokeStyle = '#cf6a60';
  ctx.lineWidth = Math.max(3, size * 0.10);
  ctx.beginPath();
  ctx.moveTo(x - size * 0.05 * from.length * 0.5, cy);
  ctx.lineTo(x - size * 0.05 * from.length * 0.5 + size * from.length * Math.min(1, k * 2), cy);
  ctx.stroke();
  if (k > 0.45) {
    ctx.globalAlpha = Math.min(1, (k - 0.45) * 2);
    ctx.fillStyle = '#e8b0a6';
    ctx.fillText(to, W / 2 + size * 0.55, cy);
    ctx.globalAlpha = 1;
  }
}
"""


_STUDIO_DEMO = re.compile(r'<script\s+src="src/scenes/demo\.js"\s*>\s*</script>')
_STUDIO_GEN = '<script src="src/scenes/generated.js"></script>'
#: 图元库要在场景代码之前加载（场景代码调用 SCENERY.*）
_STUDIO_SCENERY = '<script src="src/scenery.js"></script>'


def install_scenery(project: Path) -> bool:
    """把固定场景图元库装进项目（幂等）。

    没有这层图元，LLM 每个镜头都要从零手写站台/铁轨/列车，同一条片子里
    各镜头的比例和配色对不上——这是「镜头之间连不起来」的直接原因。
    """
    from skills.work.animation import scenery

    project = Path(project)
    target = project / "src" / "scenery.js"
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(scenery.SCENERY_JS, encoding="utf-8")
    except OSError:
        logger.exception("图元库写入失败")
        return False

    studio = project / "studio.html"
    if not studio.exists():
        return True
    try:
        html = studio.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return True
    if "src/scenery.js" in html:
        return True
    # 插在 core.js/clawd.js 之后、场景代码之前
    for anchor in ('<script src="src/clawd.js"></script>',
                   '<script src="src/core.js"></script>'):
        if anchor in html:
            html = html.replace(anchor, anchor + "\n" + _STUDIO_SCENERY, 1)
            studio.write_text(html, encoding="utf-8")
            return True
    if "</body>" in html:
        studio.write_text(html.replace("</body>", _STUDIO_SCENERY + "\n</body>"),
                          encoding="utf-8")
        return True
    return True


def _swap_studio(project: Path) -> bool:
    studio = Path(project) / "studio.html"
    if not studio.exists():
        return False
    html = studio.read_text(encoding="utf-8", errors="ignore")
    if _STUDIO_DEMO.search(html):
        studio.write_text(_STUDIO_DEMO.sub(_STUDIO_GEN, html), encoding="utf-8")
        return True
    if "src/scenes/generated.js" not in html:
        studio.write_text(html.replace("</body>", _STUDIO_GEN + "\n</body>"), encoding="utf-8")
        return True
    return False


def author(
    project: Path,
    board: dict,
    cast: list[dict] | None = None,
    *,
    note: str = "",
    spec: dict | None = None,
    max_attempts: int = 2,
) -> dict:
    """让 LLM 按分镜逐镜写场景；个别镜头失败用保底镜头，整体失败返回 ok=False。"""
    project = Path(project).resolve()
    cast = list(cast or [])
    if isinstance(spec, dict) and spec and not board.get("spec"):
        board = {**board, "spec": spec}
    rows = list(board.get("rows") or [])
    if not rows:
        return {"ok": False, "error": "分镜是空的，没法写场景", "attempts": 0}

    # 图元库必须先就位：场景代码要调用 SCENERY.*，否则渲染会报未定义
    install_scenery(project)

    indexed = [(index, row) for index, row in enumerate(rows)]
    batches = [indexed[i:i + ROWS_PER_CALL] for i in range(0, len(indexed), ROWS_PER_CALL)]

    code_chunks: list[str] = []
    llm_calls = 0
    used_fallback = 0
    errors: list[str] = []
    for batch in batches:
        keys = [f"s{index}" for index, _row in batch]
        messages = _batch_prompt(board, cast, batch, note)
        code = ""
        problems: list[str] = []
        for _attempt in range(max_attempts):
            llm_calls += 1
            try:
                raw = _llm(messages)
            except Exception as exc:  # noqa: BLE001 - 模型挂了：用保底镜头继续
                problems = [f"模型调用失败：{exc}"]
                break
            code = _clean(raw)
            problems = _validate_chunk(code, cast, keys, rows=batch)
            if not problems:
                break
            messages = messages + [
                {"role": "assistant", "content": code[:14000]},
                {"role": "user", "content":
                 "这版没通过校验，修好后只输出完整代码：\n- " + "\n- ".join(problems)},
            ]
        if problems:
            used_fallback += len(batch)
            errors.append(f"{keys[0]}…: {'；'.join(problems)[:200]}")
            code_chunks.extend(
                _FALLBACK_JS.replace("__KEY__", key) for key in keys
            )
        else:
            code_chunks.append(code)

    lines = [[round(float(row.get("t0") or 0), 2), round(float(row.get("t1") or 0), 2),
              str(row.get("lyric") or "")] for row in rows]
    shots_call = (
        "(() => {\n"
        "  const S = window.__SCENE_SHOTS || {};\n"
        "  const list = [\n"
        + ",\n".join(f'    [{line[0]}, "s{index}"]' for index, line in enumerate(lines))
        + "\n  ].filter(([t, k]) => S[k]).map(([t, k]) => [t, S[k]]);\n"
        "  shots(list);\n"
        "})();\n"
    )
    swap = bool(board.get("swap_caption")) or any(
        "经理" in str(row.get("lyric") or "") for row in rows
    )
    from . import cast as cast_module

    if cast and "castFigure" not in "\n".join(code_chunks):
        return {"ok": False, "error": "整片没有用 castFigure 画主角（角色卡被忽略了）",
                "attempts": llm_calls, "used_fallback": used_fallback, "shots": len(rows)}

    payload = (
        "// scene_author.py 生成：LLM 按分镜写的水彩场景（不要手改）\n"
        f"const CAST = {cast_module.cast_js(cast)};\n"
        f"{cast_module.CAST_JS}\n"
        f"const LINES = {json.dumps(lines, ensure_ascii=False)};\n"
        f"const CAPTION_SWAP = {json.dumps(swap)};\n\n"
        + "\n".join(code_chunks)
        + "\n\n" + shots_call + "\n" + _SUBTITLE_JS
        + (_SUBTITLE_SWAP_JS if swap else "")
        + "\n"
    )

    node = shutil.which("node")
    if node:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "all.js"
            path.write_text(payload, encoding="utf-8")
            completed = subprocess.run(
                [node, "--check", str(path)], capture_output=True, text=True, timeout=60,
            )
            if completed.returncode != 0:
                tail = (completed.stderr or completed.stdout or "").strip()[-400:]
                return {"ok": False, "error": f"拼装后语法错误：{tail}",
                        "attempts": llm_calls, "used_fallback": used_fallback}

    target = project / "src" / "scenes" / "generated.js"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload, encoding="utf-8")
    _swap_studio(project)

    # 语法过了还可能运行时炸（NaN 点、调用错参数）；有 node_modules 就试渲 3 帧
    checks = [rows[0], rows[len(rows) // 2], rows[-1]]
    for row in checks:
        ok, detail = _runtime_check(project, float(row.get("t0") or 0) + 0.2)
        if not ok:
            return {"ok": False, "error": f"试渲失败：{detail}",
                    "attempts": llm_calls, "used_fallback": used_fallback}
    return {
        "ok": True,
        "file": str(target),
        "bytes": len(payload.encode("utf-8")),
        "attempts": llm_calls,
        "shots": len(rows),
        "used_fallback": used_fallback,
        "errors": errors[:5],
        "error": "",
    }


__all__ = ["API_DOC", "ROWS_PER_CALL", "author"]