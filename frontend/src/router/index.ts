import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import TracingWorkbench from '@/views/TracingWorkbench.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/tracing', name: 'tracing', component: TracingWorkbench },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
