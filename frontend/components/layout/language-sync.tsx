'use client'

import { useEffect, useRef } from 'react'
import { useLocale } from 'next-intl'
import { useAuth } from '@/components/auth-context'
import { shouldSyncLanguage } from '@/lib/language-sync'
import { useNotificationPrefs, useUpdateNotificationPrefs } from '@/lib/queries/notifications'

export function LanguageSync() {
  const locale = useLocale()
  const { user } = useAuth()
  const userId = user?.id ?? ''
  const prefs = useNotificationPrefs(userId)
  const { mutate } = useUpdateNotificationPrefs(userId)
  const sent = useRef<string | null>(null)
  const stored = prefs.data?.preferred_language

  useEffect(() => {
    if (!userId || sent.current === locale || !shouldSyncLanguage(stored, locale)) return
    sent.current = locale
    mutate({ preferred_language: locale as 'en' | 'fr' | 'ar' })
  }, [userId, stored, locale, mutate])

  return null
}
