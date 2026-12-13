import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from '../stores/auth'
import { pinia } from '../stores'

const AccountView = () => import('../views/AccountView.vue')
const BankLiquidityView = () => import('../views/BankLiquidityView.vue')
const HomeView = () => import('../views/HomeView.vue')
const LoginView = () => import('../views/LoginView.vue')
const MacroView = () => import('../views/MacroView.vue')
const MarketRegimeView = () => import('../views/MarketRegimeView.vue')
const MarketsView = () => import('../views/MarketsView.vue')
const ProgressView = () => import('../views/ProgressView.vue')
const QuantIndexView = () => import('../views/QuantIndexView.vue')
const QuantSequenceView = () => import('../views/QuantSequenceView.vue')
const QuantStockView = () => import('../views/QuantStockView.vue')
const QuantStrategiesView = () => import('../views/QuantStrategiesView.vue')
const QuantView = () => import('../views/QuantView.vue')
const ResearchView = () => import('../views/ResearchView.vue')
const AshareOutlookResearchView = () => import('../views/AshareOutlookResearchView.vue')
const RiskView = () => import('../views/RiskView.vue')
const Csi1000RiskView = () => import('../views/Csi1000RiskView.vue')
const Csi1000FuturesResearchView = () => import('../views/Csi1000FuturesResearchView.vue')
const VixOptionResearchView = () => import('../views/VixOptionResearchView.vue')
const StocksView = () => import('../views/StocksView.vue')
const TasksManageView = () => import('../views/TasksManageView.vue')
const TasksMonitorView = () => import('../views/TasksMonitorView.vue')
const TasksStrategiesView = () => import('../views/TasksStrategiesView.vue')
const TasksView = () => import('../views/TasksView.vue')

export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', component: LoginView, meta: { public: true } },
    { path: '/account', component: AccountView, meta: { requiresAuth: true } },
    { path: '/', component: HomeView, meta: { requiresAuth: true } },
    { path: '/macro', component: MacroView, meta: { requiresAuth: true } },
    { path: '/macro/bank-liquidity', component: BankLiquidityView, meta: { requiresAuth: true } },
    { path: '/macro/market-regime', component: MarketRegimeView, meta: { requiresAuth: true } },
    { path: '/stocks', component: StocksView, meta: { requiresAuth: true } },
    { path: '/markets', component: MarketsView, meta: { requiresAuth: true } },
    {
      path: '/quant',
      component: QuantView,
      meta: { requiresAuth: true },
      children: [
        { path: '', redirect: '/quant/index' },
        { path: 'index', component: QuantIndexView },
        { path: 'stock', component: QuantStockView },
        { path: 'sequence', component: QuantSequenceView },
        { path: 'strategies', component: QuantStrategiesView },
      ],
    },
    {
      path: '/tasks',
      component: TasksView,
      meta: { requiresAuth: true },
      children: [
        { path: '', redirect: '/tasks/manage' },
        { path: 'manage', component: TasksManageView },
        { path: 'strategies', component: TasksStrategiesView, meta: { requiresRoot: true } },
        { path: 'monitor', component: TasksMonitorView, meta: { requiresRoot: true } },
      ],
    },
    {
      path: '/research',
      component: ResearchView,
      meta: { requiresAuth: true, requiresUser: true },
      children: [
        { path: '', redirect: '/research/vix-options' },
        { path: 'vix-options', component: VixOptionResearchView },
        { path: 'csi1000-futures', component: Csi1000FuturesResearchView },
        { path: 'ashare-outlook', component: AshareOutlookResearchView },
      ],
    },
    {
      path: '/risk',
      component: RiskView,
      meta: { requiresAuth: true, requiresUser: true },
      children: [
        { path: '', redirect: '/risk/csi1000' },
        { path: 'csi1000', component: Csi1000RiskView, props: { indexCode: 'sh000852' } },
        { path: 'hs300', component: Csi1000RiskView, props: { indexCode: 'sh000300' } },
      ],
    },
    { path: '/progress', component: ProgressView, meta: { requiresAuth: true } },
  ],
})

router.beforeEach(async (to) => {
  const authStore = useAuthStore(pinia)
  await authStore.ensureInitialized()

  if (to.meta.requiresAuth && !authStore.isAuthenticated) {
    return {
      path: '/login',
      query: to.fullPath && to.fullPath !== '/login' ? { redirect: to.fullPath } : undefined,
    }
  }

  if (to.meta.requiresRoot && !authStore.isRoot) {
    if (to.path.startsWith('/tasks')) {
      return '/tasks/manage'
    }
    return '/'
  }

  if (to.meta.requiresUser && authStore.isGuest) {
    return '/'
  }

  if (to.path === '/login' && authStore.isAuthenticated) {
    const redirect = typeof to.query.redirect === 'string' && to.query.redirect ? to.query.redirect : '/'
    return redirect
  }

  return true
})
