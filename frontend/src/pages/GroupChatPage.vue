<template>
    <!-- ============ 群聊（一个书架 = 一个群）============ -->
    <main class="page chat-page group-layout">
      <!-- 左侧：对话列表（一个书架可以有多个对话） -->
      <aside class="conv-sidebar" :style="sidebarStyle">
        <button class="conv-new" :disabled="group.loading" @click="newConversation">
          ＋ 新建对话
        </button>
        <p v-if="group.conversationsLoading" class="conv-hint">正在加载…</p>
        <p v-else-if="!group.conversations.length" class="conv-hint">还没有对话</p>
        <ul v-else class="conv-list">
          <li
            v-for="conversation in group.conversations"
            :key="conversation.id"
            class="conv-item"
            :class="{ active: conversation.id === group.conversationId }"
            @click="switchConversation(conversation.id)"
          >
            <div class="conv-title">{{ conversation.title || '新对话' }}</div>
            <div class="conv-meta">
              {{ conversation.turn_count || 0 }} 条
              <button
                class="conv-del"
                title="删除这个对话"
                @click.stop="deleteConversation(conversation.id)"
              >
                ×
              </button>
            </div>
          </li>
        </ul>
      </aside>

      <!-- 可用鼠标拖动的分界线：悬停时变宽一点给你"能拖"的反馈，按住拖改宽度 -->
      <div
        class="conv-resizer"
        :class="{ active: group.sidebarHover || group.sidebarDragging }"
        title="拖动调整宽度，双击恢复"
        @mouseenter="group.sidebarHover = true"
        @mouseleave="group.sidebarHover = false"
        @mousedown="startSidebarResize"
        @dblclick="resetSidebarWidth"
      >
        <span class="conv-resizer-grip"></span>
      </div>

      <div class="group-main">
      <div class="chat-head">
        <button class="ghost" @click="goShelf">← 书架</button>
        <div class="chat-who">
          <div class="avatar">👥</div>
          <div>
            <h3>{{ group.shelfTitle || '群聊' }}</h3>
            <p class="sub">{{ group.members.length }}{{ mode === 'work' ? ' + 管理员' : '' }} 位成员 · 点成员看详情，@名字 让他必答</p>
          </div>
        </div>
        <div class="head-actions">
          <button
            class="mode-toggle"
            :class="{ work: mode === 'work' }"
            :title="mode === 'work'
              ? '工作模式：可以调用专业技能（动画等），点一下回到聊天模式'
              : '聊天模式：只有情感陪伴技能，点一下开启工作模式'"
            @click="toggleMode"
          >
            <span class="mode-dot"></span>
            {{ modeLabel }}
          </button>
          <button class="ghost small" @click="openGroupInfo">信息</button>
        </div>
      </div>

      <div class="chat-container" ref="groupContainer">
        <div class="chat-messages">
          <div v-if="group.messages.length === 0" class="intro">
            <div class="avatar big">👥</div>
            <h3>《{{ group.shelfTitle }}》的群聊</h3>
            <p>
              群里的人不会每句都接话——他们按自己的性格和心情决定要不要开口。
              想让谁说，就 @ 他；想让大家响应，就 @全体成员。
            </p>
          </div>

          <template v-for="(message, index) in visibleGroupMessages" :key="index">
          <div
            class="message-wrapper"
            :class="message.kind === 'user' ? 'user' : 'assistant'"
          >
            <template v-if="message.kind === 'system'">
              <div class="system-message">{{ message.content }}</div>
            </template>
            <template v-else-if="message.kind === 'admin'">
              <div class="admin-message" :class="'admin-' + (message.role || 'thought')">
                <span class="admin-avatar">🧭</span>
                <div class="admin-body">
                  <span class="admin-label">
                    管理员<template v-if="message.agent"> → {{ message.agent }}</template>
                  </span>
                  <span v-if="message.role === 'dispatch'" class="admin-task">{{ message.content }}</span>
                  <span v-else class="admin-text">{{ message.content }}</span>
                </div>
              </div>
            </template>
            <template v-else-if="message.kind === 'animation'">
              <div class="message-content">
                <AnimationCard :job-id="message.jobId" :prompt="message.prompt" />
              </div>
            </template>
            <template v-else>
              <template v-if="message.kind === 'character'">
                <img
                  v-if="message.avatar_url"
                  class="avatar img"
                  :src="avatarSrc(message.avatar_url)"
                  :alt="message.name"
                />
                <div v-else class="avatar">{{ message.avatar }}</div>
              </template>
              <div class="message-content">
                <p v-if="message.kind === 'character'" class="message-speaker">
                  {{ message.name }}
                  <span v-if="message.typing" class="typing-dot">正在输入…</span>
                </p>
                <div class="message-bubble">
                  <div v-if="message.images && message.images.length" class="sent-images">
                    <a
                      v-for="(image, imageIndex) in message.images"
                      :key="imageIndex"
                      :href="image"
                      target="_blank"
                      rel="noreferrer"
                    >
                      <img
                        class="sent-image"
                        :src="image"
                        alt="已发送的图片"
                        @error="$event.target.style.display = 'none'"
                      />
                    </a>
                  </div>
                  <div v-if="message.content" v-html="renderMarkdown(message.content)"></div>
                  <div v-else class="typing"><span></span><span></span><span></span></div>
                </div>
                <span v-if="message.at && !message.typing" class="message-time">
                  {{ formatTime(message.at) }}
                </span>
                <img
                  v-if="message.sticker && !message.stickerFailed"
                  class="sticker"
                  :src="message.sticker.url"
                  :alt="message.sticker.emoji"
                  @error="message.stickerFailed = true"
                />
                <span v-else-if="message.sticker" class="sticker emoji-only">
                  {{ message.sticker.emoji }}
                </span>
                <p v-if="message.mentions && message.mentions.length" class="message-mentions">
                  @ {{ groupMentionText(message.mentions) }}
                </p>
              </div>
              <div v-if="message.kind === 'user'" class="avatar me">🧑</div>
            </template>

          </div>

          <!-- 工作流面板：紧接用户那句需求**下面**，是消息的兄弟节点
               （不能放进 .message-wrapper：那是横向 flex，会把面板挤到气泡右边）。
               面板自己判断该不该显示（只挂最后一条用户消息下）。 -->
          <WorkflowPanel
            v-if="mode === 'work' && message.kind === 'user'"
            inline
            :after-index="index"
          />
          </template>
        </div>
      </div>

      <div class="chat-input-wrapper">
        <div v-if="pendingImages.length > 0" class="pending-images">
          <div v-for="(image, index) in pendingImages" :key="index" class="preview-item">
            <img :src="image.base64" alt="preview" />
            <button class="remove-btn" @click="pendingImages.splice(index, 1)">×</button>
          </div>
        </div>

        <div class="chat-input-box">
          <label
            v-if="mode === 'work'"
            for="group-storyboard-upload"
            class="upload-btn"
            title="分镜图（剧情 MV：一句歌词一张，可多选）"
          >
            🖼
            <input
              id="group-storyboard-upload"
              type="file"
              accept="image/png,image/jpeg,image/webp"
              multiple
              hidden
              @change="onStoryboardSelect"
            />
          </label>
          <label for="group-file-upload" class="upload-btn" title="上传图片（可选）">
            📎
            <input
              id="group-file-upload"
              type="file"
              accept="image/png,image/jpeg,image/jpg,image/webp,image/gif,.lrc,.txt,.mp3,.wav,.m4a,.aac,.ogg,.flac"
              hidden
              @change="handleFileSelect"
            />
          </label>
          <textarea
            v-model="group.input"
            @keydown="handleGroupKeydown"
            :disabled="group.loading"
            rows="1"
            placeholder="对群里说点什么…（@名字 让他必答，@全体成员 叫醒所有人）"
          ></textarea>
          <button
            class="send-btn"
            :disabled="(!group.input.trim() && pendingImages.length === 0) || group.loading"
            @click="sendGroupMessage"
          >
            发送
          </button>
        </div>
        <div v-if="pendingAssets.length" class="pending-assets">
          <span v-for="(asset, index) in pendingAssets" :key="index" class="pending-asset">
            {{ asset.kind === 'lyrics' ? '📄' : (asset.kind === 'storyboard' ? '🖼' : '🎵') }} {{ asset.name }}
          </span>
        </div>
        <p class="footer-text">
          群里每位成员都是独立的角色 Agent，有各自的情绪与记忆；不想让谁说话，点上面的成员卡片。
        </p>
      </div>
      </div>

      <!-- 任务栏：动画任务，独立于对话，拖左边界的把手改宽度 -->
      <div
        v-if="taskPanel.open"
        class="task-resizer"
        :class="{ active: taskPanel.dragging }"
        title="拖动调整任务栏宽度，双击恢复"
        @mousedown="startTaskResize"
        @dblclick="resetTaskWidth"
      >
        <span class="conv-resizer-grip"></span>
      </div>

      <aside
        v-if="taskPanel.open"
        class="task-sidebar"
        :style="taskWidthPx() ? { width: taskWidthPx() } : {}"
      >
        <div class="task-head">
          <div class="task-title-block">
            <strong>任务</strong>
            <span class="task-sub">{{ currentConversationTitle }}</span>
          </div>
          <!-- 分开报：任务自己占多少 / 共用依赖占多少。
               共用依赖只存一份，删任务不会减少它，混在一起会让人以为「删了不生效」。 -->
          <span class="task-stats" :title="`任务 ${taskPanel.stats.total_mb} MB，共用渲染依赖 ${taskPanel.stats.shared_mb || 0} MB（只存一份，删任务不影响）`">
            {{ taskPanel.jobs.length }} 个 · {{ taskPanel.stats.total_mb }} MB
            <template v-if="taskPanel.stats.shared_mb">
              （共用 {{ taskPanel.stats.shared_mb }} MB）
            </template>
          </span>
        </div>

        <!-- 批量删除：删除即文件也删（工作流连同出图、渲染目录、检查点） -->
        <div v-if="taskPanel.jobs.length" class="task-bulk">
          <label class="task-bulk-all">
            <input
              type="checkbox"
              :checked="allSelected"
              @change="toggleSelectAll($event.target.checked)"
            />
            全选
          </label>
          <button
            class="task-bulk-del"
            :disabled="!selectedIds.length || taskPanel.busy === 'bulk'"
            :title="selectedIds.length ? `删掉选中的 ${selectedIds.length} 个任务和它们的文件` : '先勾选要删的任务'"
            @click="deleteSelected"
          >删除选中{{ selectedIds.length ? `（${selectedIds.length}）` : '' }}</button>
          <!-- 清理：孤儿 checkpoint（流程删了但状态还在）+ 工作区残留 + 没人引用的素材 -->
          <button
            class="task-sweep"
            :disabled="taskPanel.busy === 'sweep'"
            title="清理垃圾数据：已删除流程的断点状态、出图临时文件、没人引用的上传素材"
            @click="sweepGarbage"
          >{{ taskPanel.busy === 'sweep' ? '清理中…' : '清理' }}</button>
        </div>

        <p v-if="taskPanel.error" class="error">{{ taskPanel.error }}</p>
        <p v-else-if="!taskPanel.jobs.length" class="conv-hint">
          这个对话还没有任务。工作模式下说一句要做什么，任务会出现在这里。
        </p>

        <div
          v-for="bucket in taskBuckets"
          :key="bucket.key"
          class="task-group"
        >
          <p class="task-group-head">
            {{ bucket.label }} <span>{{ bucket.jobs.length }}</span>
          </p>
          <ul class="task-list">
            <li
              v-for="job in bucket.jobs"
              :key="job.id"
              class="task-item"
              :data-job-id="job.id"
            >
              <!-- 工作流任务：出图/成片流程也是任务，任务栏要跟面板对齐 -->
              <div v-if="job.is_workflow" class="task-row">
                <input
                  type="checkbox"
                  class="task-pick"
                  :checked="selectedIds.includes(job.id)"
                  @change="toggleSelect(job.id, $event.target.checked)"
                />
                <span class="task-title" :title="job.prompt || ''">
                  {{ job.prompt || '（没有描述）' }}
                </span>
                <span class="task-tag">{{ job.stage_done }}/{{ job.stage_total }}</span>
                <button
                  class="task-del"
                  :disabled="taskPanel.busy === job.id"
                  title="删除这个任务和它生成的文件"
                  @click="deleteTask(job.id)"
                >×</button>
              </div>
              <div v-if="job.is_workflow" class="task-meta">
                <span class="task-stage" :class="{ waiting: job.status === 'awaiting_review' }">
                  {{ job.status === 'awaiting_review'
                    ? `待审核：${job.stage_title || '最后一步'}`
                    : (job.status === 'running' ? `正在跑：${job.stage_title || ''}` : job.status) }}
                </span>
                <a
                  v-if="job.image"
                  class="task-review"
                  :href="job.image"
                  target="_blank"
                  rel="noreferrer"
                >看图片</a>
              </div>
              <div v-else class="task-row">
                <a
                  v-if="job.video"
                  class="task-title"
                  :href="`/api/animation/${job.id}/video`"
                  target="_blank"
                  rel="noreferrer"
                  :title="job.prompt || ''"
                >{{ job.prompt || '（没有描述）' }}</a>
                <span v-else class="task-title" :title="job.prompt || ''">
                  {{ job.prompt || '（没有描述）' }}
                </span>
                <span v-if="job.renderer === 'story'" class="task-tag">剧情 MV</span>
                <select
                  class="task-quality-pick"
                  :value="job.quality === 'standard' ? 'standard' : 'fast'"
                  :disabled="taskPanel.busy === job.id"
                  title="换画质会按新画质重渲（项目内容不变）"
                  @change="rerenderTask(job.id, $event.target.value)"
                >
                  <option value="fast">720p</option>
                  <option value="standard">1080p</option>
                </select>
                <button
                  class="task-del"
                  :disabled="taskPanel.busy === job.id"
                  title="删除这个任务和成片"
                  @click="deleteTask(job.id)"
                >
                  ×
                </button>
              </div>
              <div class="task-meta">
                <template v-if="job.stage === 'awaiting_confirmation'">
                  <button class="task-review" @click="openReview(job)">看分镜/试片</button>
                  <button
                    class="task-confirm"
                    :disabled="taskPanel.busy === job.id"
                    title="确认后渲全片（24 小时不确认会自动清理）"
                    @click="confirmJob(job.id)"
                  >确认出片</button>
                </template>
                <span
                  class="task-stage"
                  :class="{
                    'is-done': job.stage === 'done',
                    'is-failed': job.stage === 'failed' || job.stale,
                  }"
                >{{ stageLabel(job) }}</span>
                <template v-if="job.stage !== 'done' && job.stage !== 'failed'">
                  <span class="task-progress">
                    <i :style="{ width: Math.max(2, Math.round((job.progress || 0) * 100)) + '%' }"></i>
                  </span>
                  <span class="task-percent">{{ Math.round((job.progress || 0) * 100) }}%</span>
                </template>
              </div>
              <p v-if="job.error" class="task-error">{{ job.error }}</p>
            </li>
          </ul>
          <p v-if="bucket.key === 'failed'" class="task-hint">
            失败任务 6 小时后自动清掉；想现在删就点删除。
          </p>
        </div>
      </aside>

      <!-- 分镜/试片确认：剧情 MV 卡在这里，用户看画面再决定渲不渲全片 -->
      <div v-if="review.open" class="review-mask" @click.self="closeReview">
        <div class="review-card">
          <header class="review-head">
            <div>
              <strong>分镜与试片</strong>
              <span class="review-title">{{ review.job?.prompt || '' }}</span>
              <span v-if="review.job?.revisions?.length" class="review-count">
                已改 {{ review.job.revisions.length }} 版
              </span>
            </div>
            <div class="review-tools">
              <a
                v-if="review.job"
                :href="`/api/animation/${review.job.id}/storyboard`"
                target="_blank"
                rel="noreferrer"
              >新窗口打开分镜</a>
              <button class="review-close" @click="closeReview">×</button>
            </div>
          </header>
          <div class="review-body">
            <div class="review-figure">
              <img
                v-if="review.job && review.job.has_preview"
                class="review-sheet"
                :src="`/api/animation/${review.job.id}/preview?v=${review.stamp}`"
                alt="试片：4 张接触片"
              />
              <p v-else class="review-empty">还没有试片图（任务可能还在渲）</p>
            </div>
            <pre class="review-text">{{ review.text || '正在读分镜…' }}</pre>
          </div>
          <footer class="review-foot">
            <div class="review-revise">
              <textarea
                v-model="review.note"
                class="review-note"
                rows="1"
                :disabled="review.busy"
                placeholder="要改哪里？比如「车站换成雨夜、主角再小一点」——会重写场景并重渲试片"
              ></textarea>
              <button
                class="review-apply"
                :disabled="review.busy || !review.note.trim()"
                @click="reviseReview"
              >{{ review.busy ? '重写中…' : '让管理员改这版' }}</button>
            </div>
            <button class="review-cancel" @click="closeReview">关闭</button>
            <button
              class="primary"
              :disabled="!review.job || taskPanel.busy === review.job.id"
              @click="confirmReview"
            >确认出片</button>
          </footer>
        </div>
      </div>
    </main>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'

