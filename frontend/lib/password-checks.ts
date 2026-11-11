// Client-side hints only; the server's validators decide. Same rules the sign-up page shows.
export function passwordChecks(password: string, confirm: string) {
  const length = password.length >= 8
  const uppercase = /[A-Z]/.test(password)
  const number = /[0-9]/.test(password)
  const match = confirm.length > 0 && password === confirm
  return { length, uppercase, number, match, ok: length && uppercase && number && match }
}
