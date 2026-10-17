'use client'

import { useCallback, useEffect, useState } from 'react'
import { SANADI_DEFAULT_AVATAR_PATH, coerceSanadiAvatarPath } from '@/lib/sanadi-avatars'
import {
  SANADI_PREF_AVATAR_KEY,
  SANADI_PREF_LANG_KEY,
  coercePreferredLang,
  type PreferredSessionLang,
} from './session-helpers'

/** Session language and companion avatar, remembered in sessionStorage. */
export function useSessionPrefs() {
  const [preferredSessionLang, setPreferredSessionLang] = useState<PreferredSessionLang>('mixed')
  const [sanadiAvatarPath, setSanadiAvatarPath] = useState<string>(SANADI_DEFAULT_AVATAR_PATH)

  useEffect(() => {
    if (typeof window === 'undefined') return
    try {
      setPreferredSessionLang(coercePreferredLang(sessionStorage.getItem(SANADI_PREF_LANG_KEY)))
    } catch {
      /* ignore */
    }
  }, [])

  useEffect(() => {
    if (typeof window === 'undefined') return
    try {
      sessionStorage.setItem(SANADI_PREF_LANG_KEY, preferredSessionLang)
    } catch {
      /* ignore */
    }
  }, [preferredSessionLang])

  useEffect(() => {
    if (typeof window === 'undefined') return
    try {
      const saved = coerceSanadiAvatarPath(sessionStorage.getItem(SANADI_PREF_AVATAR_KEY))
      setSanadiAvatarPath(saved)
    } catch {
      /* ignore */
    }
  }, [])

  const selectSanadiAvatar = useCallback((path: string) => {
    setSanadiAvatarPath(path)
    if (typeof window === 'undefined') return
    try {
      sessionStorage.setItem(SANADI_PREF_AVATAR_KEY, path)
    } catch {
      /* ignore */
    }
  }, [])

  return { preferredSessionLang, setPreferredSessionLang, sanadiAvatarPath, selectSanadiAvatar }
}
