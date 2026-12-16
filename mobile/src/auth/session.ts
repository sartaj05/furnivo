import * as SecureStore from 'expo-secure-store'
import type { MobileUser, Session } from '../types/auth'

const SESSION_KEY = 'furnivo.mobile.session'

export async function readSession(): Promise<Session | null> {
  const raw = await SecureStore.getItemAsync(SESSION_KEY)
  if (!raw) return null

  try {
    return JSON.parse(raw) as Session
  } catch {
    await clearSession()
    return null
  }
}

export async function saveSession(session: Session): Promise<void> {
  await SecureStore.setItemAsync(SESSION_KEY, JSON.stringify(session))
}

export async function clearSession(): Promise<void> {
  await SecureStore.deleteItemAsync(SESSION_KEY)
}

export async function saveAuthResponse(response: { token?: string; user?: MobileUser; mode?: string }): Promise<Session> {
  if (!response.token || !response.user) {
    throw new Error('The authentication response did not include a session.')
  }

  const session: Session = {
    token: response.token,
    user: response.user,
    mode: response.mode || 'api',
  }
  await saveSession(session)
  return session
}
