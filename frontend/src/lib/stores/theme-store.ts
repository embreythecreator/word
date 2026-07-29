import { create } from 'zustand'

export type Theme = 'light' | 'dark'

interface ThemeState {
  theme: Theme
}

/**
 * Read-only mirror of the theme the Oblivion shell has applied to <html>.
 *
 * Word does not own its theme: the shell decides, `lib/theme-script.ts` lands
 * it on the document, and this store just reflects it so React components can
 * read the value. There is deliberately no `setTheme`, no persistence, and no
 * `prefers-color-scheme` listener — the boot script handles the standalone
 * fallback once and the shell drives every change after that.
 */
function readDocumentTheme(): Theme {
  if (typeof document === 'undefined') return 'light'
  return document.documentElement.classList.contains('dark') ? 'dark' : 'light'
}

export const useThemeStore = create<ThemeState>()(() => ({
  theme: readDocumentTheme(),
}))

// One subscription for the whole app. The boot script may have already stamped
// the class before this module evaluates, so sync immediately as well.
if (typeof document !== 'undefined') {
  const sync = () => useThemeStore.setState({ theme: readDocumentTheme() })
  sync()
  new MutationObserver(sync).observe(document.documentElement, {
    attributeFilter: ['class'],
    attributes: true,
  })
}

// Hook for components to use theme
export function useTheme() {
  const theme = useThemeStore((state) => state.theme)

  return {
    theme,
    effectiveTheme: theme,
    isDark: theme === 'dark',
  }
}
