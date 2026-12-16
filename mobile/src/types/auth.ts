export type MobileUser = {
  id: number | string
  name: string
  email: string
  role?: string
  active_tenant_id?: number | null
  [key: string]: unknown
}

export type MobileTenant = {
  id: number
  name: string
  slug: string
  plan?: string
  status?: string
  branding?: Record<string, unknown>
  is_active?: boolean
}

export type TenantMembership = {
  tenant: MobileTenant
  role: string
  status: string
  subscription?: Record<string, unknown> | null
}

export type TenantListResponse = {
  memberships: TenantMembership[]
  active_tenant_id?: number | null
  mode?: string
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
