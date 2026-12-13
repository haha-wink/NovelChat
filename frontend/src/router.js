/** 页面路由：书架 / 群聊 / 群聊信息 / 单聊。
 *
 * 四条路径各自独立，刷新、直达链接都能恢复到对应页面：
 *   /                        书架
 *   /group/:shelfId          群聊
 *   /group/:shelfId/info     群聊信息（成员、合并、标题）
 *   /chat/:characterId       单聊
 *
 * 注意：页面组件本身不读路由参数，状态仍由 stores/app.js 统一持有；
 * 路由只是「当前该显示哪一页」的事实来源，由 app.js 的 afterEach 同步到 view。
 */

import { createMemoryHistory, createRouter, createWebHistory } from 'vue-router'

export const router = createRouter({
  // SSR / 渲染冒烟测试里没有 window，退化成内存路由（不影响浏览器行为）
  history: typeof window === 'undefined' ? createMemoryHistory() : createWebHistory(),
  routes: [
    // 页面用动态 import：store → router 的依赖不会把 .vue 静态拖进 Node 环境
    // （group-stream.test.mjs 这种纯 Node 测试要能直接加载 store），同时天然分包。
    { path: '/', name: 'shelf', component: () => import('./pages/ShelfPage.vue') },
    { path: '/group/:shelfId', name: 'group', component: () => import('./pages/GroupChatPage.vue') },
    {
      path: '/group/:shelfId/info',
      name: 'group-info',
      component: () => import('./pages/GroupInfoPage.vue')
    },
    {
      path: '/chat/:characterId',
      name: 'chat',
      component: () => import('./pages/CharacterChatPage.vue')
    },
    // 未知路径回书架，避免刷新一个旧链接看到白屏
    { path: '/:pathMatch(.*)*', redirect: '/' }
  ]
})

/** 安全跳转：目标与当前一致时不重复 push（vue-router 会刷警告）。 */
export function goto(location) {
  const current = router.currentRoute.value
  const sameName = current.name === location.name
  const sameParams =
    String(current.params?.shelfId ?? '') === String(location.params?.shelfId ?? '') &&
    String(current.params?.characterId ?? '') === String(location.params?.characterId ?? '')
  if (sameName && sameParams) return Promise.resolve()
  return router.push(location).catch(() => {})
}