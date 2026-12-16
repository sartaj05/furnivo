import { useState } from 'react'
import { Pressable, SafeAreaView, ScrollView, StyleSheet, Text, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'
import { useAuth } from '../auth/AuthContext'
import { getRoleNavigation } from '../navigation/roleNavigation'
import { TenantSwitcher } from './TenantSwitcher'

export function RoleHomeScreen() {
  const { user, signOut } = useAuth()
  const navigation = getRoleNavigation(user?.role)
  const [selectedKey, setSelectedKey] = useState(navigation[0]?.key || 'dashboard')
  const selected = navigation.find((item) => item.key === selectedKey) || navigation[0]

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.header}>
          <View style={styles.headerText}>
            <Text style={styles.eyebrow}>FURNIVO MOBILE</Text>
            <Text style={styles.title}>Hello, {user?.name || 'there'}</Text>
            <Text style={styles.role}>{user?.role || 'client'} access</Text>
          </View>
          <Pressable accessibilityRole="button" onPress={() => void signOut()} style={styles.signOutButton}>
            <Text style={styles.signOutText}>Sign out</Text>
          </Pressable>
        </View>

        <TenantSwitcher />

        <View style={styles.section}>
          <Text style={styles.sectionTitle}>Your navigation</Text>
          <View style={styles.navigationGrid}>
            {navigation.map((item) => {
              const active = item.key === selected?.key
              return (
                <Pressable accessibilityRole="button" key={item.key} onPress={() => setSelectedKey(item.key)} style={({ pressed }) => [styles.navigationItem, active && styles.navigationItemActive, pressed && styles.navigationPressed]}>
                  <Text style={[styles.navigationLabel, active && styles.navigationLabelActive]}>{item.label}</Text>
                  <Text style={[styles.navigationDescription, active && styles.navigationDescriptionActive]}>{item.description}</Text>
                </Pressable>
              )
            })}
          </View>
        </View>

        {selected && (
          <View style={styles.detailCard}>
            <Text style={styles.detailEyebrow}>ROLE-BASED ACCESS</Text>
            <Text style={styles.detailTitle}>{selected.label}</Text>
            <Text style={styles.detailText}>{selected.description}</Text>
            <Text style={styles.detailNote}>The feature screen for this module will be added in the next mobile update.</Text>
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { backgroundColor: '#0f172a', flex: 1 },
  content: { gap: 26, padding: 22, paddingBottom: 40 },
  header: { alignItems: 'flex-start', flexDirection: 'row', justifyContent: 'space-between' },
  headerText: { flex: 1, gap: 7 },
  eyebrow: { color: '#93c5fd', fontSize: 11, fontWeight: '800', letterSpacing: 1.4 },
  title: { color: '#ffffff', fontSize: 28, fontWeight: '800' },
  role: { color: '#cbd5e1', fontSize: 14, textTransform: 'capitalize' },
  signOutButton: { borderColor: '#475569', borderRadius: 9, borderWidth: 1, paddingHorizontal: 12, paddingVertical: 9 },
  signOutText: { color: '#e2e8f0', fontSize: 13, fontWeight: '700' },
  section: { gap: 12 },
  sectionTitle: { color: '#f8fafc', fontSize: 18, fontWeight: '800' },
  navigationGrid: { gap: 10 },
  navigationItem: { backgroundColor: '#1e293b', borderColor: '#334155', borderRadius: 14, borderWidth: 1, gap: 5, padding: 16 },
  navigationItemActive: { backgroundColor: '#1d4ed8', borderColor: '#60a5fa' },
  navigationPressed: { opacity: 0.8 },
  navigationLabel: { color: '#f8fafc', fontSize: 16, fontWeight: '700' },
  navigationLabelActive: { color: '#ffffff' },
  navigationDescription: { color: '#94a3b8', fontSize: 13, lineHeight: 19 },
  navigationDescriptionActive: { color: '#dbeafe' },
  detailCard: { backgroundColor: '#ffffff', borderRadius: 18, gap: 10, padding: 20 },
  detailEyebrow: { color: '#2563eb', fontSize: 11, fontWeight: '800', letterSpacing: 1.2 },
  detailTitle: { color: '#0f172a', fontSize: 26, fontWeight: '800' },
  detailText: { color: '#334155', fontSize: 15, lineHeight: 23 },
  detailNote: { color: '#64748b', fontSize: 13, lineHeight: 19 },
})
