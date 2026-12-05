import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { api } from './api'
import { ar } from './i18n/locales/ar'
import { en, type MessageKey } from './i18n/locales/en'
import { hi } from './i18n/locales/hi'

/** User-selectable themes (system follows OS dark/light). */
export type ThemeMode =
  | 'system'
  | 'dark'
  | 'light'
  | 'midnight'
  | 'ocean'
  | 'nord'
  | 'ember'
  | 'rose'
  | 'solar'
  | 'matcha'

export type ResolvedTheme = Exclude<ThemeMode, 'system'>
export type Locale = 'en' | 'ar' | 'hi'

export type UiFont = 'inter' | 'system' | 'source' | 'plex' | 'serif' | 'mono'
export type UiFontSize = 'sm' | 'md' | 'lg' | 'xl'

export const THEME_OPTIONS: ThemeMode[] = [
  'system',
  'dark',
  'light',
  'midnight',
  'ocean',
  'nord',
  'ember',
  'rose',
  'solar',
  'matcha',
]

export const FONT_OPTIONS: UiFont[] = ['inter', 'system', 'source', 'plex', 'serif', 'mono']
export const FONT_SIZE_OPTIONS: UiFontSize[] = ['sm', 'md', 'lg', 'xl']

const LIGHT_THEMES = new Set<ResolvedTheme>(['light', 'solar', 'matcha'])

/** Legacy browser keys — migrated once into Postgres then removed. */
const LEGACY_LOCAL_KEYS = [
  'aip_theme',
  'aip_locale',
  'aip_font',
  'aip_font_size',
  'aip_console_a2a',
  'aip_console_redteam',
  'aip_console_apitest',
  'aip_console_agentbrowser',
  'aip_sidebar_collapsed',
  'aip_sidebar_width',
  'aip_right_panel_hidden',
  'aip_right_panel_width',
  'api_test_project_id',
] as const

const catalogs: Record<Locale, Record<MessageKey, string>> = { en, ar, hi }

export type ConsoleFeatures = {
  agentbrowser: boolean
  a2a: boolean
  redteam: boolean
  apitest: boolean
  qeagent: boolean
}

type PreferencesContextValue = {
  ready: boolean
  theme: ThemeMode
  resolvedTheme: ResolvedTheme
  colorScheme: 'dark' | 'light'
  setTheme: (t: ThemeMode) => void
  font: UiFont
  setFont: (f: UiFont) => void
  fontSize: UiFontSize
  setFontSize: (s: UiFontSize) => void
  locale: Locale
  setLocale: (l: Locale) => void
  consoles: ConsoleFeatures
  setConsoleEnabled: (id: keyof ConsoleFeatures, enabled: boolean) => void
  sidebarCollapsed: boolean
  setSidebarCollapsed: (v: boolean) => void
  sidebarWidth: number
  setSidebarWidth: (w: number, opts?: { persist?: boolean }) => void
  rightPanelHidden: boolean
  setRightPanelHidden: (v: boolean) => void
  rightPanelWidth: number
  setRightPanelWidth: (w: number, opts?: { persist?: boolean }) => void
  t: (key: MessageKey) => string
  dir: 'ltr' | 'rtl'
}

const PreferencesContext = createContext<PreferencesContextValue | null>(null)

export function isThemeMode(v: string | null | undefined): v is ThemeMode {
  return !!v && (THEME_OPTIONS as string[]).includes(v)
}

export function isUiFont(v: string | null | undefined): v is UiFont {
  return !!v && (FONT_OPTIONS as string[]).includes(v)
}

export function isUiFontSize(v: string | null | undefined): v is UiFontSize {
  return !!v && (FONT_SIZE_OPTIONS as string[]).includes(v)
}

export function isLightTheme(theme: ResolvedTheme): boolean {
  return LIGHT_THEMES.has(theme)
}

function clearLegacyLocalStorage() {
  try {
    for (const k of LEGACY_LOCAL_KEYS) localStorage.removeItem(k)
  } catch {
    /* ignore */
  }
}

