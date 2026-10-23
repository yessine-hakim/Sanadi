// Decimals shown per analyte; the API sends raw doubles in one canonical unit each.
const DECIMALS: Record<string, number> = {
  hba1c: 1,
  glucose: 0,
  creatinine: 2,
  egfr: 0,
  uacr: 1,
  ldl: 0,
  hdl: 0,
  total_cholesterol: 0,
  triglycerides: 0,
}

export function labDecimals(analyte: string): number {
  return DECIMALS[analyte] ?? 1
}

// Message key under monitoring.labTrends, or null so the caller falls back to the API label.
export function analyteNameKey(analyte: string): `analytes.${string}` | null {
  return analyte in DECIMALS ? `analytes.${analyte}` : null
}

export type LabDirection = 'up' | 'down' | 'flat'
export type LabTarget = 'within' | 'above' | 'below'

export function directionKey(d: LabDirection | null): `direction.${LabDirection}` | null {
  return d === 'up' || d === 'down' || d === 'flat' ? `direction.${d}` : null
}

export function targetKey(s: LabTarget | null): `target.${LabTarget}` | null {
  return s === 'within' || s === 'above' || s === 'below' ? `target.${s}` : null
}
