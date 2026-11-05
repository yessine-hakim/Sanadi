export const documentKeys = {
  list: (patientId: string) => ['documents', 'list', patientId] as const,
  detail: (id: string) => ['documents', 'detail', id] as const,
}

export const wellnessKeys = {
  current: (patientId: string) => ['wellness-plan', 'current', patientId] as const,
  detail: (id: number) => ['wellness-plan', 'detail', id] as const,
}

export const auditKeys = {
  access: (patientId: string) => ['audit', 'access', patientId] as const,
}

export const glucoseKeys = {
  all: (patientId: string) => ['glucose', patientId] as const,
  list: (patientId: string, days: number) => ['glucose', patientId, 'list', days] as const,
}

export const labTrendKeys = {
  list: (patientId: string) => ['lab-trends', 'list', patientId] as const,
}

export const clinicalKeys = {
  cases: (doctorId: string) => ['clinical', 'cases', doctorId] as const,
}

export const consentKeys = {
  state: (userId: string) => ['consent', userId] as const,
}

export const appointmentKeys = {
  doctor: (doctorId: string) => ['appointments', 'doctor', doctorId] as const,
}

export const notificationKeys = {
  prefs: (userId: string) => ['notification-prefs', userId] as const,
}
