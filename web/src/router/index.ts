import { createRouter, createWebHistory } from 'vue-router'
import HomeView from '@/views/HomeView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import ManagerLayout from '@/layouts/ManagerLayout.vue'
import ManagerDashboard from '@/views/manager/DashboardView.vue'
import ManagerTickets from '@/views/manager/TicketsView.vue'
import ManagerCoordination from '@/views/manager/CoordinationView.vue'
import ManagerProfile from '@/views/manager/ProfileView.vue'
import BillView from '@/views/BillView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: HomeView },
    {
      path: '/workbench/:role',
      name: 'workbench',
      component: WorkbenchView,
      props: true,
    },
    { path: '/bill', name: 'bill', component: BillView },
    {
      path: '/manager',
      component: ManagerLayout,
      children: [
        { path: '', redirect: { name: 'manager-dashboard' } },
        { path: 'dashboard', name: 'manager-dashboard', component: ManagerDashboard },
        { path: 'analytics', name: 'manager-analytics', component: () => import('@/views/manager/AnalyticsView.vue') },
        { path: 'tickets', name: 'manager-tickets', component: ManagerTickets },
        { path: 'coordination', name: 'manager-coordination', component: ManagerCoordination },
        { path: 'profile', name: 'manager-profile', component: ManagerProfile },
      ],
    },
  ],
})

export default router