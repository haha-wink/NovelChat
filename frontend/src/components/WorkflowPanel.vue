<template>
  <div v-if="shouldShow" class="workflow-stack" :class="{ 'is-inline': inline }">
    <p v-if="myFlows.length > 1" class="wf-stack-head">
      🧭 {{ myFlows.length }} 个任务在跑（每个任务独立审核，互不影响）
      <button class="wf-close" title="全部收起" @click="hidden = true">×</button>
    </p>

    <section
      v-for="flow in myFlows"
      :key="flow.id"
      class="workflow-panel"
      :class="{ 'is-active': flow.id === activeFlowId }"
    >
      <header class="wf-head">
        <strong>🧭 工作流</strong>
        <span class="wf-title" :title="flow.title">{{ flow.title }}</span>
        <span class="wf-state" :class="'is-' + flow.status">{{ flowStateText(flow) }}</span>
        <!-- × 就是删除：和任务栏的删除是同一件事（连生成的文件一起删）。
             第一次点变「确认删除」，再点才真删，防误触。 -->
        <button
          class="wf-close"
          :class="{ 'is-confirm': confirmDelete === flow.id }"
          :disabled="busyOf(flow.id)"
          :title="confirmDelete === flow.id
            ? '再点一次就删掉这个任务和它生成的文件'
            : '删除这个任务（连同生成的图片/视频）'"
          @click="askDelete(flow)"
        >{{ confirmDelete === flow.id ? '确认删除' : '×' }}</button>
      </header>

      <!-- 管理员的总结：面板里也要有，用户不用在聊天记录和面板之间来回对照 -->
      <p v-if="flow.admin_note" class="wf-admin-note">
        <span class="wf-admin-tag">管理员</span>{{ flow.admin_note }}
      </p>

      <ol class="wf-stages">
        <li
          v-for="(stage, index) in flow.stages"
          :key="stage.key"
          class="wf-stage"
          :class="['is-' + stage.status, { current: index === flow.current }]"
        >
          <span class="wf-idx">{{ index + 1 }}</span>
          <span class="wf-name">{{ stage.title }}</span>
          <span class="wf-badge">{{ stage.status_label }}</span>
          <button
            v-if="canJump(flow, stage, index)"
            class="wf-jump"
            :disabled="busyOf(flow.id)"
            title="回到这个环节重做（后面的环节会重置）"
            @click="jump(flow, stage.key)"
          >重做</button>
        </li>
      </ol>

      <!-- 环节设置：文字环节时默认收起，把版面让给「成果 + 意见」 -->
      <details
        v-if="currentOf(flow) && currentOf(flow).key === 'outline'
          && currentOf(flow).status === 'awaiting_review'"
        class="wf-plan"
        :open="!isTextFlow(flow)"
      >
        <summary class="wf-plan-head">环节设置：默认 5 个，可按这轮对接的反馈增减/改名</summary>
        <div v-for="(item, index) in planOf(flow.id)" :key="index" class="wf-plan-row">
          <input
            v-model="item.title"
            :disabled="busyOf(flow.id)"
            maxlength="20"
            placeholder="环节名（如：特效设计）"
            @input="planEdited[flow.id] = true"
          />
          <button
            class="wf-plan-del"
            :disabled="busyOf(flow.id) || planOf(flow.id).length <= 1"
            title="删掉这个环节"
            @click="removeStep(flow.id, index)"
          >×</button>
        </div>
        <button
          class="wf-plan-add"
          :disabled="busyOf(flow.id) || planOf(flow.id).length >= 8"
          @click="addStep(flow.id)"
        >＋ 添加环节</button>
        <p class="wf-plan-hint">
          共 {{ planOf(flow.id).length + 2 }} 个环节（含「整体编排」「汇总拼接」）。
          也可以直接说：分成 4 步：设计→特效→分镜
        </p>
      </details>

      <div v-if="currentOf(flow)" class="wf-current" :class="{ 'is-text': isTextFlow(flow) }">
        <!-- 图片是这一环的成果，放最上面：用户先看画，再读说明，最后写意见。
             以前图在文字下面，图一高就把上面的说明盖住了。 -->
        <div v-if="currentOf(flow).artifacts?.length" class="wf-artifacts">
          <!-- 产物按 kind 分开渲染：视频用 video，图片用 img，
               分镜表这种文本链接不能当图片塞进 <img>（会加载失败留个破图）。 -->
          <a
            v-for="artifact in currentOf(flow).artifacts"
            :key="artifact.url"
            class="wf-artifact"
            :class="{ 'is-link': artifact.kind === 'link' }"
            :href="artifact.url"
            target="_blank"
            rel="noreferrer"
            :title="artifact.label"
          >
            <video
              v-if="artifact.kind === 'video'"
              :src="artifact.url"
              controls
              playsinline
              preload="metadata"
            ></video>
            <img
              v-else-if="artifact.kind !== 'link'"
              :src="artifact.url"
              :alt="artifact.label"
              loading="lazy"
            />
            <span>{{ artifact.label }}</span>
          </a>
        </div>

        <!-- 文字类环节：成果正文（图片任务这一块通常只是说明） -->
        <article v-if="isTextFlow(flow)" class="wf-text">
          <p class="wf-text-summary">{{ currentOf(flow).summary }}</p>
          <pre class="wf-text-body">{{ currentOf(flow).text }}</pre>
        </article>
        <p v-else class="wf-summary">{{ currentOf(flow).summary || '（还没有结论）' }}</p>

        <p
          v-if="currentOf(flow).review?.note"
          class="wf-note"
        >按你的意见调整：{{ currentOf(flow).review.note }}</p>

        <details v-if="currentOf(flow).data_preview && !isTextFlow(flow)" class="wf-data">
          <summary>本环节产物</summary>
          <pre>{{ pretty(currentOf(flow).data_preview) }}</pre>
        </details>

        <div v-if="currentOf(flow).status === 'awaiting_review'" class="wf-review">
          <textarea
            :ref="(el) => setNoteBox(flow.id, el)"
            :value="noteOf(flow.id)"
            :rows="rowsOf(flow.id)"
            :disabled="busyOf(flow.id)"
            placeholder="要改哪里？例如「车站换成雨夜、两个主角要同框」；留空点通过也可以"
            @input="onNoteInput(flow.id, $event)"
          ></textarea>
          <div class="wf-actions">
            <button class="primary" :disabled="busyOf(flow.id)" @click="approve(flow)">
              {{ busyOf(flow.id) ? '提交中…' : '通过，进下一环节' }}
            </button>
            <button
              class="ghost"
              :disabled="busyOf(flow.id) || !noteOf(flow.id).trim()"
              @click="reject(flow)"
            >驳回并修改</button>
          </div>
        </div>
        <p v-else-if="currentOf(flow).status === 'running'" class="wf-running">
          管理员正在做「{{ currentOf(flow).title }}」这个环节…
        </p>
        <p v-else-if="currentOf(flow).status === 'failed'" class="wf-error">
          这个环节失败了：{{ currentOf(flow).summary }}
        </p>
      </div>

      <div v-if="jobIdOf(flow)" class="wf-job-line">
        <span class="wf-job-label">
          成片任务 <code>{{ jobIdOf(flow) }}</code>：{{ jobStageTextOf(flow) }}
          <template v-if="jobPercentOf(flow) !== null">（{{ jobPercentOf(flow) }}%）</template>
        </span>
        <!-- 和任务栏里那一行对应：同一批操作，在哪边点都行 -->
        <button
          v-if="jobStageOf(flow) === 'awaiting_confirmation'"
          class="ghost small"
          @click="openTaskReview(flow)"
        >看分镜/试片</button>
        <button
          v-if="jobStageOf(flow) === 'awaiting_confirmation'"
          class="primary small"
          :disabled="confirmingOf(flow.id)"
          @click="confirmJob(flow)"
        >{{ confirmingOf(flow.id) ? '提交中…' : '确认出片' }}</button>
        <a
          v-else-if="jobStageOf(flow) === 'done'"
          class="wf-job-link"
          :href="`/api/animation/${jobIdOf(flow)}/video`"
          target="_blank"
          rel="noreferrer"
        >看视频</a>
        <span v-else-if="jobStageOf(flow) === 'failed'" class="wf-error">
          {{ jobErrorOf(flow) || '渲染失败' }}
        </span>
      </div>

      <div v-if="flow.status === 'awaiting_final'" class="wf-final">
        <p class="wf-final-text">
          所有环节都通过了。点「完成」收尾；<strong>完成之前</strong>你仍然可以点任意环节的
          「重做」回退到那一环重来。
        </p>
        <button class="primary" :disabled="busyOf(flow.id)" @click="completeWorkflow(flow)">
          {{ busyOf(flow.id) ? '提交中…' : '完成' }}
        </button>
      </div>

      <div v-if="flow.status === 'done'" class="wf-done">
        <p>这条工作流已完成。成片在任务栏里；如果还想改，可以重新打开、回退到任意环节重做。</p>
        <button class="ghost small" :disabled="busyOf(flow.id)" @click="reopenWorkflow(flow)">
          {{ busyOf(flow.id) ? '提交中…' : '重新打开（可回退重做）' }}
        </button>
      </div>

      <p v-if="errorOf(flow.id)" class="wf-error">{{ errorOf(flow.id) }}</p>
    </section>
  </div>