import AnimationCard from '../components/AnimationCard.vue'
import WorkflowPanel from '../components/WorkflowPanel.vue'
import { useApp } from '../stores/app.js'

// 一次拿全部应用状态与动作；模板里直接写名字
const {
  MAX_IMAGES,
  MAX_IMAGE_BYTES,
  NAME_KEY,
  LAST_SHELF_KEY,
  view,
  health,
  error,
  myName,
  books,
  loadingBooks,
  uploading,
  activeBook,
  characters,
  activeCharacter,
  chatInput,
  isLoading,
  chatContainer,
  textareaRef,
  pendingImages,
  pendingAssets,
  conversations,
  editor,
  status,
  group,
  visibleGroupMessages,
  groupContainer,
  shelves,
  uploadShelfId,
  groupInfo,
  mergePanel,
  MEMBER_COLS,
  MEMBER_ROWS,
  merge,
  verifying,
  currentMessages,
  loadHealth,
  loadBooks,
  booksOfShelf,
  schedulePoll,
  handleUpload,
  retryBook,
  removeBook,
  createShelf,
  renameShelf,
  removeShelf,
  openShelfChat,
  enterGroup,
  mode,
  modeLabel,
  toggleMode,
  taskWidthPx,
  restoreTaskWidth,
  resetTaskWidth,
  startTaskResize,
  clearAllTasks,
  cleanupTasks,
  lyricForm,
  pickLyricsFile,
  pickAudioFile,
  pickStoryboardFile,
  startLyricJob,
  confirmTask,
  deleteTask,
  rerenderTask,
  setTaskQuality,
  restoreTaskQuality,
  loadTasks,
  ensureTaskPolling,
  runningTasks,
  taskPanel,
  newConversation,
  switchConversation,
  deleteConversation,
  restoreSidebarWidth,
  startSidebarResize,
  resetSidebarWidth,
  sidebarWidthPx,
  openBook,
  goShelf,
  backToGroup,
  openChat,
  loadChatHistory,
  newChat,
  removeCharacter,
  openEditor,
  closeEditor,
  closeStatus,
  openStatus,
  openMemberStatus,
  mergeCandidates,
  openMergePicker,
  confirmMerge,
  unmergeChild,
  toggleMemberStatus,
  crawlAvatars,
  verifyBook,
  parsePersonality,
  saveCharacter,
  tokenStorageKey,
  onNameChange,
  ensureToken,
  refreshToken,
  handleKeydown,
  handleFileSelect,
  scrollToBottom,
  sendMessage,
  fetchChat,
  readStream,
  handleGroupKeydown,
  scrollGroupBottom,
  groupTokenKey,
  ensureGroupToken,
  loadGroupMembers,
  openGroup,
  loadGroupHistory,
  turnToGroupMessage,
  clearGroupHistory,
  openGroupInfo,
  loadMergeCandidates,
  resolveMerge,
  closeGroupInfo,
  visibleMembers,
  hasMoreMembers,
  saveGroupTitle,
  toggleMute,
  parseLocalMentions,
  sendGroupMessage,
  readGroupStream,  avatarSrc,
  formatCount,
  formatTime,
  groupMentionText,
  memberStateText,
  statusText,
  renderMarkdown,
} = useApp()

