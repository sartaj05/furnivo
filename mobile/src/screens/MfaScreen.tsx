import { useState } from 'react'
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, SafeAreaView, StyleSheet, Text, TextInput, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'
import { useAuth } from '../auth/AuthContext'

export function MfaScreen() {
  const { pendingMfa, error, verifyMfa, cancelMfa, clearError } = useAuth()
  const [code, setCode] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit() {
    clearError()
    if (code.trim().length !== 6) return
    setBusy(true)
    try {
      await verifyMfa(code)
    } catch {
      // The auth context exposes the server error for the screen.
    } finally {
      setBusy(false)
    }
  }

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <KeyboardAvoidingView style={styles.container} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={styles.header}>
          <Text style={styles.eyebrow}>SECURITY CHECK</Text>
          <Text style={styles.title}>Enter your code</Text>
          <Text style={styles.subtitle}>We sent a six-digit verification code for this sign-in.</Text>
        </View>
        <View style={styles.card}>
          <Text style={styles.label}>Verification code</Text>
          <TextInput
            accessibilityLabel="MFA verification code"
            autoCapitalize="none"
            autoComplete="one-time-code"
            keyboardType="number-pad"
            maxLength={6}
            onChangeText={(value) => setCode(value.replace(/\D/g, ''))}
            placeholder="000000"
            placeholderTextColor="#94a3b8"
            style={styles.input}
            value={code}
          />
          {pendingMfa?.demoCode && <Text style={styles.demoCode}>Development code: {pendingMfa.demoCode}</Text>}
          {error && <Text style={styles.error}>{error}</Text>}
          <Pressable accessibilityRole="button" disabled={busy || code.length !== 6} onPress={submit} style={({ pressed }) => [styles.button, pressed && styles.buttonPressed, (busy || code.length !== 6) && styles.buttonDisabled]}>
            {busy ? <ActivityIndicator color="#ffffff" /> : <Text style={styles.buttonText}>Verify and continue</Text>}
          </Pressable>
          <Pressable accessibilityRole="button" disabled={busy} onPress={cancelMfa} style={styles.cancelButton}>
            <Text style={styles.cancelText}>Use a different account</Text>
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: '#0f172a' },
  container: { flex: 1, justifyContent: 'center', padding: 24, gap: 28 },
  header: { gap: 10 },
  eyebrow: { color: '#93c5fd', fontSize: 12, fontWeight: '700', letterSpacing: 1.5 },
  title: { color: '#ffffff', fontSize: 34, fontWeight: '800' },
  subtitle: { color: '#cbd5e1', fontSize: 16, lineHeight: 24 },
  card: { backgroundColor: '#ffffff', borderRadius: 20, padding: 20, gap: 12 },
  label: { color: '#334155', fontSize: 13, fontWeight: '700' },
  input: { backgroundColor: '#f8fafc', borderColor: '#cbd5e1', borderRadius: 10, borderWidth: 1, color: '#0f172a', fontSize: 26, fontWeight: '700', letterSpacing: 8, paddingHorizontal: 14, paddingVertical: 12, textAlign: 'center' },
  demoCode: { color: '#0369a1', fontSize: 14, fontWeight: '600' },
  error: { color: '#b91c1c', fontSize: 14, lineHeight: 20 },
  button: { alignItems: 'center', backgroundColor: '#2563eb', borderRadius: 10, justifyContent: 'center', minHeight: 50, marginTop: 4 },
  buttonPressed: { opacity: 0.85 },
  buttonDisabled: { opacity: 0.6 },
  buttonText: { color: '#ffffff', fontSize: 16, fontWeight: '700' },
  cancelButton: { alignItems: 'center', paddingVertical: 10 },
  cancelText: { color: '#2563eb', fontSize: 14, fontWeight: '700' },
})
