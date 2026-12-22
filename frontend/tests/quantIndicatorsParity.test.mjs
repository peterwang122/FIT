import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { loadModule } from './viewHarness.mjs'

const { calculateQuantIndicators } = loadModule('utils/quantIndicators.ts')({
  './bearSwing': { BEAR_SWING_FIELDS: [] }, './csi500Swing': { CSI500_SWING_FIELDS: [] },
})
const examples = JSON.parse(readFileSync(new URL('../../backend/tests/fixtures/quant_indicators.json', import.meta.url)))

test('WR and RSI agree with Python for warmup, flat, mixed and zero prices', () => {
  for (const { period, close, wr, rsi } of examples) {
    const candles = close.map((price, i) => ({
      trade_date: '2026-08-0' + (i + 1), close: price, high: price, low: price,
    }))
    const series = calculateQuantIndicators(candles, {
      wr: { period }, rsi: { period }, ma: { periods: [2] }, boll: { period, multiplier: 2 },
      macd: { fast: 2, slow: 3, signal: 2 }, kdj: { period, kSmoothing: 3, dSmoothing: 3 },
    })
    for (const [key, values] of Object.entries({ wr, rsi })) {
      assert.equal(series[key].data.length, values.length)
      values.forEach((expected, i) => {
        const actual = series[key].data[i].value
        if (expected === null) assert.equal(actual, null)
        else assert.ok(typeof actual === 'number' && Math.abs(actual - expected) < 1e-10, key + ' at ' + i)
      })
    }
  }
})