//: 宽度只由「拖动」决定。
//: 曾经试过"悬停自动加宽"，但加宽会把分界线推到鼠标左边 ->
//: mouseleave -> 缩回 -> 分界线又回到鼠标下 -> mouseenter -> 无限震荡。
//: 悬停只做高亮反馈（纯视觉，不动尺寸），改宽交给拖动。
const sidebarStyle = computed(() => {
  const px = sidebarWidthPx()
  if (!px) return {}
  return {
    width: px,
    transition: group.sidebarDragging ? 'none' : 'width 0.16s ease'
  }
})

//: 任务状态中文名（模板里只显示中文，不再把内部 stage 暴露给用户）
const STAGE_LABELS = {
  queued: '排队中',
  scaffold: '搭项目',
  storyboard: '写分镜',
  awaiting_confirmation: '等确认出片',
  render: '逐帧渲染',
  encode: '编码',
  done: '完成',
  failed: '失败'
}

function onStoryboardSelect(event) {
  const files = Array.from(event.target.files || [])
  for (const file of files) pickStoryboardFile(file)
  event.target.value = ''
}

function stageLabel(job) {
  if (job.stale) return '已中断'
  return STAGE_LABELS[job.stage] || job.stage || '未知'
}

const currentConversationTitle = computed(() => {
  const conv = group.conversations.find((item) => item.id === group.conversationId)
  return conv?.title || '当前对话'
})

