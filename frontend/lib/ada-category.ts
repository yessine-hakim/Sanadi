export type AdaCategory =
  | 'insufficient'
  | 'normal'
  | 'prediabetes'
  | 'diabetes_unconfirmed'
  | 'diabetes_confirmed'
  | 'known_diabetes'

export type Tone = 'success' | 'warning' | 'danger' | 'muted'
export type Band = 'normal' | 'prediabetes' | 'diabetes'

const TONE: Record<AdaCategory, Tone> = {
  insufficient: 'muted',
  normal: 'success',
  prediabetes: 'warning',
  diabetes_unconfirmed: 'danger',
  diabetes_confirmed: 'danger',
  known_diabetes: 'danger',
}

// Message keys are relative to the `monitoring` namespace.
export function categoryTheme(category: AdaCategory): { tone: Tone; labelKey: string } {
  return { tone: TONE[category], labelKey: `ada.category.${category}` }
}

// The band comes from the server (monitoring/glycemic.py), the one copy of the ADA cut-offs.
// kindKey is relative to the `monitoring.ada` namespace, as the card translates it there.
export function describeEvidence(item: { kind: string; band?: Band }): {
  kindKey: string
  band: Band | null
} {
  return { kindKey: `kind.${item.kind}`, band: item.band ?? null }
}

/** ADA's caveat that HbA1c misleads in some conditions, shown when the results disagree and one is an HbA1c. */
export function showsHba1cCaveat(ada: { discordant: boolean; counted: { kind: string }[] }): boolean {
  return ada.discordant && ada.counted.some((item) => item.kind === 'hba1c')
}

/** Undated results matter only while a diabetes-range result still lacks confirmation: they cannot confirm it. */
export function showsUndatedNote(ada: { category: AdaCategory; undated: boolean }): boolean {
  return ada.undated && ada.category === 'diabetes_unconfirmed'
}

/** Profile HbA1c/glucose saved before values were dated are ignored until the patient saves them again. */
export function needsProfileResave(ada: { undated_profile_values: boolean }, canEdit: boolean): boolean {
  return canEdit && ada.undated_profile_values
}

const SCREENING_CATEGORIES: AdaCategory[] = ['insufficient', 'normal', 'prediabetes']

/** "Ask about screening" makes sense only before any diabetes-range result or diagnosis. */
export function showsScreeningLine(ada: { category: AdaCategory; screening: { suggested: boolean } }): boolean {
  return ada.screening.suggested && SCREENING_CATEGORIES.includes(ada.category)
}

export type CardState = 'loading' | 'error' | 'empty' | 'ready'

/** Which body a monitoring card shows: loading wins over an error, an error over an empty card. */
export function cardState(loading: boolean, error: string | null, hasContent: boolean): CardState {
  return loading ? 'loading' : error ? 'error' : hasContent ? 'ready' : 'empty'
}

/** Known diabetes is a diagnosis, not a test result: its values are listed without a normal/prediabetes band. */
export function showsEvidenceBand(category: AdaCategory): boolean {
  return category !== 'known_diabetes'
}

/** Heading key (relative to `monitoring.ada`) above the counted results. */
export function evidenceHeadingKey(category: AdaCategory): 'latestValues' | 'evidence' {
  return category === 'known_diabetes' ? 'latestValues' : 'evidence'
}

/** An HbA1c older than 3 months is flagged, unless it is an ignored (undated) profile value. */
export function showsHba1cOldNote(item: { kind: string; on: string }, ignored: boolean, now: Date = new Date()): boolean {
  return item.kind === 'hba1c' && !ignored && olderThanMonths(item.on, 3, now)
}

export const GLUCOSE_CONTEXTS = ['fasting', 'two_hour_ogtt', 'random', 'unknown'] as const

export function needsFastingContext(profile: {
  blood_glucose_level?: number | null
  blood_glucose_context?: string | null
}): boolean {
  return profile.blood_glucose_level != null && profile.blood_glucose_context === 'unknown'
}

/** True when a YYYY-MM-DD date is more than `months` calendar months before `now`. */
export function olderThanMonths(on: string, months: number, now: Date = new Date()): boolean {
  const d = new Date(`${on}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return false
  const limit = new Date(now)
  limit.setUTCMonth(limit.getUTCMonth() - months)
  return d < limit
}

/** Position of a risk tier on the tier-over-time chart: low 0, high 1, critical 2 (unknown counts as low). */
export function tierStep(tier: string): 0 | 1 | 2 {
  return tier === 'critical' ? 2 : tier === 'high' ? 1 : 0
}