function legacyLocalPatch(): Record<string, unknown> {
  const patch: Record<string, unknown> = {}
  try {
    const theme = localStorage.getItem('aip_theme')
    if (theme === 'contrast') patch.ui_theme = 'light'
    else if (isThemeMode(theme)) patch.ui_theme = theme
    const locale = localStorage.getItem('aip_locale')
    if (locale === 'en' || locale === 'ar' || locale === 'hi') patch.ui_locale = locale
    const font = localStorage.getItem('aip_font')
    if (isUiFont(font)) patch.ui_font = font
    const fontSize = localStorage.getItem('aip_font_size')
    if (isUiFontSize(fontSize)) patch.ui_font_size = fontSize
    const bool = (key: string) => {
      const v = localStorage.getItem(key)
      if (v === '0' || v === 'false') return false
      if (v === '1' || v === 'true') return true
      return null
    }
    const ab = bool('aip_console_agentbrowser')
    if (ab !== null) patch.ui_console_agentbrowser = ab
    const a2a = bool('aip_console_a2a')
    if (a2a !== null) patch.ui_console_a2a = a2a
    const rt = bool('aip_console_redteam')
    if (rt !== null) patch.ui_console_redteam = rt
    const at = bool('aip_console_apitest')
    if (at !== null) patch.ui_console_apitest = at
    const sc = bool('aip_sidebar_collapsed')
    if (sc !== null) patch.ui_sidebar_collapsed = sc
    const rph = bool('aip_right_panel_hidden')
    if (rph !== null) patch.ui_right_panel_hidden = rph
    const sw = Number(localStorage.getItem('aip_sidebar_width'))
    if (Number.isFinite(sw) && sw >= 160) patch.ui_sidebar_width = Math.round(sw)
    const rw = Number(localStorage.getItem('aip_right_panel_width'))
    if (Number.isFinite(rw) && rw >= 160) patch.ui_right_panel_width = Math.round(rw)
    const pid = localStorage.getItem('api_test_project_id')
    if (pid) patch.api_test_selected_project_id = pid
  } catch {
    /* ignore */
  }
  return patch
}

export function resolveTheme(mode: ThemeMode): ResolvedTheme {
  if (mode === 'system') {
    return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
  }
  return mode
}

function applyDom(
  theme: ResolvedTheme,
  locale: Locale,
  font: UiFont,
  fontSize: UiFontSize,
) {
  const root = document.documentElement
  const scheme = isLightTheme(theme) ? 'light' : 'dark'
  root.setAttribute('data-scheme', scheme)
  root.setAttribute('data-theme', theme)
  root.setAttribute('data-font', font)
  root.setAttribute('data-font-size', fontSize)
  root.lang = locale
  root.dir = locale === 'ar' ? 'rtl' : 'ltr'
  root.style.colorScheme = scheme
  root.style.removeProperty('color')
  root.style.removeProperty('background')
}

async function persist(patch: Record<string, unknown>) {
  try {
    await api.updateSettings(patch)
  } catch {
    /* ignore offline / startup races */
  }
}

