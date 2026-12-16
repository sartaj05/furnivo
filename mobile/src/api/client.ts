import { API_URL } from '../config'
import type { AuthResponse, MobileUser, TenantListResponse } from '../types/auth'
import { clearSession, readSession } from '../auth/session'

export class ApiError extends Error {
  status?: number
  details?: unknown

  constructor(message: string, status?: number, details?: unknown) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.details = details
  }
}

type RequestOptions = RequestInit & {
  authenticated?: boolean
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const session = options.authenticated === false ? null : await readSession()
  const headers = new Headers(options.headers)

  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (session?.token) {
    headers.set('Authorization', `Bearer ${session.token}`)
  }

  let response: Response
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...options,
      headers,
    })
  } catch (error) {
    throw new ApiError(error instanceof Error ? error.message : 'Could not reach the Furnivo API.')
  }

  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new ApiError(data.message || `API request failed: ${response.status}`, response.status, data)
  }
  return data as T
}

export function login(email: string, password: string): Promise<AuthResponse> {
  return apiRequest<AuthResponse>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
    authenticated: false,
  })
}

export function verifyMfa(challengeId: number, code: string): Promise<AuthResponse> {
  return apiRequest<AuthResponse>('/auth/mfa/verify', {
    method: 'POST',
    body: JSON.stringify({ challenge_id: challengeId, code }),
    authenticated: false,
  })
}

export function getCurrentUser(): Promise<{ user: MobileUser; mode?: string }> {
  return apiRequest<{ user: MobileUser; mode?: string }>('/auth/me')
}

export function listTenants(): Promise<TenantListResponse> {
  return apiRequest<TenantListResponse>('/tenants')
}

export function switchTenant(tenantId: number): Promise<{ active_tenant_id: number; mode?: string }> {
  return apiRequest<{ active_tenant_id: number; mode?: string }>(`/tenants/${tenantId}/switch`, {
    method: 'POST',
  })
}

export async function logout(): Promise<void> {
  try {
    await apiRequest('/auth/logout', { method: 'POST' })
  } finally {
    await clearSession()
  }
}