//: 任务按状态分组：进行中 / 已完成 / 失败，不再一锅炖
const taskBuckets = computed(() => {
  const awaiting = []
  const active = []
  const done = []
  const failed = []
  for (const job of taskPanel.jobs) {
    if (job.stage === 'failed') failed.push(job)
    else if (job.stage === 'done') done.push(job)
    else if (job.stage === 'awaiting_confirmation') awaiting.push(job)
    else active.push(job)
  }
  return [
    { key: 'awaiting', label: '待确认', jobs: awaiting },
    { key: 'active', label: '进行中', jobs: active },
    { key: 'done', label: '已完成', jobs: done },
    { key: 'failed', label: '失败', jobs: failed }
  ].filter((bucket) => bucket.jobs.length)
})

//: 批量删除选中的任务 id（工作流任务和渲染任务共用一套勾选）
const selectedIds = ref([])

const allSelected = computed(
  () => taskPanel.jobs.length > 0 && selectedIds.value.length === taskPanel.jobs.length
)

function toggleSelect(id, checked) {
  const list = selectedIds.value.filter((item) => item !== id)
  if (checked) list.push(id)
  selectedIds.value = list
}

function toggleSelectAll(checked) {
  selectedIds.value = checked ? taskPanel.jobs.map((job) => job.id) : []
}

