export type MobileUser = {
  id: number | string
  name: string
  email: string
  role?: string
  [key: string]: unknown
}

export type AuthResponse = {
  token?: string
  user?: MobileUser
  mode?: string
  mfa_required?: boolean
  challenge_id?: number
  demo_code?: string
}

export type Session = {
  token: string
  user: MobileUser
  mode: string
}
