'use client'

import { Info } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { cn } from '@/lib/utils'

export function AiDisclaimer({ className }: { className?: string }) {
  const t = useTranslations('common')
  return (
    <p className={cn('flex items-start gap-1.5 text-xs text-muted-foreground', className)}>
      <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden />
      {t('aiDisclaimer')}
    </p>
  )
}
