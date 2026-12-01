<template>
  <section v-if="flow && flow.stages?.length && !hidden" class="workflow-panel">
    <header class="wf-head">
      <strong>🧭 工作流</strong>
      <span class="wf-title">{{ flow.title }}</span>
      <span class="wf-state" :class="'is-' + flow.status">{{ flowStateText }}</span>
      <button class="wf-close" title="收起（流程还在，回聊天里说「通过」也行）" @click="hidden = true">×</button>
    </header>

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
          v-if="canJump(stage, index)"
          class="wf-jump"
          :disabled="busy"
          title="回到这个环节重做（后面的环节会重置）"
          @click="jump(stage.key)"
        >重做</button>
      </li>
    </ol>

    <!-- 环节设置：文字环节时默认收起，把版面让给「成果 + 意见」 -->
    <details
      v-if="current && current.key === 'outline' && current.status === 'awaiting_review'"
      class="wf-plan"
      :open="!isTextStage"
    >
      <summary class="wf-plan-head">环节设置：默认 5 个，可按这轮对接的反馈增减/改名</summary>
      <div v-for="(item, index) in planDraft" :key="index" class="wf-plan-row">
        <input
          v-model="item.title"
          :disabled="busy"
          maxlength="20"
          placeholder="环节名（如：特效设计）"
          @input="planEdited = true"
        />
        <button
          class="wf-plan-del"
          :disabled="busy || planDraft.length <= 1"
          title="删掉这个环节"
          @click="removeStep(index)"
        >×</button>
      </div>
      <button
        class="wf-plan-add"
        :disabled="busy || planDraft.length >= 8"
        @click="addStep"
      >＋ 添加环节</button>
      <p class="wf-plan-hint">
        共 {{ planDraft.length + 2 }} 个环节（含「整体编排」「汇总拼接」）。
        也可以直接说：分成 4 步：设计→特效→分镜
      </p>
    </details>

    <div v-if="current" class="wf-current" :class="{ 'is-text': isTextStage }">
      <!-- 文字类环节：上面是成果正文，下面才是修改意见 -->
      <article v-if="isTextStage" class="wf-text">
        <p class="wf-text-summary">{{ current.summary }}</p>
        <pre class="wf-text-body">{{ current.text }}</pre>
      </article>
      <p v-else class="wf-summary">{{ current.summary || '（还没有结论）' }}</p>

      <p
        v-if="current.review?.note"
        class="wf-note"
      >按你的意见调整：{{ current.review.note }}</p>

      <div v-if="current.artifacts?.length" class="wf-artifacts">
        <a
          v-for="artifact in current.artifacts"
          :key="artifact.url"
          class="wf-artifact"
          :href="artifact.url"
          target="_blank"
          rel="noreferrer"
          :title="artifact.label"
        >
          <img :src="artifact.url" :alt="artifact.label" loading="lazy" />
          <span>{{ artifact.label }}</span>
        </a>
      </div>

      <details v-if="current.data_preview && !isTextStage" class="wf-data">
        <summary>本环节产物</summary>
        <pre>{{ pretty(current.data_preview) }}</pre>
      </details>

      <div v-if="current.status === 'awaiting_review'" class="wf-review">
        <textarea
          ref="noteBox"
          v-model="note"
          :rows="noteRows"
          :disabled="busy"
          placeholder="要改哪里？例如「车站换成雨夜、两个主角要同框」；留空点通过也可以"
          @input="autoGrow"
        ></textarea>
        <div class="wf-actions">
          <button class="primary" :disabled="busy" @click="approve">
            {{ busy ? '提交中…' : '通过，进下一环节' }}
          </button>
          <button class="ghost" :disabled="busy || !note.trim()" @click="reject">
            驳回并修改
          </button>
        </div>
      </div>
      <p v-else-if="current.status === 'running'" class="wf-running">
        管理员正在做「{{ current.title }}」这个环节…
      </p>
      <p v-else-if="current.status === 'failed'" class="wf-error">
        这个环节失败了：{{ current.summary }}
      </p>

    </div>

    <div v-if="jobId" class="wf-job-line">
      <span class="wf-job-label">
        成片任务 <code>{{ jobId }}</code>：{{ jobStageText }}
        <template v-if="jobPercent !== null">（{{ jobPercent }}%）</template>
      </span>
      <button
        v-if="jobStage === 'awaiting_confirmation'"
        class="primary small"
        :disabled="confirming"
        @click="confirmJob"
      >{{ confirming ? '提交中…' : '确认出片' }}</button>
      <a
        v-else-if="jobStage === 'done'"
        class="wf-job-link"
        :href="`/api/animation/${jobId}/video`"
        target="_blank"
        rel="noreferrer"
      >看视频</a>
      <span v-else-if="jobStage === 'failed'" class="wf-error">
        {{ jobError || '渲染失败' }}
      </span>
    </div>

    <div v-if="flow.status === 'awaiting_final'" class="wf-final">
      <p class="wf-final-text">
        所有环节都通过了。点「完成」收尾；<strong>完成之前</strong>你仍然可以点任意环节的
        「重做」回退到那一环重来。
      </p>
      <button class="primary" :disabled="busy" @click="completeWorkflow">
        {{ busy ? '提交中…' : '完成' }}
      </button>
    </div>

    <div v-if="flow.status === 'done'" class="wf-done">
      <p>这条工作流已完成。成片在任务栏里；如果还想改，可以重新打开、回退到任意环节重做。</p>
      <button class="ghost small" :disabled="busy" @click="reopenWorkflow">
        {{ busy ? '提交中…' : '重新打开（可回退重做）' }}
      </button>
    </div>
    <p v-if="error" class="wf-error">{{ error }}</p>
  </section>