export function PreferencesProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false)
  const [theme, setThemeState] = useState<ThemeMode>('dark')
  const [locale, setLocaleState] = useState<Locale>('en')
  const [font, setFontState] = useState<UiFont>('inter')
  const [fontSize, setFontSizeState] = useState<UiFontSize>('md')
  const [consoles, setConsoles] = useState<ConsoleFeatures>({
    agentbrowser: true,
    a2a: true,
    redteam: true,
    apitest: true,
    qeagent: true,
  })
  const [sidebarCollapsed, setSidebarCollapsedState] = useState(false)
  const [sidebarWidth, setSidebarWidthState] = useState(288)
  const [rightPanelHidden, setRightPanelHiddenState] = useState(false)
  const [rightPanelWidth, setRightPanelWidthState] = useState(380)
  const [resolvedTheme, setResolvedTheme] = useState<ResolvedTheme>('dark')
  const hydrated = useRef(false)

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      const localPatch = legacyLocalPatch()
      try {
        if (Object.keys(localPatch).length) {
          await persist(localPatch)
        }
        const s = await api.getSettings()
        if (cancelled) return
        const th = s.ui_theme === 'contrast' ? 'light' : s.ui_theme
        if (isThemeMode(th)) setThemeState(th)
        if (s.ui_locale === 'en' || s.ui_locale === 'ar' || s.ui_locale === 'hi') {
          setLocaleState(s.ui_locale)
        }
        if (isUiFont(s.ui_font)) setFontState(s.ui_font)
        if (isUiFontSize(s.ui_font_size)) setFontSizeState(s.ui_font_size)
        setConsoles({
          agentbrowser: s.ui_console_agentbrowser !== false,
          a2a: s.ui_console_a2a !== false,
          redteam: s.ui_console_redteam !== false,
          apitest: s.ui_console_apitest !== false,
          qeagent: s.ui_console_qeagent !== false,
        })
        setSidebarCollapsedState(!!s.ui_sidebar_collapsed)
        if (typeof s.ui_sidebar_width === 'number' && s.ui_sidebar_width >= 160) {
          setSidebarWidthState(s.ui_sidebar_width)
        }
        setRightPanelHiddenState(!!s.ui_right_panel_hidden)
        if (typeof s.ui_right_panel_width === 'number' && s.ui_right_panel_width >= 160) {
          setRightPanelWidthState(s.ui_right_panel_width)
        }
      } catch {
        /* keep defaults */
      } finally {
        clearLegacyLocalStorage()
        if (!cancelled) {
          hydrated.current = true
          setReady(true)
        }
      }
    })()
    return () => {
      cancelled = true
    }
  }, [])

  useEffect(() => {
    const resolved = resolveTheme(theme)
    setResolvedTheme(resolved)
    applyDom(resolved, locale, font, fontSize)
  }, [theme, locale, font, fontSize])

  useEffect(() => {
    if (theme !== 'system') return
    const mq = window.matchMedia('(prefers-color-scheme: light)')
    const onChange = () => {
      const resolved = resolveTheme('system')
      setResolvedTheme(resolved)
      applyDom(resolved, locale, font, fontSize)
    }
    mq.addEventListener('change', onChange)
    return () => mq.removeEventListener('change', onChange)
  }, [theme, locale, font, fontSize])

  const setTheme = useCallback((t: ThemeMode) => {
    setThemeState(t)
    if (hydrated.current) void persist({ ui_theme: t })
  }, [])
  const setLocale = useCallback((l: Locale) => {
    setLocaleState(l)
    if (hydrated.current) void persist({ ui_locale: l })
  }, [])
  const setFont = useCallback((f: UiFont) => {
    setFontState(f)
    if (hydrated.current) void persist({ ui_font: f })
  }, [])
  const setFontSize = useCallback((s: UiFontSize) => {
    setFontSizeState(s)
    if (hydrated.current) void persist({ ui_font_size: s })
  }, [])
  const setConsoleEnabled = useCallback((id: keyof ConsoleFeatures, enabled: boolean) => {
    setConsoles((prev) => {
      const next = { ...prev, [id]: enabled }
      if (hydrated.current) {
        const key =
          id === 'agentbrowser'
            ? 'ui_console_agentbrowser'
            : id === 'a2a'
              ? 'ui_console_a2a'
              : id === 'redteam'
                ? 'ui_console_redteam'
                : id === 'apitest'
                  ? 'ui_console_apitest'
                  : 'ui_console_qeagent'
        void persist({ [key]: enabled })
      }
      return next
    })
  }, [])
  const setSidebarCollapsed = useCallback((v: boolean) => {
    setSidebarCollapsedState(v)
    if (hydrated.current) void persist({ ui_sidebar_collapsed: v })
  }, [])
  const setSidebarWidth = useCallback((w: number, opts?: { persist?: boolean }) => {
    setSidebarWidthState(w)
    if (hydrated.current && opts?.persist !== false) {
      void persist({ ui_sidebar_width: Math.round(w) })
    }
  }, [])
  const setRightPanelHidden = useCallback((v: boolean) => {
    setRightPanelHiddenState(v)
    if (hydrated.current) void persist({ ui_right_panel_hidden: v })
  }, [])
  const setRightPanelWidth = useCallback((w: number, opts?: { persist?: boolean }) => {
    setRightPanelWidthState(w)
    if (hydrated.current && opts?.persist !== false) {
      void persist({ ui_right_panel_width: Math.round(w) })
    }
  }, [])

  const t = useCallback(
    (key: MessageKey) => catalogs[locale][key] ?? en[key] ?? key,
    [locale],
  )

  const colorScheme: 'dark' | 'light' = isLightTheme(resolvedTheme) ? 'light' : 'dark'

  const value = useMemo(
    () => ({
      ready,
      theme,
      resolvedTheme,
      colorScheme,
      setTheme,
      font,
      setFont,
      fontSize,
      setFontSize,
      locale,
      setLocale,
      consoles,
      setConsoleEnabled,
      sidebarCollapsed,
      setSidebarCollapsed,
      sidebarWidth,
      setSidebarWidth,
      rightPanelHidden,
      setRightPanelHidden,
      rightPanelWidth,
      setRightPanelWidth,
      t,
      dir: (locale === 'ar' ? 'rtl' : 'ltr') as 'ltr' | 'rtl',
    }),
    [
      ready,
      theme,
      resolvedTheme,
      colorScheme,
      setTheme,
      font,
      setFont,
      fontSize,
      setFontSize,
      locale,
      setLocale,
      consoles,
      setConsoleEnabled,
      sidebarCollapsed,
      setSidebarCollapsed,
      sidebarWidth,
      setSidebarWidth,
      rightPanelHidden,
      setRightPanelHidden,
      rightPanelWidth,
      setRightPanelWidth,
      t,
    ],
  )

  return <PreferencesContext.Provider value={value}>{children}</PreferencesContext.Provider>
}

