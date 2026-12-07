// Chunk-side stand-in for ui/Overlays.tsx: the main bundle's copy (entry/expose.ts), never a second one.
const s = (window as unknown as { __lyndrix_edash_shared: import("../entry/expose").Shared }).__lyndrix_edash_shared
export const { Overlays } = s.overlays
