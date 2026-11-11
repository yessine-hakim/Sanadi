import { Check } from 'lucide-react'
import { useTranslations } from 'next-intl'
import { cn } from '@/lib/utils'
import { passwordChecks } from '@/lib/password-checks'

export function PasswordRequirements({ password, confirm }: { password: string; confirm: string }) {
  const t = useTranslations('auth.signup')
  const c = passwordChecks(password, confirm)
  const items = [
    [c.length, 'req8Chars'],
    [c.uppercase, 'reqUppercase'],
    [c.number, 'reqNumber'],
    [c.match, 'reqPasswordsMatch'],
  ] as const
  return (
    <div className="flex flex-wrap gap-3 text-[11px] font-medium text-muted-foreground">
      {items.map(([met, key]) => (
        <span key={key} className={cn('flex items-center gap-1', met && 'text-health-success')}>
          <Check className="h-3 w-3" />
          {t(key)}
        </span>
      ))}
    </div>
  )
}
