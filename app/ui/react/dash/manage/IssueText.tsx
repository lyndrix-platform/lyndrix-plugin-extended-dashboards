// The text of one issue. The server's messages are English and for logs; the
// screen shows the translation of the issue's `code` as the headline and the
// server's message as a quieter detail line (it names the key, value or limit).
// A code without a translation shows the server's message alone.
import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DocIssue } from '../types'
import { issueTextKey } from './issues'

const NS = 'extended_dashboards'

export function useIssueText(): (issue: Pick<DocIssue, 'code' | 'message'>) => { headline: string; detail: string | null } {
  const { t, i18n } = useTranslation(NS)
  return React.useCallback((issue) => {
    const key = issue.code ? issueTextKey(issue.code) : ''
    if (key && i18n.exists(key, { ns: NS })) {
      return { headline: t(key), detail: issue.message && issue.message !== t(key) ? issue.message : null }
    }
    return { headline: issue.message, detail: null }
  }, [t, i18n])
}

/** Headline, then the detail line below it. */
export function IssueText({ issue, className = 'ed-mg-issue__msg' }: { issue: Pick<DocIssue, 'code' | 'message'>; className?: string }) {
  const text = useIssueText()(issue)
  return (
    <>
      <span className={className}>{text.headline}</span>
      {text.detail && <span className="ed-mg-issue__detail">{text.detail}</span>}
    </>
  )
}