</template>

<script setup>
const props = defineProps({
  //: 内联模式：面板跟着对话走（紧接用户那句需求下面），不钉在界面顶部
  inline: { type: Boolean, default: false },
  //: 这条消息在列表里的下标。内联时只有「最后一条用户消息」下面挂面板，
  //: 否则每条用户消息下面都长一个面板出来。
  afterIndex: { type: Number, default: -1 },
})
import { computed, nextTick, onMounted, onUnmounted, reactive, ref, watch } from 'vue'

import { useApp } from '../stores/app.js'

const {
  group, mode, loadTasks, ensureTaskPolling, runningTasks, taskPanel,
  visibleGroupMessages,
} = useApp()

//: 这个对话里的所有工作流（每个任务一张面板卡，互不干扰）
const flows = ref([])
//: 用户收起的面板（按 flow id 记，新任务不会因为收起过而看不到）
const collapsed = reactive({})
const hidden = ref(false)

// 每个流程各自的状态：意见、忙、错误、环节设置草稿、输入框高度
const notes = reactive({})
const rows = reactive({})
const busies = reactive({})
const errors = reactive({})
const plans = reactive({})
const planEdited = reactive({})
const confirming = reactive({})
const jobStatus = reactive({})
const noteBoxes = {}

// 修改意见输入框：默认 3 行，随文字长高，到第 7 行就不再长（改为滚动）
const NOTE_MIN_ROWS = 3
const NOTE_MAX_ROWS = 7
let timer = null

