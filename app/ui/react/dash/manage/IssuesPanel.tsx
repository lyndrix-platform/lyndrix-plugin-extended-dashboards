// The problems panel next to the editor: what the last check of the text in
// the editor found, errors apart from warnings, each one a jump to its line.
import React from 'react'
import { useTranslation } from 'react-i18next'
import type { DocIssue, ValidateBody } from '../types'
import { MIcon } from './icons'
import { IssueText } from './IssueText'
import { severityOf, splitIssues } from './issues'
import { useNumber } from './ui'

export interface IssuesPanelProps {
  /** `pending`: a check is on its way or waiting for the typing to stop */
  phase: 'idle' | 'pending' | 'done' | 'unreachable'
  /** what the last check (or a refused save) reported */
  issues: readonly DocIssue[]
  /** the last check belongs to the text that is in the editor right now */
  current: boolean
  hasResult: boolean
  summary?: ValidateBody['summary']
  kind: 'dashboard' | 'access' | 'legacy'
  onJump: (issue: DocIssue) => void
  onRetry: () => void
  /** a save was refused with these issues and nothing was stored */
  refused?: boolean
}

function IssueRow({ issue, onJump }: { issue: DocIssue; onJump: (issue: DocIssue) => void }) {
  const { t } = useTranslation('extended_dashboards')
  const severity = severityOf(issue)
  const place = issue.line != null ? t('dash.manage.issues.at', { line: issue.line, column: issue.column ?? 1 }) : t('dash.manage.issues.no_line')
  const body = (
    <>
      <span className={`ed-mg-issue__ic ed-mg-issue__ic--${severity}`}>
        <MIcon name={severity === 'error' ? 'error_shape' : 'warning_shape'} size={16} />
      </span>
      <span className="ed-mg-issue__text">
        <span className="ed-mg-issue__msgwrap">
          <span className="ed-mg-sr">{t(severity === 'error' ? 'dash.manage.issues.error' : 'dash.manage.issues.warning')}: </span>
          <IssueText issue={issue} />
        </span>
        <span className="ed-mg-issue__meta">
          <span className="ed-num">{place}</span>
          {issue.path && <code>{issue.path}</code>}
          {issue.code && <span className="ed-mg-code-chip">{issue.code}</span>}
        </span>
      </span>
    </>
  )
  if (issue.line == null) return <li className="ed-mg-issue">{body}</li>
  return (
    <li>
      <button type="button" className="ed-mg-issue ed-mg-issue--jump" onClick={() => onJump(issue)} title={t('dash.manage.issues.jump')}>
        {body}
      </button>
    </li>
  )
}

export function IssuesPanel({ phase, issues, current, hasResult, summary, kind, onJump, onRetry, refused }: IssuesPanelProps) {
  const { t } = useTranslation('extended_dashboards')
  const number = useNumber()
  const { errors, warnings } = React.useMemo(() => splitIssues(issues), [issues])
  const undeclared = warnings.some((w) => w.code === 'permission_undeclared')

  let head: React.ReactNode
  if (phase === 'unreachable' && !hasResult) {
    head = (
      <p className="ed-mg-status ed-mg-status--warn">
        <MIcon name="wifi_off" size={16} />
        <span>{t('dash.manage.issues.unreachable')}</span>
        <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm ed-btn" onClick={onRetry}>{t('dash.manage.issues.recheck')}</button>
      </p>
    )
  } else if (!hasResult) {
    head = (
      <p className="ed-mg-status">
        <MIcon name="progress" size={16} className="ed-spin" />
        <span>{t('dash.manage.issues.checking')}</span>
      </p>
    )
  } else if (errors.length) {
    head = (
      <p className={`ed-mg-status ed-mg-status--bad${current ? '' : ' ed-mg-status--old'}`}>
        <MIcon name="error_shape" size={16} />
        <span>
          {refused && !current ? t('dash.manage.issues.refused', { count: errors.length }) : t('dash.manage.issues.errors', { count: errors.length })}
          {warnings.length > 0 && <>, {t('dash.manage.issues.warnings', { count: warnings.length })}</>}
        </span>
      </p>
    )
  } else if (current) {
    head = (
      <p className="ed-mg-status ed-mg-status--ok">
        <MIcon name="check_circle" size={16} />
        <span>
          {t('dash.manage.issues.clean')}
          {warnings.length > 0 && <>, {t('dash.manage.issues.warnings', { count: warnings.length })}</>}
        </span>
      </p>
    )
  } else {
    head = (
      <p className="ed-mg-status">
        <MIcon name="progress" size={16} className="ed-spin" />
        <span>{t('dash.manage.issues.checking')}</span>
      </p>
    )
  }

  const stale = hasResult && !current && phase !== 'unreachable'
  const showSummary = current && !errors.length && summary
  return (
    <section className="lx-card ed-mg-panel" aria-labelledby="ed-mg-issues-h">
      <h2 className="ed-mg-panel__h" id="ed-mg-issues-h">{t('dash.manage.issues.title')}</h2>
      <div aria-live="polite">{head}</div>
      {phase === 'unreachable' && hasResult && (
        <p className="ed-mg-quiet">
          {t('dash.manage.issues.unreachable_short')}{' '}
          <button type="button" className="ed-mg-linkbtn" onClick={onRetry}>{t('dash.manage.issues.recheck')}</button>
        </p>
      )}
      {stale && <p className="ed-mg-quiet">{t('dash.manage.issues.rechecking')}</p>}
      {showSummary && (kind === 'dashboard' ? summary.id !== undefined : summary.permissions !== undefined) && (
        <p className="ed-mg-quiet">
          {kind === 'dashboard'
            ? t('dash.manage.issues.summary_dashboard', { title: summary.title ?? '', id: summary.id ?? '', views: number.format(summary.views ?? 0), cards: number.format(summary.cards ?? 0) })
            : t('dash.manage.issues.summary_access', { permissions: number.format(summary.permissions ?? 0), roles: number.format(summary.roles ?? 0) })}
        </p>
      )}
      {errors.length > 0 && (
        <>
          <h3 className="ed-mg-panel__sub">{t('dash.manage.issues.errors_head', { count: errors.length })}</h3>
          <ul className={`ed-mg-issues${stale ? ' ed-mg-issues--old' : ''}`}>
            {errors.map((issue, i) => <IssueRow key={`e${i}`} issue={issue} onJump={onJump} />)}
          </ul>
        </>
      )}
      {warnings.length > 0 && (
        <>
          <h3 className="ed-mg-panel__sub">{t('dash.manage.issues.warnings_head', { count: warnings.length })}</h3>
          <ul className={`ed-mg-issues${stale ? ' ed-mg-issues--old' : ''}`}>
            {warnings.map((issue, i) => <IssueRow key={`w${i}`} issue={issue} onJump={onJump} />)}
          </ul>
          {undeclared && <p className="ed-mg-quiet">{t('dash.manage.issues.undeclared_explain')}</p>}
        </>
      )}
    </section>
  )
}
