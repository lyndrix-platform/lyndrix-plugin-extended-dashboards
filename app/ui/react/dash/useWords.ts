// Translation helpers for cards, built on the shell's react-i18next.
import { useTranslation } from 'react-i18next'
import type { Words } from './format'

/** `t`, the UI language and a `words` lookup for `describeState` (undefined when a key has no text). */
export function useWords() {
  const { t, i18n } = useTranslation('extended_dashboards')
  const words: Words = (key) => (i18n.exists(key, { ns: 'extended_dashboards' }) ? t(key) : undefined)
  return { t, lang: i18n.language, words }
}
