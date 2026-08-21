import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  fetchLibraryFile,
  isLibraryConfigured,
  listLibrary,
  type LibraryItem,
} from './oblivion-library'

describe('Oblivion library client', () => {
  const originalEnv = process.env
  const originalFetch = global.fetch
  const fetchMock = vi.fn()

  beforeEach(() => {
    process.env = {
      ...originalEnv,
      NEXT_PUBLIC_OBLIVION_LIBRARY_URL: 'http://127.0.0.1:3000/',
      NEXT_PUBLIC_OBLIVION_ORGAN_TOKEN: 'test-organ-token',
    }
    fetchMock.mockReset()
    global.fetch = fetchMock
  })

  afterEach(() => {
    process.env = originalEnv
    global.fetch = originalFetch
  })

  it('lists valid importable library items', async () => {
    const item: LibraryItem = {
      id: 'audio/media-proof.pallet',
      kind: 'audio',
      name: 'Media proof',
      primary: 'audio.m4a',
    }
    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ items: [item, { id: 'invalid' }] }),
    } as Response)

    await expect(listLibrary()).resolves.toEqual([item])
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:3000/api/library_list',
      {
        headers: { Authorization: 'Bearer test-organ-token' },
        cache: 'no-store',
      }
    )
  })

  it('fetches raw bytes as a File with the primary filename', async () => {
    const item: LibraryItem = {
      id: 'audio/media-proof-3a5da780.pallet',
      kind: 'audio',
      name: 'Media proof',
      primary: 'audio.m4a',
    }
    const bytes = new Uint8Array([1, 2, 3]).buffer
    fetchMock.mockResolvedValueOnce({
      ok: true,
      headers: new Headers({ 'content-type': 'audio/mp4' }),
      arrayBuffer: async () => bytes,
    } as Response)

    const file = await fetchLibraryFile(item)

    expect(file).toBeInstanceOf(File)
    expect(file.name).toBe('audio.m4a')
    expect(file.type).toBe('audio/mp4')
    expect(file.size).toBe(3)
    expect(fetchMock).toHaveBeenCalledWith(
      'http://127.0.0.1:3000/api/library_fetch?id=audio%2Fmedia-proof-3a5da780.pallet',
      {
        headers: { Authorization: 'Bearer test-organ-token' },
        cache: 'no-store',
      }
    )
  })

  it('reports a missing token before attempting a request', async () => {
    delete process.env.NEXT_PUBLIC_OBLIVION_ORGAN_TOKEN

    expect(isLibraryConfigured()).toBe(false)
    await expect(listLibrary()).rejects.toThrow('token is not set')
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
