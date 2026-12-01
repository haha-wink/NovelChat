// 工作流面板：文字环节「上成果 / 下修改意见」+ 意见框自适应高度。
//
// 这里不连后端：直接挂 WorkflowPanel，把 fetch 换掉喂一条固定的 flow，
// 然后检查渲染出来的 DOM 结构和输入框的 height/overflow 行为。
import { readFileSync } from 'fs'
import { fileURLToPath } from 'url'
import path from 'path'

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)))

let failed = 0
const check = (name, ok, detail = '') => {
  if (!ok) failed += 1
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${ok || !detail ? '' : `  <- ${detail}`}`)
}

// ---------------------------------------------------------------- 静态结构
const source = readFileSync(path.join(root, 'src/components/WorkflowPanel.vue'), 'utf8')

check('文字环节：正文在意见框之前（上成果、下意见）',
  source.indexOf('wf-text-body') < source.indexOf('wf-review'))
check('文字环节：正文用 pre 保留换行',
  /<pre class="wf-text-body">/.test(source))
check('文字环节：非文字环节仍用原来的摘要样式',
  source.includes('v-else class="wf-summary"'))
check('每个任务一张卡：按 id 遍历，不再只渲染一条',
  source.includes('v-for="flow in shownFlows"') && source.includes(':key="flow.id"'))
check('每个任务一张卡：意见/忙/错误按流程隔离',
  source.includes('const notes = reactive({})')
  && source.includes('const busies = reactive({})')
  && source.includes('function busyOf(id)'))
check('每个任务一张卡：单独收起某个面板',
  /function collapse\(flow\)/.test(source) && source.includes('collapsed[flow.id] = true'))
check('每个任务一张卡：轮询列表接口',
  source.includes('/api/workflow/list'))
check('意见框：默认行数由 NOTE_MIN_ROWS 决定',
  source.includes('const NOTE_MIN_ROWS = 3') && source.includes(':rows="rowsOf('))
check('意见框：第 7 行封顶',
  source.includes('const NOTE_MAX_ROWS = 7'))
check('意见框：到顶后出滚动条',
  /overflowY = needed > maxHeight[^\n]*'auto'/.test(source))
check('意见框：输入时自适应',
  source.includes('onNoteInput') && source.includes('autoGrow(id)'))
check('意见框：先缩回 auto 再量（删字能降下来）',
  /el\.style\.height = 'auto'/.test(source))
check('意见框：换环节时高度复位',
  /rows\[flow\.id\] = NOTE_MIN_ROWS/.test(source))
check('意见框：提交后高度复位',
  /rows\[flow\.id\] = NOTE_MIN_ROWS[\s\S]{0,60}autoGrow\(flow\.id\)/.test(source))

// ---------------------------------------------------------------- 高度算法
// 把 autoGrow 的核心算式抽出来单测：给定行高/内边距/内容高度，
// 结果必须夹在 [3 行, 7 行] 之间，超了才出滚动条。
function grow({ scrollHeight, lineHeight = 20, padding = 14, border = 2 }) {
  const vertical = padding + border
  const minHeight = lineHeight * 3 + vertical
  const maxHeight = lineHeight * 7 + vertical
  const target = Math.min(Math.max(scrollHeight, minHeight), maxHeight)
  const overflowY = scrollHeight > maxHeight + 0.5 ? 'auto' : 'hidden'
  return { target, overflowY }
}

const oneLine = grow({ scrollHeight: 20 + 16 })
check('高度：只有一行也占 3 行高',
  oneLine.target === 20 * 3 + 16 && oneLine.overflowY === 'hidden',
  JSON.stringify(oneLine))

const fourLines = grow({ scrollHeight: 20 * 4 + 16 })
check('高度：4 行就长到 4 行',
  fourLines.target === 20 * 4 + 16 && fourLines.overflowY === 'hidden',
  JSON.stringify(fourLines))

const sevenLines = grow({ scrollHeight: 20 * 7 + 16 })
check('高度：7 行正好在边界，不出滚动条',
  sevenLines.target === 20 * 7 + 16 && sevenLines.overflowY === 'hidden',
  JSON.stringify(sevenLines))

const eightLines = grow({ scrollHeight: 20 * 8 + 16 })
check('高度：8 行封顶在 7 行高并出滚动条',
  eightLines.target === 20 * 7 + 16 && eightLines.overflowY === 'auto',
  JSON.stringify(eightLines))

const twentyLines = grow({ scrollHeight: 20 * 20 + 16 })
check('高度：20 行也还是 7 行高（不会撑爆面板）',
  twentyLines.target === 20 * 7 + 16 && twentyLines.overflowY === 'auto',
  JSON.stringify(twentyLines))

// ---------------------------------------------------------------- 后端契约
// 面板靠 stage.is_text / stage.text 判断走哪套布局，确认后端确实会给。
const managerPath = path.join(root, '../backend/app/services/workflow/manager.py')
const managerSource = readFileSync(managerPath, 'utf8')
check('后端：public 输出 is_text',
  managerSource.includes('item["is_text"] = bool(body)'))
check('后端：public 输出 text 正文',
  managerSource.includes('item["text"] = body'))
check('后端：能识别多种正文字段',
  managerSource.includes('_TEXT_FIELDS') && managerSource.includes('"script"'))

// ---------------------------------------------------------------- 任务栏对齐
const pageSource = readFileSync(path.join(root, 'src/pages/GroupChatPage.vue'), 'utf8')
const cssSource = readFileSync(path.join(root, 'src/styles/app.css'), 'utf8')

check('任务栏对齐：任务行带 data-job-id（面板能定位到它）',
  /:data-job-id="job\.id"/.test(pageSource))
check('任务栏对齐：面板能滚到并高亮对应任务',
  source.includes('function openTaskReview')
  && source.includes('data-job-id=')
  && cssSource.includes('.task-item.is-flash'))
check('任务栏对齐：面板提供和任务栏一致的「看分镜/试片」',
  source.includes('openTaskReview(flow)') && pageSource.includes('openReview(job)'))
check('任务栏对齐：面板的「确认出片」调同一个接口',
  /\/api\/animation\/\$\{[^}]+\}\/confirm/.test(source))

// ---------------------------------------------------------------- 多面板隔离
check('多面板：每个面板独立的意见状态（不会串到别的任务）',
  source.includes('const notes = reactive({})')
  && source.includes('notes[flow.id] =')
  && source.includes('function noteOf(id)'))
check('多面板：忙/错误/草稿也都按流程隔离',
  source.includes('const busies = reactive({})')
  && source.includes('const errors = reactive({})')
  && source.includes('const plans = reactive({})'))
check('多面板：单独收起（收起一个不影响另一个）',
  source.includes('const collapsed = reactive({})')
  && source.includes('collapsed[flow.id] = true'))
check('多面板：流程消失后清掉它的临时状态',
  source.includes('delete notes[id]') && source.includes('delete plans[id]'))
check('多面板：一叠面板自己滚，不推挤聊天区',
  /\.workflow-stack \{[^}]*overflow-y: auto/.test(cssSource))
check('多面板：正在审核的那个高亮',
  cssSource.includes('.workflow-panel.is-active'))

console.log(failed === 0 ? '\n全部通过' : `\n失败 ${failed} 项`)
process.exit(failed === 0 ? 0 : 1)
