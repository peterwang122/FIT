import assert from 'node:assert/strict'
import { readdirSync } from 'node:fs'
import test from 'node:test'
import * as routing from 'vue-router'
import { loadModule } from './viewHarness.mjs'

test('lazy routes preserve login, task permission checks, guest gates and deep links', async () => {
  const auth = { ensureInitialized: async () => {}, isAuthenticated: false, isRoot: false, isGuest: false }
  const views = readdirSync(new URL('../src/views/', import.meta.url))
  const { router } = loadModule('router/index.ts')({
    'vue-router': { ...routing, createWebHistory: routing.createMemoryHistory },
    '../stores/auth': { useAuthStore: () => auth }, '../stores': {},
    ...Object.fromEntries(views.map(name => ['../views/' + name, { __esModule: true, default: { name } }])),
  })
  const components = router.getRoutes().map(route => route.components?.default).filter(Boolean)
  assert.equal(new Set(components).size, 24)
  assert.ok(components.every(view => typeof view === 'function'))
  await router.push('/quant/index?strategyId=12')
  assert.equal(router.currentRoute.value.path, '/login')
  assert.equal(router.currentRoute.value.query.redirect, '/quant/index?strategyId=12')
  auth.isAuthenticated = true
  await router.push('/login?redirect=%2Fquant%2Findex%3FstrategyId%3D12&tab=account')
  assert.equal(router.currentRoute.value.fullPath, '/quant/index?strategyId=12')
  await router.push('/tasks/monitor')
  assert.equal(router.currentRoute.value.path, '/tasks/manage')
  auth.isRoot = true
  await router.push('/tasks/monitor')
  assert.equal(router.currentRoute.value.path, '/tasks/monitor')
  auth.isRoot = false
  auth.isGuest = true
  await router.push('/risk/hs300')
  assert.equal(router.currentRoute.value.path, '/')
})
