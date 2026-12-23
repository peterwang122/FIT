import { loadModule } from './viewHarness.mjs'

export const modules = Object.fromEntries(['links', 'main', 'panels', 'series'].map(name => [
  './quantChart/' + name,
  loadModule('components/quantChart/' + name + '.ts')({ 'lightweight-charts': {} }),
]))
