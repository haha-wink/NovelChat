// 临时 SSR 冒烟：灌入假数据后把四个视图 + 三个浮层各渲染一遍。
// 模板里任何未定义绑定、null 解引用都会在这里直接抛错。
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'

import App from '../src/App.vue'
import { router } from '../src/router.js'
import { useApp } from '../src/stores/app.js'

const character = {
  id: 'char_1',
  name: '沈砚',
  role: '剑客',
  avatar: '🗡️',
  avatar_url: '',
  aliases: ['小沈'],
  personality: ['冷淡'],
  speech_style: '简短',
  background: '出身寒门',
  source: 'novel',
  appearances: 12,
  is_user_persona: false
}
const member = {
  character_id: 'char_1',
  name: '沈砚',
  avatar: '🗡️',
  avatar_url: '',
  status: 'online',
  state: 'idle',
  muted: false
}

function seed(app) {
  app.health.value = {
    api_key_configured: true,
    rag: { backend: 'vector', model_exists: true, model_path: 'models/bge' }
  }
  app.shelves.value = [{ id: 'shelf_1', title: '龙族大家庭', book_count: 2, character_count: 3 }]
  app.books.value = [{
    id: 'book_1', title: '龙族Ⅰ', shelf_id: 'shelf_1', status: 'ready',
    character_count: 3, char_count: 318602, progress: 100, stage: '完成'
  }]
  app.uploadShelfId.value = 'shelf_1'
  app.setMode('work')   // 渲染工作模式下的开关状态

  app.group.shelfId = 'shelf_1'
  app.group.shelfTitle = '龙族大家庭'
  app.group.members = [member]
  const tinyPng =
    'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='

  app.group.messages = [
    { kind: 'user', content: '给你看张图', images: [tinyPng], at: '2026-11-11T10:30:00+08:00' },
    { kind: 'system', content: '系统提示' },
    {
      kind: 'character', character_id: 'char_1', name: '沈砚', avatar: '🗡️',
      avatar_url: '', content: '嗯。', mentions: ['苏晚'], typing: false,
      sticker: { url: 'https://example.com/a.svg', emoji: '😀' }
    }
  ]

  app.groupInfo.title = '龙族大家庭'
  app.mergePanel.pairs = [{
    left: { id: 'a', name: '诺诺', role: '', book_id: 'b1', appearances: 3 },
    right: { id: 'b', name: '陈墨瞳', role: '', book_id: 'b2', appearances: 5 },
    score: '0.62',
    common: ['路明非']
  }]
  app.mergePanel.learned = 7

  // 技能起了动画任务：群里应该出现一张卡片
  app.group.messages.push({
    kind: 'animation', jobId: 'anim_deadbeef', prompt: '星空下的小人', content: ''
  })
  app.group.messages.push({
    kind: 'character', name: '测试角色', avatar: '🙂', content: '动画已经在做了。'
  })
  app.conversations['c1'] = app.conversations['c1'] || { messages: [] }
  if (app.conversations['c1']) {
    app.conversations['c1'].messages.push({
      kind: 'animation', jobId: 'anim_deadbeef', prompt: '星空下的小人', content: ''
    })
  }

  // 右侧任务栏：两个任务（一个完成、一个在渲染）
  app.taskPanel.jobs = [
    { id: 'anim_aaaaaaaaaa', prompt: '星空下的小人', stage: 'done',
      video: '/api/animation/anim_aaaaaaaaaa/video', created_at: '2026-11-15T17:00:00' },
    { id: 'anim_bbbbbbbbbb', prompt: '下雨的街道', stage: 'render',
      video: '', created_at: '2026-11-15T17:05:00' }
  ]
  app.taskPanel.stats = { count: 2, total_mb: 25.4 }
  app.taskPanel.loading = false

  // 待发送的歌词/配乐标签
  const assetList = app.pendingAssets?.value || app.pendingAssets
  assetList.length = 0
  assetList.push({ kind: 'lyrics', path: '/tmp/a.lrc', name: '旧车站.lrc' })

  app.skillPanel.loaded = true
  app.skillPanel.checked = 7
  app.skillPanel.ok = true
  app.skillPanel.skills = [
    { name: 'comfort', description: '接住情绪', modes: ['chat'], available: true, missing: [] },
    { name: 'animation', description: '做动画', modes: ['work'], available: false,
      missing: ['ffmpeg', 'chrome'] }
  ]
  app.skillPanel.issues = [
    { severity: 'warning', skill: 'writing', field: 'description', message: '没有写 description' }
  ]

  app.activeCharacter.value = character
  app.conversations[character.id] = {
    token: null,
    messages: [
      { role: 'user', content: '你好', at: '2026-11-11T10:30:00+08:00' },
      { role: 'user', content: '', isImage: true, fileName: 'a.png', images: [tinyPng] },
      { role: 'assistant', content: '嗯。', sticker: { url: 'https://example.com/a.svg', emoji: '😀' } },
      { role: 'system', content: '系统' }
    ]
  }
}

export async function renderAll() {
  const app = useApp()
  seed(app)

  const out = {}
  // 页面由路由决定：逐个 push 到目标地址再渲染，键名保持原来的视图名
  const routes = {
    shelf: '/',
    group: '/group/shelf_1',
    groupInfo: '/group/shelf_1/info',
    chat: '/chat/char_1'
  }
  for (const [view, path] of Object.entries(routes)) {
    await router.push(path)
    out[view] = await renderToString(createSSRApp(App).use(router))
  }

  app.merge.open = true
  app.editor.open = true
  app.editor.mode = 'edit'
  app.editor.form.name = '沈砚'
  app.editor.candidates = [{ url: 'https://example.com/1.jpg', source: 'bangumi' }]
  app.status.open = true
  app.status.data = {
    character: {
      ...character,
      book_title: '龙族Ⅰ',
      shelf_title: '龙族大家庭',
      relationships: [{ with: '苏晚', relation: '同门' }]
    },
    status: {
      mood: '平静',
      mood_text: '还好',
      attitude_text: '有点在意',
      turns: 3,
      last_active: '2026-01-01T10:00:00Z',
      presence: '在线',
      merged_children: [{ id: 'c2', name: '小沈' }],
      memory: { total: 9, by_source: { book_1: 9 }, summary: '摘要' }
    },
    member
  }
  out.modals = await renderToString(createSSRApp(App).use(router))

  return out
}