const shownFlows = computed(() => flows.value.filter((item) => !collapsed[item.id]))

//: 面板挂在哪儿。内联模式下它长在某条用户消息下面，
//: 只有「最后一条用户消息」该挂——否则每条需求下面都冒出一个面板。
//: 这条用户消息对应哪个流程：按「需求文字」配对。
//:
//: 用户要的是「每条需求各起一个面板，原来的面板定在那不动」。
//: 所以不能只挂最后一条（那样旧面板会跟着消失），而要按需求内容
//: 把流程钉回它自己那条消息下面。
const myFlows = computed(() => {
  if (!props.inline || props.afterIndex < 0) return shownFlows.value
  // 下标来自 v-for="visibleGroupMessages"，这里必须用**同一个**数组：
  // group.messages 没过滤 hidden 项，用它取下标会错位，面板就挂到别的消息下面了。
  const list = visibleGroupMessages.value || []
  const message = list[props.afterIndex]
  if (!message || message.kind !== 'user') return []
  const want = String(message.content || '').trim()
  if (!want) return []
  const normalize = (text) => String(text || '').replace(/\s+/g, '')
  const key = normalize(want)
  return shownFlows.value.filter((flow) => {
    const task = normalize(flow.task || flow.title || '')
    // 需求文字是流程 task 的前缀/包含关系都算同一条
    return task && (task === key || task.startsWith(key) || key.startsWith(task))
  })
})

const shouldShow = computed(() => {
  if (!myFlows.value.length || hidden.value) return false
  return true
})

//: 正在被审核的那个流程（高亮用）：第一个待审核的，没有就第一个
const activeFlowId = computed(() => {
  const waiting = shownFlows.value.find((item) => item.status === 'awaiting_review')
  return (waiting || shownFlows.value[0] || {}).id || ''
})

