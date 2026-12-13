import { readFileSync } from 'node:fs'
import { compileFunction } from 'node:vm'
import ts from 'typescript'
import * as vue from 'vue'
import { compileScript, compileTemplate, parse } from 'vue/compiler-sfc'
import * as renderer from 'vue/server-renderer'

// Compile the real TS / Vue setup in memory. Only explicitly supplied imports
// are resolved, so tests cannot accidentally call the live API or mount a chart.
const source = path => readFileSync(new URL('../src/' + path, import.meta.url), 'utf8')

function compile(code) {
  const { outputText } = ts.transpileModule(code, {
    compilerOptions: { target: ts.ScriptTarget.ES2020, module: ts.ModuleKind.CommonJS },
  })
  const run = compileFunction(outputText, ['exports', 'require'])
  return (imports = {}) => {
    const exports = {}
    run(exports, name => {
      if (!Object.hasOwn(imports, name)) throw new Error('Missing offline import ' + name)
      return imports[name]
    })
    return exports
  }
}

export const loadModule = path => compile(source(path))

export function viewSetup(filename, { render = false } = {}) {
  const { descriptor } = parse(source(filename), { filename })
  const script = compileScript(descriptor, { id: 'test' })
  const module = compile(script.content)
  const ssr = render && compile(compileTemplate({
    source: descriptor.template.content, filename, id: 'test', ssr: true, ssrCssVars: [],
    compilerOptions: { bindingMetadata: script.bindings, isTS: true },
  }).code)({ vue, 'vue/server-renderer': renderer }).ssrRender

  return (test, imports, { props = {}, emit = () => {} } = {}) => {
    const scope = vue.effectScope()
    test.after(() => scope.stop())
    const component = module({
      vue: { ...vue, onMounted() {}, onUnmounted() {}, onBeforeUnmount() {} },
      'vue-router': { useRoute: () => ({ query: {} }), useRouter: () => ({}) },
      ...imports,
    }).default
    const defaults = {}
    for (const [key, spec] of Object.entries(component.props ?? {})) {
      if (!spec || !Object.hasOwn(spec, 'default')) continue
      defaults[key] = typeof spec.default === 'function' ? spec.default() : spec.default
    }
    const input = vue.shallowReactive({ ...defaults, ...props })
    const state = scope.run(() => vue.proxyRefs(component.setup(input, { expose() {}, emit })))
    return {
      state,
      props: input,
      html() {
        let text = ''
        ssr(input, chunk => { text += chunk }, null, {}, input, state)
        return text
      },
    }
  }
}
