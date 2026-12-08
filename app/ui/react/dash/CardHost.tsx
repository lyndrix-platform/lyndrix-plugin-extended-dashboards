// Draws one card: the chrome (surface, padding, title row), the connector
// notice that replaces a card whose data source has no usable access, and an
// error boundary so one broken card never takes the page down.
import React from 'react'
import { useTranslation } from 'react-i18next'
import { ElementCard } from './ElementCard'
import { useDashboardContext } from './context'
import type { CardDefinition } from './contract'
import { errorTextKey } from './errors'
import { Icon } from './icons'
import { getCard } from './registry'
import { collectEntities, connectorsOf } from './schemaWalk'
import { useConnectors } from './store'
import type { CardConfig, ConnectorAccess } from './types'
import { PackPlaceholder, Placeholder } from './cards/Placeholder'
import { ownerOf } from './packCatalog'
import { usePackStatus } from './packLoader'

/** The first connector this card uses whose access is not `ok`, if any. */
export function blockedConnector(names: readonly string[], list: readonly ConnectorAccess[]): ConnectorAccess | null {
  for (const name of names) {
    const entry = list.find((c) => c.connector === name)
    if (entry && entry.access !== 'ok') return entry
  }
  return null
}

function ConnectorNotice({ access }: { access: ConnectorAccess }) {
  const { t } = useTranslation('extended_dashboards')
  const icon = access.access === 'missing' ? 'key' : access.access === 'personal_required' ? 'lock' : 'cloud_off'
  // A connector's error is a code of the host; show its text, never the raw code.
  const known = access.access === 'unavailable' && access.error ? errorTextKey(access.error, 500) : null
  const second = known && known !== 'dash.errors.generic' ? t(known) : t(`dash.access.${access.access}_hint`, { connector: access.connector })
  return (
    <div className="ed-notice" role="status">
      <Icon name={icon} size={22} />
      <p className="ed-notice__line">{t(`dash.access.${access.access}`)}</p>
      <p className="ed-notice__more">{second}</p>
    </div>
  )
}

function ErrorCard({ type, message, skin }: { type: string; message: string; skin: 'grid' | 'stage' }) {
  const { t } = useTranslation('extended_dashboards')
  return (
    <section className={`ed-card ed-card--error${skin === 'grid' ? ' lx-card' : ''}`} role="alert">
      <div className="ed-notice ed-notice--error">
        <Icon name="error" size={22} />
        <p className="ed-notice__line">{t('dash.card.error', { type })}</p>
        <p className="ed-notice__more ed-mono">{message}</p>
      </div>
    </section>
  )
}

interface BoundaryProps { type: string; skin: 'grid' | 'stage'; resetKey: unknown; children: React.ReactNode }
class Boundary extends React.Component<BoundaryProps, { error: Error | null; key: unknown }> {
  state = { error: null as Error | null, key: this.props.resetKey }
  static getDerivedStateFromError(error: Error) {
    return { error }
  }
  static getDerivedStateFromProps(props: BoundaryProps, state: { error: Error | null; key: unknown }) {
    // A changed configuration (a new document) gives the card another try.
    return props.resetKey !== state.key ? { error: null, key: props.resetKey } : null
  }
  componentDidCatch(error: Error) {
    console.error(`extended-dashboards: card "${this.props.type}" failed`, error)
  }
  render() {
    if (this.state.error) return <ErrorCard type={this.props.type} message={this.state.error.message} skin={this.props.skin} />
    return this.props.children
  }
}

function Card({ config }: { config: CardConfig }) {
  const ctx = useDashboardContext()
  const live = useConnectors()
  const definition: CardDefinition | undefined = getCard(config.type)
  const packStatus = usePackStatus(config.type)
  const refs = React.useMemo(() => (definition ? collectEntities(config, definition.schema) : []), [config, definition])
  const entityIds = React.useMemo(() => refs.map((r) => r.id), [refs])
  const merged = React.useMemo(() => {
    const names = new Set(live.map((c) => c.connector))
    return [...live, ...ctx.connectors.filter((c) => !names.has(c.connector))]
  }, [live, ctx.connectors])
  const blocked = blockedConnector(connectorsOf(refs), merged)
  const readonly = config.readonly || !ctx.canControl

  let body: React.ReactNode
  if (!definition) body = packStatus ? <PackPlaceholder type={config.type} plugin={ownerOf(config.type) ?? ''} status={packStatus} /> : <Placeholder type={config.type} />
  else if (blocked) body = <ConnectorNotice access={blocked} />
  else if (definition.component) body = <definition.component config={config} dashboard={ctx.api} readonly={readonly} />
  else body = <ElementCard element={definition.element!} config={config} entityIds={entityIds} readonly={readonly} />

  const bare = definition?.chrome === false && !blocked
  if (bare) return <div className={`ed-bare ed-card--${config.type} ed-live`} data-card={config.id}>{body}</div>
  const title = config.name && !definition?.ownTitle && !blocked ? config.name : null
  return (
    <section
      className={`ed-card ed-card--${config.type}${ctx.skin === 'grid' ? ' lx-card' : ''}${!definition && packStatus !== 'loading' ? ' ed-card--soon' : ''}${blocked ? ' ed-card--blocked' : ''}`}
      data-card={config.id}
    >
      {title && <h3 className="ed-card__title ed-clip">{title}</h3>}
      <div className="ed-card__body ed-live">{body}</div>
    </section>
  )
}

/** One card of the page, in its own error boundary. */
export function CardHost({ config }: { config: CardConfig }) {
  const ctx = useDashboardContext()
  return (
    <Boundary type={config.type} skin={ctx.skin} resetKey={config}>
      <Card config={config} />
    </Boundary>
  )
}
