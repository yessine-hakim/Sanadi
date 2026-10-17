'use client'

import { Component, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { SANADI_AVATAR_CHOICES } from '@/lib/sanadi-avatars'
import type { PreferredSessionLang } from './session-helpers'

export function LanguagePicker({
  value,
  disabled,
  onChange,
}: {
  value: PreferredSessionLang
  disabled?: boolean
  onChange: (next: PreferredSessionLang) => void
}) {
  const opts: { id: PreferredSessionLang; label: string }[] = [
    { id: 'mixed', label: 'Auto' },
    { id: 'en', label: 'EN' },
    { id: 'fr', label: 'FR' },
    { id: 'ar', label: 'AR' },
  ]
  return (
    <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Session language">
      {opts.map((o) => (
        <Button
          key={o.id}
          type="button"
          size="sm"
          variant={value === o.id ? 'secondary' : 'outline'}
          className="h-8 min-w-[2.5rem] rounded-full px-2 text-xs shadow-sm"
          aria-pressed={value === o.id}
          disabled={disabled}
          onClick={() => onChange(o.id)}
        >
          {o.label}
        </Button>
      ))}
    </div>
  )
}

export function SanadiAvatarPicker({
  value,
  onChange,
}: {
  value: string
  onChange: (glbPath: string) => void
}) {
  return (
    <div
      role="group"
      aria-label="Choose companion avatar"
      className="grid grid-cols-2 gap-2 sm:grid-cols-3"
    >
      {SANADI_AVATAR_CHOICES.map((o) => {
        const selected = value === o.path
        return (
          <Button
            key={o.path}
            type="button"
            size="sm"
            variant={selected ? 'secondary' : 'outline'}
            className="h-auto min-h-11 justify-center rounded-xl px-2 py-2 text-center text-[0.7rem] leading-tight whitespace-normal shadow-sm"
            aria-pressed={selected}
            onClick={() => onChange(o.path)}
          >
            {o.label}
          </Button>
        )
      })}
    </div>
  )
}

// Guards the lazily-loaded voice avatar: without this, a failed chunk load or first-render
// throw from `SanadiTalkingHead` is uncaught (Suspense alone doesn't catch rejected lazy() imports),
// which in dev forces Next's Fast Refresh into a full page reload — wiping all session state and
// landing back on the pre-session view, which looks like voice mode "redirecting to the main page."
export class VoiceAvatarErrorBoundary extends Component<
  { children: ReactNode; onError: (message: string) => void },
  { failed: boolean }
> {
  state = { failed: false }
  static getDerivedStateFromError() {
    return { failed: true }
  }
  componentDidCatch(error: Error) {
    // eslint-disable-next-line no-console -- surfaces an otherwise-silent voice-mode crash
    console.error('[Sanadi] voice avatar failed to load/render', error)
    this.props.onError(error.message)
  }
  render() {
    return this.state.failed ? null : this.props.children
  }
}