function noteOf(id) { return notes[id] || '' }
function rowsOf(id) { return rows[id] || NOTE_MIN_ROWS }
function busyOf(id) { return Boolean(busies[id]) }
function errorOf(id) { return errors[id] || '' }
function confirmingOf(id) { return Boolean(confirming[id]) }
function planOf(id) { return plans[id] || [] }

function currentOf(flow) {
  if (!flow?.stages?.length) return null
  const index = flow.current || 0
  return flow.stages[index] || null
}

// 文字类环节（剧本/文案/台词）：面板排成「上成果、下修改意见」
function isTextFlow(flow) {
  const stage = currentOf(flow)
  return Boolean(stage?.is_text && stage?.text)
}

function hasJob(candidate) {
  if (!candidate?.stages?.length) return false
  const stage = candidate.stages.find((item) => item.key === 'assembly')
  return Boolean(stage && (stage.data?.job_id || stage.data_preview))
}

function jobIdOf(flow) {
  const stage = flow?.stages?.find((item) => item.key === 'assembly')
  if (!stage) return ''
  if (stage.data?.job_id) return stage.data.job_id
  if (!stage.data_preview) return ''
  try {
    return JSON.parse(stage.data_preview).job_id || ''
  } catch (err) {
    return ''
  }
}

function jobStageOf(flow) { return jobStatus[jobIdOf(flow)]?.stage || '' }
function jobPercentOf(flow) {
  const value = jobStatus[jobIdOf(flow)]?.progress
  if (typeof value !== 'number' || value <= 0) return null
  return Math.min(100, Math.round(value * 100))
}
function jobErrorOf(flow) {
  const status = jobStatus[jobIdOf(flow)]
  return status?.error || status?.note || ''
}

const JOB_STAGE_TEXT = {
  queued: '排队中',
  scaffold: '搭项目/装依赖',
  storyboard: '写分镜',
  awaiting_confirmation: '试片已出，等你确认出片',
  render: '逐帧渲染中',
  encode: '编码中',
  done: '成片已完成',
  failed: '渲染失败'
}

function jobStageTextOf(flow) {
  const stage = jobStageOf(flow)
  return JOB_STAGE_TEXT[stage] || stage || '准备中'
}

/** 在任务栏里高亮这条成片任务（面板和任务栏指向同一个任务）。 */
function openTaskReview(flow) {
  const id = jobIdOf(flow)
  if (!id) return
  const el = document.querySelector(`[data-job-id="${id}"]`)
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'center' })
    el.classList.add('is-flash')
    setTimeout(() => el.classList.remove('is-flash'), 1200)
  }
}

async function refreshJobs() {
  const ids = flows.value.map(jobIdOf).filter(Boolean)
  if (!ids.length) return
  await Promise.all(ids.map(async (id) => {
    try {
      const response = await fetch(`/api/animation/${id}`)
      if (!response.ok) return
      jobStatus[id] = await response.json()
    } catch (err) {
      // 任务状态拉不到不影响审核
    }
  }))
  // 成片任务出现/状态变化：把任务栏也拉起来，并开始轮询进度
  const known = new Set((taskPanel.jobs || []).map((job) => job.id))
  if (ids.some((id) => !known.has(id))) await loadTasks()
  const running = ids.some((id) => ['queued', 'scaffold', 'storyboard', 'render', 'encode']
    .includes(jobStatus[id]?.stage || ''))
  if (running || runningTasks().length) ensureTaskPolling()
}

function flowStateText(flow) {
  return {
    running: '进行中',
    awaiting_review: '待审核',
    awaiting_final: '待完成',
    done: '已完成',
    cancelled: '已取消',
    failed: '失败'
  }[flow?.status] || flow?.status || ''
}

//: 正在等「确认删除」的流程（第一次点 × 变成确认状态）
const confirmDelete = ref('')

