'use client'

import { createContext, useContext, useState, useCallback, useEffect, ReactNode } from 'react'
import { AddSourceDialog } from '@/components/sources/AddSourceDialog'
import { CreateNotebookDialog } from '@/components/notebooks/CreateNotebookDialog'
import { GeneratePodcastDialog } from '@/components/podcasts/GeneratePodcastDialog'

interface CreateDialogsContextType {
  openSourceDialog: () => void
  openNotebookDialog: () => void
  openPodcastDialog: () => void
}

const CreateDialogsContext = createContext<CreateDialogsContextType | null>(null)

export function CreateDialogsProvider({ children }: { children: ReactNode }) {
  const [sourceDialogOpen, setSourceDialogOpen] = useState(false)
  const [notebookDialogOpen, setNotebookDialogOpen] = useState(false)
  const [podcastDialogOpen, setPodcastDialogOpen] = useState(false)

  const openSourceDialog = useCallback(() => setSourceDialogOpen(true), [])
  const openNotebookDialog = useCallback(() => setNotebookDialogOpen(true), [])
  const openPodcastDialog = useCallback(() => setPodcastDialogOpen(true), [])

  // Seraphiel Face deep-link (WO-NAV, 2026-08-04): the shell's "+" menu lands
  // on /sources|/notebooks|/podcasts with ?create=<kind>; open the matching
  // dialog once and strip the param so refresh doesn't re-fire. Reads
  // window.location directly to avoid the useSearchParams Suspense rule.
  useEffect(() => {
    const url = new URL(window.location.href)
    const create = url.searchParams.get('create')
    if (!create) return
    if (create === 'source') openSourceDialog()
    else if (create === 'notebook') openNotebookDialog()
    else if (create === 'podcast') openPodcastDialog()
    url.searchParams.delete('create')
    window.history.replaceState(null, '', url.toString())
  }, [openSourceDialog, openNotebookDialog, openPodcastDialog])

  return (
    <CreateDialogsContext.Provider
      value={{
        openSourceDialog,
        openNotebookDialog,
        openPodcastDialog,
      }}
    >
      {children}
      <AddSourceDialog open={sourceDialogOpen} onOpenChange={setSourceDialogOpen} />
      <CreateNotebookDialog open={notebookDialogOpen} onOpenChange={setNotebookDialogOpen} />
      <GeneratePodcastDialog open={podcastDialogOpen} onOpenChange={setPodcastDialogOpen} />
    </CreateDialogsContext.Provider>
  )
}

export function useCreateDialogs() {
  const context = useContext(CreateDialogsContext)
  if (!context) {
    throw new Error('useCreateDialogs must be used within a CreateDialogsProvider')
  }
  return context
}
