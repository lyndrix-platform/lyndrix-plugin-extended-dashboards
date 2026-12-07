// The room popup: light panel, lamps / sockets / scenes, thermostat, speaker,
// sensor values and the shutter panel, in the shared Sheet frame.
import React from 'react'
import { domainOf } from '../../format'
import { useEntity } from '../../hostApi'
import { Sheet } from '../../ui/Sheet'
import type { DashboardApi } from '../../contract'
import { useWords } from '../../useWords'
import { ClimateRow } from './Climate'
import { CoverPanel } from './Covers'
import { LightPanel } from './LightPanel'
import { Media } from './Media'
import { AutoLight, SceneChip, SensorValue, StatusChips, SwitchTile } from './Parts'
import type { RoomItem, RoomSettings } from './config'
import { hasMiddle, valueSensors } from './config'

/** The select entity of the dashboard's mode card, if there is one: scenes of the current mode light up. */
function useHouseMode(dashboard: DashboardApi | undefined): string | null {
  const entity = dashboard?.cards('mode-select').map((card) => card.entity).find((id): id is string => typeof id === 'string') ?? null
  const state = useEntity(entity)
  return !state || state.s === 'unavailable' || state.s === 'unknown' ? null : state.s
}

export function RoomPopup({ room, dashboard, readonly }: { room: RoomSettings; dashboard?: DashboardApi; readonly: boolean }) {
  const { t } = useWords()
  const mode = useHouseMode(dashboard)

  // A room whose main "light" is a plain switch gets a button, not a dimmer.
  const dimmable = !!room.light && domainOf(room.light) === 'light'
  // The panel controls the room's light group, or the single lamp picked via its tune button.
  const fallback = dimmable ? room.light! : null
  const [target, setTarget] = React.useState<string | null>(fallback)
  React.useEffect(() => setTarget(fallback), [fallback])
  const picked = target && target !== fallback ? room.lights.find((item) => item.entity === target) : undefined
  const tune = (entity: string) => setTarget((current) => (current === entity ? fallback : entity))
  const switchables: { item: RoomItem; kind: 'light' | 'switch' }[] = [
    ...(room.light && !dimmable ? [{ item: { entity: room.light, name: room.name }, kind: 'light' as const }] : []),
    ...room.lights.map((item) => ({ item, kind: 'light' as const })),
    ...room.switches.map((item) => ({ item, kind: 'switch' as const })),
  ]
  const values = valueSensors(room)
  const middle = hasMiddle(room, switchables.length)
  const shown = switchables.slice(0, 6)

  return (
    <Sheet title={room.name} icon={room.icon} size="wide">
      <div className="ed-roompop">
        <div className="ed-roombar">
          <div className="ed-roombar__chips"><StatusChips room={room} /></div>
          {room.auto_light && <AutoLight room={room} entity={room.auto_light} readonly={readonly} />}
        </div>
        <div className={`ed-roomgrid${target ? ' has-light' : ''}${room.covers.length ? ' has-cover' : ''}`}>
          {target && (
            <LightPanel
              key={target}
              entity={target}
              title={picked ? picked.name ?? picked.entity : t('light.all')}
              onBack={picked ? () => setTarget(fallback) : null}
              backLabel={fallback ? t('light.back_all') : t('common.close')}
              readonly={readonly}
            />
          )}
          <div className="ed-roomcol">
            {shown.length > 0 && (
              <div className="ed-roomlights">
                {shown.map(({ item, kind }) => (
                  <SwitchTile key={item.entity} item={item} kind={kind} selected={item.entity === target} onTune={tune} readonly={readonly} />
                ))}
              </div>
            )}
            {room.scenes.length > 0 && (
              <div className="ed-roomscenes">
                {room.scenes.map((scene) => <SceneChip key={scene.entity} scene={scene} active={!!scene.mode && scene.mode === mode} readonly={readonly} />)}
              </div>
            )}
            {room.climate && <ClimateRow entity={room.climate} readonly={readonly} />}
            {room.media && <Media entity={room.media} readonly={readonly} />}
            {values.length > 0 && (
              <div className="ed-roompanel ed-roomkvs">
                {values.map((sensor) => <SensorValue key={sensor.entity} sensor={sensor} />)}
              </div>
            )}
            {!middle && <div className="ed-roomempty">{t('room.empty')}</div>}
          </div>
          {room.covers.length > 0 && <CoverPanel covers={room.covers} readonly={readonly} />}
        </div>
      </div>
    </Sheet>
  )
}
