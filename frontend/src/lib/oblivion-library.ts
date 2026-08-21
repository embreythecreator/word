/**
 * Client for importing files from the Face organ's shared media library.
 *
 * The fetch endpoint returns raw bytes. `fetchLibraryFile` wraps those bytes in
 * a browser `File` so callers can pass the result through Word's normal upload
 * flow.
 */

export type LibraryKind = 'audio' | 'video' | 'image' | 'file'

export interface LibraryPart {
  sha256?: string
  bytes?: number
}

export interface LibraryProvenance {
  organ?: string
  sourceId?: string
  parents?: string[]
  createdAt?: string
}

export interface LibraryItem {
  id: string
  kind: LibraryKind
  name: string
  primary: string
  parts?: Record<string, LibraryPart>
  provenance?: LibraryProvenance
}

const IMPORTABLE_KINDS: ReadonlySet<string> = new Set<LibraryKind>([
  'audio',
  'video',
  'image',
  'file',
])

const MIME_BY_EXTENSION: Record<string, string> = {
  pdf: 'application/pdf',
  doc: 'application/msword',
  docx: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  ppt: 'application/vnd.ms-powerpoint',
  pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  xls: 'application/vnd.ms-excel',
  xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  epub: 'application/epub+zip',
  txt: 'text/plain',
  md: 'text/markdown',
  html: 'text/html',
  zip: 'application/zip',
  tar: 'application/x-tar',
  gz: 'application/gzip',
  mp3: 'audio/mpeg',
  wav: 'audio/wav',
  m4a: 'audio/mp4',
  aac: 'audio/aac',
  aiff: 'audio/aiff',
  aif: 'audio/aiff',
  flac: 'audio/flac',
  ogg: 'audio/ogg',
  oga: 'audio/ogg',
  opus: 'audio/opus',
  mp4: 'video/mp4',
  m4v: 'video/mp4',
  webm: 'video/webm',
  mov: 'video/quicktime',
  mkv: 'video/x-matroska',
  avi: 'video/x-msvideo',
  wmv: 'video/x-ms-wmv',
  png: 'image/png',
  jpg: 'image/jpeg',
  jpeg: 'image/jpeg',
  webp: 'image/webp',
  gif: 'image/gif',
  avif: 'image/avif',
  bmp: 'image/bmp',
  tiff: 'image/tiff',
  tif: 'image/tiff',
  svg: 'image/svg+xml',
}

const FALLBACK_MIME = 'application/octet-stream'

export function mimeFromExtension(filename: string): string {
  const dot = filename.lastIndexOf('.')
  if (dot < 0) return FALLBACK_MIME

  return MIME_BY_EXTENSION[filename.slice(dot + 1).toLowerCase()] ?? FALLBACK_MIME
}

function libraryBaseUrl(): string {
  const configured = process.env.NEXT_PUBLIC_OBLIVION_LIBRARY_URL
  const base = configured?.trim() || 'http://127.0.0.1:3000'
  return base.replace(/\/+$/, '')
}

export function isLibraryConfigured(): boolean {
  return Boolean(process.env.NEXT_PUBLIC_OBLIVION_ORGAN_TOKEN?.trim())
}

function organToken(): string {
  const token = process.env.NEXT_PUBLIC_OBLIVION_ORGAN_TOKEN?.trim()
  if (!token) {
    throw new Error(
      'Oblivion library token is not set. Add NEXT_PUBLIC_OBLIVION_ORGAN_TOKEN to frontend/.env.local and restart the frontend.'
    )
  }
  return token
}

async function describeFailure(response: Response, action: string): Promise<string> {
  let detail = ''

  try {
    const body = await response.text()
    if (body) {
      try {
        const parsed: unknown = JSON.parse(body)
        const error = typeof parsed === 'object' && parsed !== null && 'error' in parsed
          ? parsed.error
          : undefined
        detail = typeof error === 'string' ? error : body.slice(0, 200)
      } catch {
        detail = body.slice(0, 200)
      }
    }
  } catch {
    // The response status still gives the caller a useful error if the body is unreadable.
  }

  return `Oblivion library: ${action} failed (${response.status} ${response.statusText})${
    detail ? `: ${detail}` : ''
  }`
}

async function libraryFetch(path: string, token: string, action: string): Promise<Response> {
  const url = `${libraryBaseUrl()}${path}`
  let response: Response

  try {
    response = await fetch(url, {
      headers: { Authorization: `Bearer ${token}` },
      cache: 'no-store',
    })
  } catch (cause) {
    throw new Error(
      `Oblivion library: could not reach ${url}. Is the Face running? (${
        cause instanceof Error ? cause.message : String(cause)
      })`,
      { cause }
    )
  }

  if (!response.ok) {
    throw new Error(await describeFailure(response, action))
  }

  return response
}

function isLibraryItem(value: unknown): value is LibraryItem {
  if (typeof value !== 'object' || value === null) return false

  const candidate = value as Partial<LibraryItem>
  return (
    typeof candidate.id === 'string' &&
    typeof candidate.kind === 'string' &&
    IMPORTABLE_KINDS.has(candidate.kind) &&
    typeof candidate.name === 'string' &&
    typeof candidate.primary === 'string'
  )
}

export async function listLibrary(): Promise<LibraryItem[]> {
  // Keep this outside libraryFetch's network error handling so a missing token
  // is never misreported as an unreachable Face server.
  const token = organToken()
  const response = await libraryFetch('/api/library_list', token, 'listing the library')

  let payload: unknown
  try {
    payload = await response.json()
  } catch (cause) {
    throw new Error('Oblivion library: /api/library_list returned invalid JSON.', { cause })
  }

  const items = typeof payload === 'object' && payload !== null && 'items' in payload
    ? payload.items
    : undefined

  if (!Array.isArray(items)) {
    throw new Error('Oblivion library: /api/library_list response had no `items` array.')
  }

  return items.filter(isLibraryItem)
}

export async function fetchLibraryFile(item: LibraryItem): Promise<File> {
  // Keep this outside libraryFetch's network error handling for the same reason
  // as listLibrary above.
  const token = organToken()
  const query = new URLSearchParams({ id: item.id })
  const response = await libraryFetch(
    `/api/library_fetch?${query.toString()}`,
    token,
    `fetching "${item.name}"`
  )
  const extensionMime = mimeFromExtension(item.primary)
  const servedContentType = response.headers.get('content-type')?.trim()

  if (
    extensionMime !== 'text/html' &&
    servedContentType?.toLowerCase().startsWith('text/html')
  ) {
    throw new Error(
      'Oblivion library URL returned HTML. Check NEXT_PUBLIC_OBLIVION_LIBRARY_URL.'
    )
  }

  let bytes: ArrayBuffer
  try {
    bytes = await response.arrayBuffer()
  } catch (cause) {
    throw new Error(
      `Oblivion library: could not read the bytes of "${item.name}" (${item.id}).`,
      { cause }
    )
  }

  if (bytes.byteLength === 0) {
    throw new Error(
      `Oblivion library: "${item.name}" (${item.id}) returned an empty body.`
    )
  }

  const servedMime = servedContentType?.split(';')[0]?.trim()
  const type = extensionMime !== FALLBACK_MIME
    ? extensionMime
    : servedMime || FALLBACK_MIME

  return new File([bytes], item.primary, { type })
}
