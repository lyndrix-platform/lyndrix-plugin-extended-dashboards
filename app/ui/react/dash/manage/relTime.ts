// Dates for people: "vor 5 Minuten" in the interface language, the absolute
// time as the title. Pure, `now` is passed in.

const MINUTE = 60
const HOUR = 3600
const DAY = 86400

/** Relative text for an epoch-seconds time; older than 30 days it is the date. */
export function relativeTime(epochSeconds: number, nowSeconds: number, lang: string): string {
  // The shared clock ticks every 30 s, so a time a moment ago can look slightly ahead: that is "now".
  const raw = epochSeconds - nowSeconds
  const diff = raw > 0 && raw < 300 ? 0 : raw
  const abs = Math.abs(diff)
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: 'auto' })
  if (abs < 10) return rtf.format(0, 'second')
  if (abs < MINUTE) return rtf.format(Math.round(diff), 'second')
  if (abs < HOUR) return rtf.format(Math.round(diff / MINUTE), 'minute')
  if (abs < DAY) return rtf.format(Math.round(diff / HOUR), 'hour')
  if (abs < 30 * DAY) return rtf.format(Math.round(diff / DAY), 'day')
  return new Intl.DateTimeFormat(lang, { dateStyle: 'medium' }).format(new Date(epochSeconds * 1000))
}

export function absoluteTime(epochSeconds: number, lang: string): string {
  return new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'medium' }).format(new Date(epochSeconds * 1000))
}

export function formatBytes(bytes: number, lang: string): string {
  const number = (value: number, digits: number) => new Intl.NumberFormat(lang, { maximumFractionDigits: digits }).format(value)
  if (bytes < 1024) return `${number(bytes, 0)} B`
  if (bytes < 1024 * 1024) return `${number(bytes / 1024, 1)} KiB`
  return `${number(bytes / 1024 / 1024, 1)} MiB`
}
