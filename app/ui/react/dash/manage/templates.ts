// Starting texts for a new document. Everything in them is invented: the
// connector `demo` and its entity ids are the built-in demo connector's.
import accessExample from '../../../../../examples/access.example.yaml?raw'

export type TemplateId = 'blank' | 'rooms' | 'access'

/** `mein-haus.yaml` -> `mein-haus`: the dashboard id a template starts with. */
export function idFromFileName(name: string): string {
  const stem = name.replace(/\.(?:yaml|yml)$/, '').toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '')
  return (stem || 'dashboard').slice(0, 48)
}

const quote = (title: string): string => (/^[A-Za-z0-9 ÄÖÜäöüß.-]+$/.test(title) && !/^[\s-]|\s$/.test(title) ? title : JSON.stringify(title))

export function buildTemplate(template: TemplateId, opts: { id: string; title: string; comment: string }): string {
  if (template === 'access') return accessExample
  const head = `# ${opts.comment}\nid: ${opts.id}\ntitle: ${quote(opts.title)}\n`
  if (template === 'blank') {
    return `${head}views:\n  - id: start\n    title: Start\n    cards:\n      - type: clock\n`
  }
  return (
    `${head}defaults: {connector: demo}\nlayout: {type: grid}\nviews:\n` +
    `  - id: haus\n    title: Haus\n    header:\n      - {type: clock}\n    cards:\n` +
    `      - type: room\n        id: kueche\n        name: Küche\n        light: light.kitchen\n        presence: binary_sensor.kitchen_presence\n        temperature: sensor.kitchen_temperature\n` +
    `      - type: room\n        id: wohnzimmer\n        name: Wohnzimmer\n        light: light.livingroom_ceiling\n        temperature: sensor.livingroom_temperature\n`
  )
}
