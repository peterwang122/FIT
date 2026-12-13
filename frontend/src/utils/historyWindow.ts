// Each request owns one cache entry. Releasing it synchronously on abort lets
// A → B → A retry immediately, even if the first transport resolves late.
export async function loadHistoryWindow<T extends { pendingWindowKey: string | null }>(options: {
  cache: Record<string, T>
  key: string
  windowKey: string
  signal: AbortSignal
  apply: (state: T) => void
  fetch: () => Promise<T>
}) {
  const { cache, key, windowKey, signal, apply } = options
  const previous = cache[key]
  if (!previous || previous.pendingWindowKey || signal.aborted) return
  cache[key] = { ...previous, pendingWindowKey: windowKey }
  // Read the reactive proxy back, so the identity check also works with Vue refs.
  const pending = cache[key]
  const release = () => {
    if (cache[key] !== pending) return
    cache[key] = previous
    apply(previous)
  }
  signal.addEventListener('abort', release, { once: true })
  try {
    apply(pending)
    const result = await options.fetch()
    if (cache[key] !== pending || signal.aborted) return
    cache[key] = result
    apply(result)
  } finally {
    signal.removeEventListener('abort', release)
    release()
  }
}