//: 面板右上角的 ×：删除这个任务（连生成的文件），和任务栏的删除一致。
//: 点两次才删——第一次只是把按钮变成「确认删除」，5 秒后自动复原。
let confirmTimer = null
async function askDelete(flow) {
  if (busyOf(flow.id)) return
  if (confirmDelete.value !== flow.id) {
    confirmDelete.value = flow.id
    clearTimeout(confirmTimer)
    confirmTimer = setTimeout(() => { confirmDelete.value = '' }, 5000)
    return
  }
  clearTimeout(confirmTimer)
  confirmDelete.value = ''
  busies[flow.id] = true
  try {
    const isFlow = String(flow.id).startsWith('wf_')
    const result = isFlow
      ? await fetch(`/api/workflow/${flow.id}`, { method: 'DELETE' })
      : null
    if (result && !result.ok) {
      errors[flow.id] = '删除失败'
      return
    }
    flows.value = flows.value.filter((item) => item.id !== flow.id)
    await load()
    if (typeof loadTasks === 'function') await loadTasks()
  } catch (failure) {
    errors[flow.id] = failure.message || '删除失败'
  } finally {
    delete busies[flow.id]
  }
}

async function load() {
  if (!group.conversationId || mode.value !== 'work') {
    flows.value = []
    return
  }
  try {
    const query = `?conversation_id=${encodeURIComponent(group.conversationId)}&full=1`
    const response = await fetch(`/api/workflow/list${query}`)
    if (!response.ok) return
    const data = await response.json()
    let list = Array.isArray(data.flows) ? data.flows : []
    if (!list.length) {
      // 没有在跑的流程：拿最近一条带成片任务的，继续显示渲染进度
      const latest = await fetch(`/api/workflow/latest${query}`)
      if (latest.ok) {
        const payload = await latest.json()
        if (payload.flow && hasJob(payload.flow)) list = [payload.flow]
      }
    }
    const previousIds = new Set(flows.value.map((item) => item.id))
    flows.value = list
    // 新出现的流程：默认展开（用户可能刚开了个新任务）
    for (const item of list) {
      if (!previousIds.has(item.id)) delete collapsed[item.id]
      syncPlan(item)
    }
    // 已经不在列表里的流程：清掉它的临时状态
    for (const id of Object.keys(notes)) {
      if (!list.some((item) => item.id === id)) {
        delete notes[id]; delete rows[id]; delete errors[id]; delete plans[id]
        delete planEdited[id]; delete noteBoxes[id]
      }
    }
    refreshJobs()
  } catch (err) {
    // 轮询失败静默，下一轮再试
  }
}

function syncPlan(flow) {
  if (planEdited[flow.id]) return
  const stages = flow?.stages || []
  if (!stages.length || stages[0]?.key !== 'outline') return
  if (stages[0].status !== 'awaiting_review') return
  plans[flow.id] = stages.slice(1, -1).map((item) => ({
    title: item.title || '',
    goal: item.goal || '',
  }))
}

function addStep(id) {
  const plan = plans[id] || []
  if (plan.length >= 8) return
  plan.push({ title: '', goal: '' })
  plans[id] = plan
  planEdited[id] = true
}

function removeStep(id, index) {
  const plan = plans[id] || []
  if (plan.length <= 1) return
  plan.splice(index, 1)
  plans[id] = plan
  planEdited[id] = true
}

function setNoteBox(id, el) {
  if (el) noteBoxes[id] = el
}

function onNoteInput(id, event) {
  notes[id] = event.target.value
  autoGrow(id)
}

/** 意见框按内容长高：3 行起，7 行封顶后出滚动条。 */
function autoGrow(id) {
  const el = noteBoxes[id]
  if (!el) return
  const style = window.getComputedStyle(el)
  const lineHeight = parseFloat(style.lineHeight) || 18
  const padding = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0)
  const border = (parseFloat(style.borderTopWidth) || 0) + (parseFloat(style.borderBottomWidth) || 0)
  const vertical = padding + border

  // 先缩回最小高度再量：否则删字之后高度不会跟着降
  el.style.height = 'auto'
  const needed = el.scrollHeight
  const minHeight = lineHeight * NOTE_MIN_ROWS + vertical
  const maxHeight = lineHeight * NOTE_MAX_ROWS + vertical
  const target = Math.min(Math.max(needed, minHeight), maxHeight)

  el.style.height = `${target}px`
  el.style.overflowY = needed > maxHeight + 0.5 ? 'auto' : 'hidden'
  rows[id] = Math.min(
    NOTE_MAX_ROWS,
    Math.max(NOTE_MIN_ROWS, Math.round((needed - vertical) / lineHeight))
  )
}

