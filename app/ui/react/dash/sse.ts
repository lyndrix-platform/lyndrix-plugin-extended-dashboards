// A small Server-Sent-Events parser (WHATWG "Event stream interpretation").
//
// EventSource hides the HTTP status of a failed connect and cannot send
// headers, so the stream is read with fetch and this parser. It is pure: feed
// it text chunks cut anywhere (inside a line, between CR and LF, inside a
// multi-byte character is the decoder's job), get complete messages back.

export interface SseMessage {
  /** event name; `message` when the frame names none */
  event: string
  /** the `data:` lines joined with `\n` */
  data: string
  id?: string
}

export class SseParser {
  private buffer = ''
  private started = false
  private event = ''
  private data: string[] = []
  private id: string | undefined
  /** last `retry:` value (ms) the server sent, if any */
  retry: number | undefined

  /** Add a chunk; returns the messages it completed. */
  push(chunk: string): SseMessage[] {
    this.buffer += chunk
    if (!this.started && this.buffer.length) {
      this.started = true
      if (this.buffer.charCodeAt(0) === 0xfeff) this.buffer = this.buffer.slice(1)
    }
    const out: SseMessage[] = []
    let start = 0
    for (let i = 0; i < this.buffer.length; i++) {
      const c = this.buffer[i]
      if (c !== '\n' && c !== '\r') continue
      // A CR at the very end may be the first half of CRLF: wait for the next chunk.
      if (c === '\r' && i === this.buffer.length - 1) break
      const line = this.buffer.slice(start, i)
      if (c === '\r' && this.buffer[i + 1] === '\n') i++
      start = i + 1
      const message = this.line(line)
      if (message) out.push(message)
    }
    this.buffer = this.buffer.slice(start)
    return out
  }

  private line(line: string): SseMessage | null {
    if (line === '') {
      const message: SseMessage | null = this.data.length
        ? { event: this.event || 'message', data: this.data.join('\n'), ...(this.id !== undefined ? { id: this.id } : {}) }
        : null
      this.event = ''
      this.data = []
      return message
    }
    if (line[0] === ':') return null
    const colon = line.indexOf(':')
    const field = colon === -1 ? line : line.slice(0, colon)
    let value = colon === -1 ? '' : line.slice(colon + 1)
    if (value[0] === ' ') value = value.slice(1)
    if (field === 'event') this.event = value
    else if (field === 'data') this.data.push(value)
    else if (field === 'id') this.id = value
    else if (field === 'retry' && /^\d+$/.test(value)) this.retry = Number(value)
    return null
  }
}