</template>

<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'

import { useApp } from '../stores/app.js'

const { group, mode, loadTasks, ensureTaskPolling, runningTasks, taskPanel } = useApp()

const flow = ref(null)
const hidden = ref(false)
const busy = ref(false)
const note = ref('')
const error = ref('')
const noteBox = ref(null)
// 修改意见输入框：默认 3 行，随文字长高，到第 7 行就不再长（改为滚动）
const NOTE_MIN_ROWS = 3
const NOTE_MAX_ROWS = 7
const noteRows = ref(NOTE_MIN_ROWS)
let timer = null

const current = computed(() => {
  if (!flow.value?.stages?.length) return null
  const index = flow.value.current || 0
  return flow.value.stages[index] || null
})

// 文字类环节（剧本/文案/台词）：面板排成「上成果、下修改意见」
const isTextStage = computed(() => Boolean(current.value?.is_text && current.value?.text))

const planDraft = ref([])
const planEdited = ref(false)

function hasJob(candidate) {
  if (!candidate?.stages?.length) return false
  const stage = candidate.stages.find((item) => item.key === 'assembly')
  return Boolean(stage && (stage.data?.job_id || stage.data_preview))
}

const jobId = computed(() => {
  const stage = flow.value?.stages?.find((item) => item.key === 'assembly')
  if (!stage) return ''
  if (stage.data?.job_id) return stage.data.job_id
  if (!stage.data_preview) return ''
  try {
    return JSON.parse(stage.data_preview).job_id || ''
  } catch (err) {
    return ''
  }
})

const jobStatus = ref(null)
const confirming = ref(false)
let tasksLoadedFor = ''

const jobStage = computed(() => jobStatus.value?.stage || '')
const jobPercent = computed(() => {
  const value = jobStatus.value?.progress
  if (typeof value !== 'number' || value <= 0) return null
  return Math.min(100, Math.round(value * 100))
})
const jobError = computed(() => jobStatus.value?.error || jobStatus.value?.note || '')
const jobStageText = computed(() => ({
  queued: '排队中',
  scaffold: '搭项目/装依赖',
  storyboard: '写分镜',
  awaiting_confirmation: '试片已出，等你确认出片',
  render: '逐帧渲染中',
  encode: '编码中',
  done: '成片已完成',
  failed: '渲染失败'
}[jobStage.value] || jobStage.value || '准备中'))

async function refreshJob() {
  if (!jobId.value) {
    jobStatus.value = null
    return
  }
  try {
    const response = await fetch(`/api/animation/${jobId.value}`)
    if (!response.ok) return
    jobStatus.value = await response.json()
    // 成片任务第一次出现/状态变化：把任务栏也拉起来，并开始轮询进度
    if (tasksLoadedFor !== jobId.value
        && !(taskPanel.jobs || []).some((job) => job.id === jobId.value)) {
      tasksLoadedFor = jobId.value
      await loadTasks()
    }
    if (runningTasks().length || ['queued', 'scaffold', 'storyboard', 'render', 'encode']
      .includes(jobStage.value)) ensureTaskPolling()
  } catch (err) {
    // 任务状态拉不到不影响审核
  }
}

async function reopenWorkflow() {
  if (!flow.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const response = await fetch(`/api/workflow/${flow.value.id}/reopen`, { method: 'POST' })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      error.value = data.detail || data.error || '重新打开失败'
      return
    }
    await load()
  } catch (err) {
    error.value = `重新打开失败：${err?.message || err}`
  } finally {
    busy.value = false
  }
}

async function completeWorkflow() {
  if (!flow.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const response = await fetch(`/api/workflow/${flow.value.id}/complete`, { method: 'POST' })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      error.value = data.detail || data.error || '完成没提交上'
      return
    }
    await load()
    await loadTasks()
    ensureTaskPolling()
  } catch (err) {
    error.value = `完成失败：${err?.message || err}`
  } finally {
    busy.value = false
  }
}