//: 清理垃圾数据：孤儿 checkpoint / 工作区残留 / 孤儿素材
async function sweepGarbage() {
  taskPanel.busy = 'sweep'
  taskPanel.error = ''
  try {
    const result = await api('/api/workflow/sweep', { method: 'POST' })
    const freed = Number(result?.freed_mb || 0)
    const threads = Number(result?.checkpoints?.removed_threads || 0)
    const files = Number(result?.workspace?.removed || 0)
      + Number(result?.assets?.removed || 0)
    const parts = []
    if (threads) parts.push(`${threads} 个断点`)
    if (files) parts.push(`${files} 个临时文件`)
    taskPanel.error = parts.length
      ? `已清理 ${parts.join('、')}，释放 ${freed.toFixed(1)} MB`
      : '没有需要清理的数据'
    await loadTasks()
  } catch (failure) {
    taskPanel.error = failure.message
  } finally {
    taskPanel.busy = ''
  }
}

async function deleteSelected() {
  const ids = [...selectedIds.value]
  if (!ids.length) return
  taskPanel.busy = 'bulk'
  taskPanel.error = ''
  try {
    // 工作流任务走批量接口（连文件一起删），渲染任务逐个走动画接口
    const flowIds = ids.filter((id) => String(id).startsWith('wf_'))
    const jobIds = ids.filter((id) => !String(id).startsWith('wf_'))
    if (flowIds.length) {
      await api('/api/workflow/bulk-delete', {
        method: 'POST',
        body: JSON.stringify({ ids: flowIds }),
      })
    }
    for (const jobId of jobIds) {
      await api(`/api/animation/${jobId}`, { method: 'DELETE' }).catch(() => null)
    }
    selectedIds.value = []
    await loadTasks()
  } catch (failure) {
    taskPanel.error = failure.message
  } finally {
    taskPanel.busy = ''
  }
}