async function reopenWorkflow(flow) {
  if (busyOf(flow.id)) return
  busies[flow.id] = true
  errors[flow.id] = ''
  try {
    const response = await fetch(`/api/workflow/${flow.id}/reopen`, { method: 'POST' })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      errors[flow.id] = data.detail || data.error || '重新打开失败'
      return
    }
    await load()
  } catch (err) {
    errors[flow.id] = `重新打开失败：${err?.message || err}`
  } finally {
    busies[flow.id] = false
  }
}

async function completeWorkflow(flow) {
  if (busyOf(flow.id)) return
  busies[flow.id] = true
  errors[flow.id] = ''
  try {
    const response = await fetch(`/api/workflow/${flow.id}/complete`, { method: 'POST' })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      errors[flow.id] = data.detail || data.error || '完成没提交上'
      return
    }
    await load()
    await loadTasks()
    ensureTaskPolling()
  } catch (err) {
    errors[flow.id] = `完成失败：${err?.message || err}`
  } finally {
    busies[flow.id] = false
  }
}

async function confirmJob(flow) {
  const id = jobIdOf(flow)
  if (!id || confirming[id]) return
  confirming[id] = true
  errors[flow.id] = ''
  try {
    const response = await fetch(`/api/animation/${id}/confirm`, { method: 'POST' })
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      errors[flow.id] = data.detail || '确认出片没成功'
      return
    }
    await refreshJobs()
    await loadTasks()
    ensureTaskPolling()
  } catch (err) {
    errors[flow.id] = `确认出片失败：${err?.message || err}`
  } finally {
    confirming[id] = false
  }
}

async function submit(flow, payload) {
  if (!flow) return
  busies[flow.id] = true
  errors[flow.id] = ''
  try {
    const response = await fetch(`/api/workflow/${flow.id}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      errors[flow.id] = data.detail || data.error || '审核没提交上'
      return
    }
    notes[flow.id] = ''
    rows[flow.id] = NOTE_MIN_ROWS
    await nextTick()
    autoGrow(flow.id)
    await load()
  } catch (err) {
    errors[flow.id] = `审核失败：${err?.message || err}`
  } finally {
    busies[flow.id] = false
  }
}

function approve(flow) {
  const note = noteOf(flow.id).trim()
  const payload = { decision: 'approve', note }
  if (currentOf(flow)?.key === 'outline') {
    const stages = planOf(flow.id)
      .map((item) => ({ title: (item.title || '').trim(), goal: (item.goal || '').trim() }))
      .filter((item) => item.title)
    if (stages.length) payload.stages = stages
  }
  planEdited[flow.id] = false
  submit(flow, payload)
}

function reject(flow) {
  const note = noteOf(flow.id).trim()
  if (!note) return
  submit(flow, { decision: 'reject', note })
}

function jump(flow, key) {
  planEdited[flow.id] = false
  submit(flow, { decision: 'reject', jump_to: key, note: noteOf(flow.id).trim() })
}

function canJump(flow, stage, index) {
  // 只有「完成 / 已取消」之后才不能再回退；其余任何时候都能回到任意子环节
  if (['done', 'cancelled'].includes(flow.status)) return false
  return stage.status !== 'running'
}

function pretty(raw) {
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch (err) {
    return raw
  }
}

function startPolling() {
  stopPolling()
  load()
  timer = setInterval(load, 5000)
}

function stopPolling() {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

watch(
  () => [group.conversationId, mode.value],
  () => {
    if (mode.value === 'work') startPolling()
    else {
      stopPolling()
      flows.value = []
    }
  }
)

// 换环节时把输入框缩回默认高度（上一环节的长意见不要带过来）
watch(
  () => flows.value.map((flow) => `${flow.id}:${currentOf(flow)?.key || ''}`).join('|'),
  async () => {
    for (const flow of flows.value) {
      rows[flow.id] = NOTE_MIN_ROWS
    }
    await nextTick()
    for (const flow of flows.value) autoGrow(flow.id)
  }
)

onMounted(() => {
  if (mode.value === 'work') startPolling()
})

onUnmounted(stopPolling)
</script>
