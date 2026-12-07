// Entry of the management chunk (`ui_manage.js`, built by vite.manage.config.ts).
// It registers its root component where the main bundle's loader looks for it.
import { ManagePage } from './ManagePage'

;(window as unknown as Record<string, unknown>).__lyndrix_edash_manage = { ManagePage }