//: 分镜/试片预览弹层：剧情 MV 渲全片前先让人看画面
const review = ref({ open: false, job: null, text: '', stamp: Date.now(), note: '', busy: false })

async function openReview(job) {
  review.value = { open: true, job, text: '', stamp: Date.now(), note: '', busy: false }
  try {
    const response = await fetch(`/api/animation/${job.id}/storyboard`)
    review.value.text = response.ok ? await response.text() : '分镜还没生成好，稍后再看。'
  } catch (error) {
    review.value.text = `读分镜失败：${error?.message || error}`
  }
}

function closeReview() {
  review.value = { open: false, job: null, text: '', stamp: Date.now(), note: '', busy: false }
}

//: 改一版：把修改意见交给场景作者重写，等任务回到「待确认」再刷新试片
async function reviseReview() {
  const job = review.value.job
  const note = (review.value.note || '').trim()
  if (!job || !note || review.value.busy) return
  review.value.busy = true
  review.value.text = '正在按修改重写场景、重渲试片…'
  try {
    const response = await fetch(`/api/animation/${job.id}/revise`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ note }),
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok || data.ok === false) {
      review.value.text = data.error || '修改没提交上'
      return
    }
    await waitForRevision(job.id)
  } catch (error) {
    review.value.text = `修改失败：${error?.message || error}`
  } finally {
    review.value.busy = false
  }
}

