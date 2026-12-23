import assert from 'node:assert/strict'
import test from 'node:test'
import { modules } from './chartModules.mjs'

const { createPanelWriter } = modules['./quantChart/panels']
const { updateMainChart } = modules['./quantChart/main']
const { createChartLinks } = modules['./quantChart/links']
const time = '2026-01-05'
const bar = { time, open: 1, high: 3, low: 1, close: 2 }

function series() {
  return {
    writes: [], styles: [],
    setData(data) { this.writes.push(data) },
    applyOptions(options) { this.styles.push(options) },
  }
}

test('overlay changes only redraw affected lines and keep timeline anchors stable', () => {
  const values = new Map()
  const writer = createPanelWriter(values)
  const main = { candles: series(), ma: [series()], boll: [series(), series(), series()], anchors: [series()] }
  const line = value => ({ data: [{ time, value }] })
  const payload = { ma: [line(2)], boll: { upper: line(3), middle: line(2), lower: line(1) } }
  updateMainChart(writer, main, [bar], payload, 'ma')
  updateMainChart(writer, main, [{ ...bar }], { ...payload, ma: [line(3)] }, 'ma')
  assert.equal(main.ma[0].writes.length, 2)
  updateMainChart(writer, main, [bar], payload, 'boll')
  assert.deepEqual(main.ma[0].writes.at(-1), [])
  assert.deepEqual(main.boll.map(item => item.writes.at(-1)[0].value), [3, 2, 1])
  assert.equal(main.candles.writes.length, 1)
  updateMainChart(writer, main, [{ ...bar, close: 3 }], payload, 'boll')
  assert.equal(main.candles.writes.length, 2)
  assert.equal(values.get('main').get(time), 3)
  assert.deepEqual(main.anchors[0].writes, [[{ time }]])
})

test('a change in the middle of history, zero, gaps, colour and new series remain observable', () => {
  const values = new Map()
  const writer = createPanelWriter(values)
  const points = value => [{ time: '2026-01-04', value: 1 }, { time, value }, { time: '2026-01-06', value: 2 }]
  const metric = series()
  writer.line(metric, points(null), 'emotion', 'red')
  assert.deepEqual(metric.writes[0][1], { time })
  writer.line(metric, points(0), 'emotion', 'red')
  writer.line(metric, points(0), 'emotion', 'blue')
  assert.equal(metric.writes.length, 2)
  assert.equal(metric.styles.length, 2)
  assert.equal(values.get('emotion').get(time), 0)
  const replacement = series()
  writer.line(replacement, points(0), 'emotion')
  assert.equal(replacement.writes.length, 1)
  const hist = series()
  for (const color of ['red', 'red', 'blue']) writer.histogram(hist, [{ time, value: 2, color }])
  assert.equal(hist.writes.length, 2)
  const ref = series()
  const bars = [bar]
  for (const level of [0, 0, 1]) writer.reference(ref, bars, level)
  assert.deepEqual(ref.writes, [[{ time, value: 0 }], [{ time, value: 1 }]])
  const vix = series()
  writer.quotes('vix', vix, [{ ...bar, trade_date: time, close: null }])
  writer.quotes('vix', vix, [{ ...bar, trade_date: time, open: null, close: 1 }])
  assert.equal(values.get('vix').get(time), 1)
  writer.quotes('vix', vix, [{ ...bar, trade_date: time }])
  assert.deepEqual(vix.writes, [[{ time }], [bar]])
  assert.equal(values.get('vix').get(time), 2)
})

test('crosshair and range linking stop before highlights and charts are disposed', () => {
  const log = []
  const crosshairs = {}
  let range
  const makeChart = key => ({
    timeScale: () => ({
      subscribeVisibleLogicalRangeChange(fn) { range = fn },
      unsubscribeVisibleLogicalRangeChange(fn) { assert.equal(fn, range); log.push('range off') },
      setVisibleLogicalRange(value) { log.push(['range', key, value]) },
    }),
    subscribeCrosshairMove(fn) { crosshairs[key] = fn },
    unsubscribeCrosshairMove(fn) { assert.equal(fn, crosshairs[key]); log.push(key + ' off') },
    setCrosshairPosition(price, date) { log.push([key, price, date]); crosshairs[key]({ time: date }) },
    clearCrosshairPosition() { log.push(key + ' clear') },
    remove() { log.push(key + ' removed') },
  })
  const charts = { main: makeChart('main'), emotion: makeChart('emotion') }
  const primary = new Map([['main', series()], ['emotion', series()]])
  const values = new Map([['emotion', new Map([[time, 0]])]])
  const links = createChartLinks(charts, primary, values, () => Object.keys(charts),
    date => log.push(['hover', date]), () => log.push('history'))
  for (const key of Object.keys(charts)) links.attachSync(key, charts[key])
  range({ from: 0, to: 8 })
  crosshairs.main({ time })
  crosshairs.main({})
  links.dispose(() => log.push('detach'))
  assert.deepEqual(log, [
    ['range', 'emotion', { from: 0, to: 8 }], 'history',
    ['hover', time], ['emotion', 0, time], ['hover', null], 'emotion clear',
    'main off', 'range off', 'emotion off', 'detach', 'main removed', 'emotion removed',
  ])
  assert.equal(primary.size + values.size + Object.keys(charts).length, 0)
})