async function confirmJob() {
  if (!jobId.value || confirming.value) return
  confirming.value = true
  error.value = ''
  try {
    const response = await fetch(`/api/animation/${jobId.value}/confirm`, { method: 'POST' })
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      error.value = data.detail || '确认出片没成功'
      return
    }
    await refreshJob()
    await loadTasks()
    ensureTaskPolling()
  } catch (err) {
    error.value = `确认出片失败：${err?.message || err}`
  } finally {
    confirming.value = false
  }
}

const flowStateText = computed(() => ({
  running: '进行中',
  awaiting_review: '待审核',
  awaiting_final: '待完成',
  done: '已完成',
  cancelled: '已取消',
  failed: '失败'
}[flow.value?.status] || flow.value?.status || ''))

async function load() {
  if (!group.conversationId || mode.value !== 'work') {
    flow.value = null
    return
  }
  try {
    const base = `/api/workflow`
    const query = `?conversation_id=${encodeURIComponent(group.conversationId)}&full=1`
    let response = await fetch(`${base}/current${query}`)
    if (!response.ok) return
    let data = await response.json()
    let nextFlow = data.flow || null
    if (!nextFlow) {
      // 流程已完成、但成片任务可能还在等确认/渲染：拿最近一条，继续显示进度
      response = await fetch(`${base}/latest${query}`)
      if (!response.ok) return
      data = await response.json()
      nextFlow = data.flow || null
      if (nextFlow && !hasJob(nextFlow)) nextFlow = null
    }
    const previousId = flow.value?.id || ''
    flow.value = nextFlow
    if (!nextFlow) {
      hidden.value = false
      return
    }
    if (nextFlow.id !== previousId) hidden.value = false
    syncPlanDraft()
    refreshJob()
    error.value = ''
  } catch (err) {
    // 轮询失败静默，下一轮再试
  }
}

function syncPlanDraft() {
  if (planEdited.value) return
  const stages = flow.value?.stages || []
  if (!stages.length || stages[0]?.key !== 'outline') return
  if (stages[0].status !== 'awaiting_review') return
  planDraft.value = stages.slice(1, -1).map((item) => ({
    title: item.title || '',
    goal: item.goal || '',
  }))
}

function addStep() {
  if (planDraft.value.length >= 8) return
  planDraft.value.push({ title: '', goal: '' })
  planEdited.value = true
}

function removeStep(index) {
  if (planDraft.value.length <= 1) return
  planDraft.value.splice(index, 1)
  planEdited.value = true
}

async function submit(payload) {
  if (!flow.value) return
  busy.value = true
  error.value = ''
  try {
    const response = await fetch(`/api/workflow/${flow.value.id}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      error.value = data.detail || data.error || '审核没提交上'
      return
    }
    note.value = ''
    noteRows.value = NOTE_MIN_ROWS
    await nextTick()
    autoGrow()
    await load()
  } catch (err) {
    error.value = `审核失败：${err?.message || err}`
  } finally {
    busy.value = false
  }
}

function approve() {
  const payload = { decision: 'approve', note: note.value.trim() }
  if (current.value?.key === 'outline') {
    const stages = planDraft.value
      .map((item) => ({ title: (item.title || '').trim(), goal: (item.goal || '').trim() }))
      .filter((item) => item.title)
    if (stages.length) payload.stages = stages
  }
  planEdited.value = false
  submit(payload)
}

function reject() {
  if (!note.value.trim()) return
  submit({ decision: 'reject', note: note.value.trim() })
}

function jump(key) {
  planEdited.value = false
  submit({ decision: 'reject', jump_to: key, note: note.value.trim() })
}

function canJump(stage, index) {
  if (!flow.value) return false
  // 只有「完成 / 已取消」之后才不能再回退；其余任何时候都能回到任意子环节
  if (['done', 'cancelled'].includes(flow.value.status)) return false
  return stage.status !== 'running'
}

function autoGrow() {
  const el = noteBox.value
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
  // 到第 7 行封顶后出滚动条
  el.style.overflowY = needed > maxHeight + 0.5 ? 'auto' : 'hidden'
  noteRows.value = Math.min(
    NOTE_MAX_ROWS,
    Math.max(NOTE_MIN_ROWS, Math.round((needed - vertical) / lineHeight))
  )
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
      flow.value = null
    }
  }
)

// 换环节时把输入框缩回默认高度（上一环节的长意见不要带过来）
watch(
  () => current.value?.key,
  async () => {
    noteRows.value = NOTE_MIN_ROWS
    await nextTick()
    autoGrow()
  }
)

onMounted(() => {
  if (mode.value === 'work') startPolling()
  nextTick(autoGrow)
})

onUnmounted(stopPolling)
</script>