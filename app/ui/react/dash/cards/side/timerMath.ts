// Pure helpers of the timer card.
export const PRESET_MINUTES = [5, 10, 15, 30]
export const MAX_CUSTOM_MINUTES = 24 * 60

/** Steps of the custom timer: fine at first, coarser for long ones. */
export function stepMinutes(value: number, up: boolean): number {
  const at = up ? value : value - 1
  const step = at < 10 ? 1 : at < 60 ? 5 : at < 180 ? 15 : 60
  return Math.min(MAX_CUSTOM_MINUTES, Math.max(1, value + (up ? step : -step)))
}

type Translate = (key: string, options?: Record<string, unknown>) => string

/** "20 min", "2 h", "1 h 30 min" */
export function durationText(minutes: number, t: Translate): string {
  if (minutes < 60) return t('timers.preset', { minutes })
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? t('timers.hours_minutes', { hours, minutes: rest }) : t('timers.hours', { hours })
}
