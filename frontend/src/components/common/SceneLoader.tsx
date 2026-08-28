'use client'

import { useEffect, useState } from 'react'

// Oblivion full-screen loader: one of the core scenes (LLM-Wiki Oblivion-core
// 03/07/08, 1080p VP9+alpha) fills the viewport on the paper ground. Picked
// after mount so SSR and client agree on the initial markup.
const SCENES = ['03', '07', '08']

export function SceneLoader() {
  const [src, setSrc] = useState('')

  useEffect(() => {
    setSrc(`/loaders/scene_${SCENES[Math.floor(Math.random() * SCENES.length)]}.webm`)
  }, [])

  return (
    <div className="fixed inset-0 bg-background" aria-hidden="true" data-testid="scene-loader">
      {src ? <video className="h-full w-full object-cover" src={src} muted playsInline loop autoPlay /> : null}
    </div>
  )
}