async function waitForRevision(jobId) {
  for (let i = 0; i < 80; i++) {
    await new Promise((resolve) => setTimeout(resolve, 3000))
    try {
      const status = await (await fetch(`/api/animation/${jobId}`)).json()
      if (status.stage === 'awaiting_confirmation') {
        const story = await (await fetch(`/api/animation/${jobId}/storyboard`)).text()
        review.value = {
          open: true,
          job: { ...review.value.job, ...status },
          text: story,
          stamp: Date.now(),
          note: '',
          busy: false,
        }
        await loadTasks()
        return
      }
      if (status.stage === 'failed') {
        review.value.text = `改这一版失败了：${status.error || '未知原因'}`
        return
      }
    } catch (error) {
      // 网络抖动就再等一轮
    }
  }
  review.value.text = '改版还在跑（超过 4 分钟），稍后到任务栏点「看分镜/试片」再看。'
}

async function confirmJob(jobId) {
  await confirmTask(jobId)
  closeReview()
}

async function confirmReview() {
  if (!review.value.job) return
  await confirmJob(review.value.job.id)
}

//: 「＋素材」展开状态（默认收起，任务卡只露名称 + 画质）
const lyricAttachOpen = ref(false)

onMounted(() => {
  restoreSidebarWidth()
  restoreTaskWidth()
  restoreTaskQuality()
  loadTasks().then(() => {
    // 打开页面时如果有任务在跑，自己开始轮询
    if (runningTasks().length) ensureTaskPolling()
  })
})
</script>
