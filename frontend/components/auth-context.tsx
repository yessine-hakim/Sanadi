'use client'

import React, { createContext, useContext, useEffect, useRef, useState, ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { useRouter, usePathname } from '@/i18n/navigation'
import { CONSENT_REFUSED_EVENT } from '@/lib/consent'
import { fetchCurrentSessionUser, AuthUser, getApiUrls } from '@/lib/auth'

interface AuthContextType {
  user: AuthUser | null
  loading: boolean
  error: string | null
  login: (username: string, password: string) => Promise<AuthUser | null>
  logout: () => Promise<void>
  refreshUser: (opts?: { silent?: boolean }) => Promise<void>
}

const AuthContext = createContext<AuthContextType | undefined>(undefined)

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthUser | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const router = useRouter()
  const pathname = usePathname()
  const queryClient = useQueryClient()
  const userIdRef = useRef<string | null>(null)

  // silent: re-read without the loading flag, so guarded screens stay mounted.
  const refreshUser = async ({ silent = false }: { silent?: boolean } = {}) => {
    if (!silent) setLoading(true)
    const sessionUser = await fetchCurrentSessionUser()
    // A different (or ended) session must not be served the previous user's cached data.
    const nextId = sessionUser?.id ?? null
    if (userIdRef.current !== null && userIdRef.current !== nextId) queryClient.clear()
    userIdRef.current = nextId
    setUser(sessionUser)
    if (!silent) setLoading(false)
  }

  useEffect(() => {
    refreshUser()
  }, [])

  // An API call refused for missing consent: re-read the user so AuthGuard sends them to /consent.
  useEffect(() => {
    const onRefused = () => void refreshUser({ silent: true })
    window.addEventListener(CONSENT_REFUSED_EVENT, onRefused)
    return () => window.removeEventListener(CONSENT_REFUSED_EVENT, onRefused)
  }, [])

  // Basic route protection
  useEffect(() => {
    if (!loading) {
      const isPublicPath = pathname === '/login' || pathname === '/signup' || pathname === '/' ||
        pathname === '/forgot-password' || pathname === '/reset-password' || pathname === '/verify-email'
      if (!user && !isPublicPath) {
        router.push(`/login?next=${pathname}`)
      } else if (user && isPublicPath && pathname !== '/') {
         // Redirect to appropriate page if logged in and trying to access login/signup
         if (pathname === '/login' || pathname === '/signup') {
            const landingPage = user.role === 'doctor' ? '/dashboard' : '/dashboard/monitoring'
            router.push(landingPage)
         }
      }
    }
  }, [user, loading, pathname, router])

  const login = async (username: string, password: string): Promise<AuthUser | null> => {
    setError(null)
    queryClient.clear()
    const { django } = getApiUrls()
    try {
      const res = await fetch(`${django}/api/auth/token/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
        credentials: 'include',
      })
      if (!res.ok) {
        throw new Error('Invalid credentials')
      }
      await refreshUser()
      return await fetchCurrentSessionUser()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Login failed')
      throw err
    }
  }

  const logout = async () => {
    const { django } = getApiUrls()
    try {
      const res = await fetch(`${django}/api/auth/logout/`, {
        method: 'POST',
        credentials: 'include',
      })
      if (!res.ok) {
        // Avoid throwing from logout for server-side auth cleanup issues.
        console.warn('Logout endpoint responded with non-OK status:', res.status)
      }
    } catch (err) {
      // Network or CORS failures should not block local logout navigation.
      console.warn('Logout request failed:', err)
    } finally {
      queryClient.clear()
      userIdRef.current = null
      setUser(null)
      router.push('/login')
    }
  }

  return (
    <AuthContext.Provider value={{ user, loading, error, login, logout, refreshUser }}>
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider')
  }
  return context
}
