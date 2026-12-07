// `pipeline` — tasks in the Jarvis buckets of a Vikunja kanban view. The host
// holds the project ids and the token; the browser gets titles and states
// (`useCardData`).
import React from 'react'
import type { CardDefinition, CardProps } from '../contract'
import { Icon } from '../icons'
import { useCardData } from '../hostApi'
import { useWords } from '../useWords'
import { StaleMark } from './side/Stale'
import { pipelineNote } from './side/status'
import type { PipelineData, PipelineStatus } from './side/status'
import schema from './schemas'

const REFRESH_MS = 30_000
const ICON: Record<PipelineStatus, string> = { waiting: 'notifications', work: 'progress', open: 'circle', review: 'check_circle' }

function Pipeline({ config }: CardProps) {
  const { t } = useWords()
  const { data, fetchedAt, loading, available, error } = useCardData<PipelineData>(config.id, REFRESH_MS)
  const note = data ? pipelineNote(data) : null
  return (
    <div className="ed-pl">
      <h3 className="ed-card__title ed-pl__h">
        <Icon name="account_tree" size={16} />
        <span className="ed-clip">{config.name || t('admin.pipeline')}</span>
        {data && error && <StaleMark fetchedAt={fetchedAt} />}
      </h3>
      {!available ? (
        <div className="ed-sidequiet">{t('dash.side.unavailable')}</div>
      ) : !data ? (
        <div className="ed-sidequiet">{loading ? t('common.loading') : t('admin.pipeline_failed')}</div>
      ) : (
        <div className="ed-pl__list">
          {note && <div className="ed-sidequiet">{note === 'setup' ? t('admin.pipeline_setup') : note === 'failed' ? t('admin.pipeline_failed') : t('dash.pipeline.empty')}</div>}
          {data.tasks.map((task, index) => (
            <div key={`${task.title}-${index}`} className={`ed-pl__task ed-pl__task--${task.status}`}>
              <Icon name={ICON[task.status] ?? 'circle'} size={18} />
              <span className="ed-pl__title ed-clip">{task.title}</span>
              <small className="ed-clip">{t(`admin.status.${task.status}`, { defaultValue: '' })}</small>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export const pipeline: CardDefinition = { component: Pipeline, schema: schema('pipeline'), ownTitle: true, size: () => ({ columns: 6, rows: 5 }) }
