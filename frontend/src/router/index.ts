import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import FireControlDashboard from '@/views/FireControlDashboard.vue'
import BurnAttributionView from '@/views/BurnAttributionView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/dashboard', name: 'dashboard', component: FireControlDashboard },
    // 过火评估归属定位与接手补报专席：必须放在 /:moduleKey 兜底路由之前。
    { path: '/burn-attribution', name: 'burn-attribution', component: BurnAttributionView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
