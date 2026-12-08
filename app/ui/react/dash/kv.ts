// Two tiny external stores read with useSyncExternalStore. No React import:
// the stores are plain objects and can be tested in Node.

export type Listener = () => void

/** Values by key; a listener hears only the key it subscribed to. */
export class KeyedStore<T> {
  private values = new Map<string, T>()
  private listeners = new Map<string, Set<Listener>>()

  get = (key: string): T | undefined => this.values.get(key)

  subscribe = (key: string, listener: Listener): (() => void) => {
    let set = this.listeners.get(key)
    if (!set) this.listeners.set(key, (set = new Set()))
    set.add(listener)
    return () => {
      set!.delete(listener)
      if (!set!.size) this.listeners.delete(key)
    }
  }

  /** `undefined` removes the key. Listeners run only when something changed. */
  set(key: string, value: T | undefined): void {
    if (value === undefined) {
      if (!this.values.delete(key)) return
    } else {
      if (Object.is(this.values.get(key), value)) return
      this.values.set(key, value)
    }
    this.listeners.get(key)?.forEach((listener) => listener())
  }

  keys(): string[] {
    return [...this.values.keys()]
  }

  clear(): void {
    for (const key of this.keys()) this.set(key, undefined)
  }
}

/** One value for everyone. */
export class ValueStore<T> {
  private listeners = new Set<Listener>()
  constructor(private value: T) {}
  get = (): T => this.value
  subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  set(value: T): void {
    if (Object.is(value, this.value)) return
    this.value = value
    this.listeners.forEach((listener) => listener())
  }
}
