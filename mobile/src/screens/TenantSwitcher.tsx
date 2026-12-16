import { useState } from 'react'
import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native'
import { tenantName, useAuth } from '../auth/AuthContext'

export function TenantSwitcher() {
  const { memberships, activeTenantId, selectTenant } = useAuth()
  const [busyTenantId, setBusyTenantId] = useState<number | null>(null)
  const [switchError, setSwitchError] = useState('')

  async function choose(tenantId: number) {
    if (tenantId === activeTenantId) return
    setBusyTenantId(tenantId)
    setSwitchError('')
    try {
      await selectTenant(tenantId)
    } catch (error) {
      setSwitchError(error instanceof Error ? error.message : 'Could not switch workspace.')
    } finally {
      setBusyTenantId(null)
    }
  }

  return (
    <View style={styles.container}>
      <Text style={styles.label}>WORKSPACE</Text>
      {memberships.length === 0 && <Text style={styles.empty}>No active workspace memberships were found.</Text>}
      {memberships.map((membership) => {
        const tenantId = membership.tenant.id
        const active = tenantId === activeTenantId
        return (
          <Pressable accessibilityRole="button" disabled={active || busyTenantId !== null} key={tenantId} onPress={() => choose(tenantId)} style={({ pressed }) => [styles.workspace, active && styles.workspaceActive, pressed && !active && styles.workspacePressed]}>
            <View style={styles.workspaceText}>
              <Text style={[styles.name, active && styles.activeName]}>{tenantName(membership)}</Text>
              <Text style={[styles.meta, active && styles.activeMeta]}>{membership.role} · {membership.tenant.plan || 'Workspace'}</Text>
            </View>
            {busyTenantId === tenantId && <ActivityIndicator color="#ffffff" />}
            {active && <Text style={styles.activeMark}>Active</Text>}
          </Pressable>
        )
      })}
      {switchError && <Text style={styles.error}>{switchError}</Text>}
    </View>
  )
}

const styles = StyleSheet.create({
  container: { gap: 8 },
  label: { color: '#93c5fd', fontSize: 11, fontWeight: '800', letterSpacing: 1.2 },
  empty: { color: '#cbd5e1', fontSize: 14 },
  workspace: { alignItems: 'center', backgroundColor: '#1e293b', borderColor: '#334155', borderRadius: 12, borderWidth: 1, flexDirection: 'row', justifyContent: 'space-between', padding: 13 },
  workspaceActive: { backgroundColor: '#1d4ed8', borderColor: '#60a5fa' },
  workspacePressed: { opacity: 0.75 },
  workspaceText: { flex: 1, gap: 4 },
  name: { color: '#f8fafc', fontSize: 15, fontWeight: '700' },
  activeName: { color: '#ffffff' },
  meta: { color: '#94a3b8', fontSize: 12 },
  activeMeta: { color: '#dbeafe' },
  activeMark: { color: '#ffffff', fontSize: 12, fontWeight: '700' },
  error: { color: '#fecaca', fontSize: 13, lineHeight: 18 },
})
