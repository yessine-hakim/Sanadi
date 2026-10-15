'use client'

import React, { createContext, useContext, useEffect, useState } from 'react'
import { QueryClientProvider } from '@tanstack/react-query'
import { AuthProvider } from '@/components/auth-context'
import { makeQueryClient } from '@/lib/queries/client'
import { Toaster } from 'sonner'

type Theme = 'light' | 'dark' | 'system'

interface ThemeContextType {
  theme: Theme
  setTheme: (theme: Theme) => void
  isDark: boolean
}

const ThemeContext = createContext<ThemeContextType | undefined>(undefined)

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [theme, setThemeState] = useState<Theme>('light')
  const [isDark, setIsDark] = useState(false)
  const [queryClient] = useState(makeQueryClient)

  // Load theme and typography from localStorage on mount
  useEffect(() => {
    const savedTheme = localStorage.getItem('theme') as Theme | null
    const initialTheme = savedTheme || 'light'
    setThemeState(initialTheme)
    applyTheme(initialTheme)

    // Restore typography settings
    const savedFontSize = localStorage.getItem('sanadi-font-size')
    const savedLineHeight = localStorage.getItem('sanadi-line-height')
    const fontSizeMap: Record<string, string> = { small: '14px', normal: '16px', large: '18px', xlarge: '20px' }
    const lineHeightMap: Record<string, string> = { compact: '1.4', normal: '1.6', relaxed: '1.8', spacious: '2.0' }
    if (savedFontSize && fontSizeMap[savedFontSize]) {
      document.documentElement.style.fontSize = fontSizeMap[savedFontSize]
    }
    if (savedLineHeight && lineHeightMap[savedLineHeight]) {
      document.documentElement.style.lineHeight = lineHeightMap[savedLineHeight]
    }
  }, [])

  // Listen for system theme changes
  useEffect(() => {
    if (theme !== 'system') return

    const mediaQuery = window.matchMedia('(prefers-color-scheme: dark)')
    const handleChange = () => {
      applyTheme('system')
    }

    mediaQuery.addEventListener('change', handleChange)
    return () => mediaQuery.removeEventListener('change', handleChange)
  }, [theme])

  const applyTheme = (newTheme: Theme) => {
    const isDarkMode =
      newTheme === 'dark' ||
      (newTheme === 'system' && window.matchMedia('(prefers-color-scheme: dark)').matches)

    setIsDark(isDarkMode)

    if (isDarkMode) {
      document.documentElement.classList.add('dark')
    } else {
      document.documentElement.classList.remove('dark')
    }
  }

  const setTheme = (newTheme: Theme) => {
    setThemeState(newTheme)
    if (typeof window === 'undefined') return
    localStorage.setItem('theme', newTheme)
    applyTheme(newTheme)
  }

  // Always provide context so useTheme works during SSR/static prerender.
  // State matches defaults until the client loads persisted theme in useEffect.
  return (
    <ThemeContext.Provider value={{ theme, setTheme, isDark }}>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>
          {children}
          <Toaster position="top-center" richColors />
        </AuthProvider>
      </QueryClientProvider>
    </ThemeContext.Provider>
  )
}

export function useTheme() {
  const context = useContext(ThemeContext)
  if (context === undefined) {
    throw new Error('useTheme must be used within a ThemeProvider')
  }
  return context
}
