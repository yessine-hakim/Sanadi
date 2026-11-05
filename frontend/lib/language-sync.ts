import { routing } from '@/i18n/routing'

/** True when the stored language is loaded, differs, and the locale is one we support. */
export const shouldSyncLanguage = (stored: string | undefined, locale: string): boolean =>
  stored !== undefined && stored !== locale && (routing.locales as readonly string[]).includes(locale)
