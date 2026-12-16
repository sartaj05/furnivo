import { createContext, type ReactNode, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import * as api from '../api/client'
import { clearSession, readSession, saveAuthResponse, saveSession } from './session'
import type { AuthResponse, MobileTenant, Session, TenantMembership } from '../types/auth'

export type PendingMfa = {
  challengeId: number
  demoCode?: string
}

type AuthContextValue = {
  loading: boolean
  error: string
  session: Session | null
  user: Session['user'] | null
  memberships: TenantMembership[]
  activeTenantId: number | null
  pendingMfa: PendingMfa | null
  isAuthenticated: boolean
  signIn: (email: string, password: string) => Promise<AuthResponse>
  verifyMfa: (code: string) => Promise<void>
  cancelMfa: () => void
  selectTenant: (tenantId: number) => Promise<void>
  signOut: () => Promise<void>
  clearError: () => void
}

const AuthContext = createContext<AuthContextValue | undefined>(undefined)

function errorMessage(error: unknown): string {
  if (error instanceof Error && error.message) return error.message
  return 'Something went wrong. Please try again.'
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [session, setSession] = useState<Session | null>(null)
  const [memberships, setMemberships] = useState<TenantMembership[]>([])
  const [activeTenantId, setActiveTenantId] = useState<number | null>(null)
  const [pendingMfa, setPendingMfa] = useState<PendingMfa | null>(null)

  const loadTenants = useCallback(async () => {
    const response = await api.listTenants()
    setMemberships(response.memberships || [])
    setActiveTenantId(response.active_tenant_id ?? null)
    return response
  }, [])

  const completeAuthentication = useCallback(async (response: AuthResponse) => {
    const saved = await saveAuthResponse(response)
    setSession(saved)
    setError('')
    try {
      await loadTenants()
    } catch (tenantError) {
      if (tenantError instanceof api.ApiError && tenantError.status === 401) {
        await clearSession()
        setSession(null)
        throw tenantError
      }
      setError(`Signed in, but workspaces could not be loaded: ${errorMessage(tenantError)}`)
    }
  }, [loadTenants])

  useEffect(() => {
    let mounted = true

    async function restoreSession() {
      const saved = await readSession()
      if (!mounted) return
      if (!saved) {
        setLoading(false)
        return
      }

      try {
        const current = await api.getCurrentUser()
        if (!mounted) return
        const refreshed: Session = { ...saved, user: current.user, mode: current.mode || saved.mode }
        await saveSession(refreshed)
        setSession(refreshed)
        await loadTenants()
      } catch (restoreError) {
        if (restoreError instanceof api.ApiError && restoreError.status === 401) {
          await clearSession()
          if (mounted) setSession(null)
        } else if (mounted) {
          setSession(saved)
          setError(`Could not refresh your workspace: ${errorMessage(restoreError)}`)
        }
      } finally {
        if (mounted) setLoading(false)
      }
    }

    restoreSession()
    return () => {
      mounted = false
    }
  }, [loadTenants])

  const signIn = useCallback(async (email: string, password: string) => {
    setError('')
    const response = await api.login(email.trim(), password)
    if (response.mfa_required && response.challenge_id) {
      setPendingMfa({ challengeId: response.challenge_id, demoCode: response.demo_code })
      return response
    }
    await completeAuthentication(response)
    return response
  }, [completeAuthentication])

  const verifyMfa = useCallback(async (code: string) => {
    if (!pendingMfa) throw new Error('No MFA challenge is active.')
    setError('')
    try {
      const response = await api.verifyMfa(pendingMfa.challengeId, code.trim())
      setPendingMfa(null)
      await completeAuthentication(response)
    } catch (mfaError) {
      setError(errorMessage(mfaError))
      throw mfaError
    }
  }, [completeAuthentication, pendingMfa])

  const cancelMfa = useCallback(() => {
    setPendingMfa(null)
    setError('')
  }, [])

  const selectTenant = useCallback(async (tenantId: number) => {
    if (!session) throw new Error('You must be signed in to switch workspaces.')
    setError('')
    const response = await api.switchTenant(tenantId)
    const user = { ...session.user, active_tenant_id: response.active_tenant_id }
    const nextSession = { ...session, user }
    await saveSession(nextSession)
    setSession(nextSession)
    setActiveTenantId(response.active_tenant_id)
  }, [session])

  const signOut = useCallback(async () => {
    await api.logout()
    setSession(null)
    setMemberships([])
    setActiveTenantId(null)
    setPendingMfa(null)
    setError('')
  }, [])

  const value = useMemo<AuthContextValue>(() => ({
    loading,
    error,
    session,
    user: session?.user || null,
    memberships,
    activeTenantId,
    pendingMfa,
    isAuthenticated: Boolean(session),
    signIn,
    verifyMfa,
    cancelMfa,
    selectTenant,
    signOut,
    clearError: () => setError(''),
  }), [activeTenantId, cancelMfa, error, loading, memberships, pendingMfa, selectTenant, session, signIn, signOut, verifyMfa])

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider.')
  return context
}

export function tenantName(membership: TenantMembership): string {
  const tenant: MobileTenant = membership.tenant
  return tenant?.name || tenant?.slug || 'Workspace'
}