export function usePreferences() {
  const ctx = useContext(PreferencesContext)
  if (!ctx) throw new Error('usePreferences requires PreferencesProvider')
  return ctx
}

/** Preview colors for Settings swatches (not applied live). */
export const THEME_SWATCHES: Record<
  ThemeMode,
  { bg: string; accent: string; fg: string; labelKey: MessageKey }
> = {
  system: { bg: '#111111', accent: '#ff7a1a', fg: '#e2e8f0', labelKey: 'themeSystem' },
  dark: { bg: '#111111', accent: '#ff7a1a', fg: '#e2e8f0', labelKey: 'themeDark' },
  light: { bg: '#ffffff', accent: '#ff7a1a', fg: '#0f172a', labelKey: 'themeLight' },
  midnight: { bg: '#0c1220', accent: '#0ea5e9', fg: '#e8eef8', labelKey: 'themeMidnight' },
  ocean: { bg: '#0a1c19', accent: '#14b8a6', fg: '#e6f4f1', labelKey: 'themeOcean' },
  nord: { bg: '#2e3440', accent: '#81a1c1', fg: '#eceff4', labelKey: 'themeNord' },
  ember: { bg: '#1a1210', accent: '#f97316', fg: '#f5ebe4', labelKey: 'themeEmber' },
  rose: { bg: '#1a0f15', accent: '#f43f5e', fg: '#fce7f0', labelKey: 'themeRose' },
  solar: { bg: '#faf7f0', accent: '#b45309', fg: '#2a2218', labelKey: 'themeSolar' },
  matcha: { bg: '#f7fbf8', accent: '#16a34a', fg: '#15251b', labelKey: 'themeMatcha' },
}

export const FONT_LABEL_KEYS: Record<UiFont, MessageKey> = {
  inter: 'fontInter',
  system: 'fontSystem',
  source: 'fontSource',
  plex: 'fontPlex',
  serif: 'fontSerif',
  mono: 'fontMono',
}

export const FONT_SIZE_LABEL_KEYS: Record<UiFontSize, MessageKey> = {
  sm: 'fontSizeSm',
  md: 'fontSizeMd',
  lg: 'fontSizeLg',
  xl: 'fontSizeXl',
}
