import { useState } from 'react'
import { ActivityIndicator, KeyboardAvoidingView, Platform, Pressable, SafeAreaView, StyleSheet, Text, TextInput, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'
import { useAuth } from '../auth/AuthContext'
import { MfaScreen } from './MfaScreen'

export function LoginScreen() {
  const { error, pendingMfa, signIn, clearError } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [localError, setLocalError] = useState('')

  if (pendingMfa) return <MfaScreen />

  async function submit() {
    clearError()
    setLocalError('')
    if (!email.trim() || !password) {
      setLocalError('Enter your email and password.')
      return
    }
    setBusy(true)
    try {
      await signIn(email, password)
    } catch (signInError) {
      setLocalError(signInError instanceof Error ? signInError.message : 'Sign in failed.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <KeyboardAvoidingView style={styles.container} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
        <View style={styles.brandBlock}>
          <Text style={styles.eyebrow}>FURNIVO MOBILE</Text>
          <Text style={styles.title}>Welcome back</Text>
          <Text style={styles.subtitle}>Sign in to manage your workspace from anywhere.</Text>
        </View>

        <View style={styles.formCard}>
          <Text style={styles.label}>Email</Text>
          <TextInput
            accessibilityLabel="Email"
            autoCapitalize="none"
            autoComplete="email"
            keyboardType="email-address"
            onChangeText={setEmail}
            placeholder="you@example.com"
            placeholderTextColor="#94a3b8"
            style={styles.input}
            value={email}
          />
          <Text style={styles.label}>Password</Text>
          <TextInput
            accessibilityLabel="Password"
            autoCapitalize="none"
            autoComplete="password"
            onChangeText={setPassword}
            placeholder="Your password"
            placeholderTextColor="#94a3b8"
            secureTextEntry
            style={styles.input}
            value={password}
          />
          {(localError || error) && <Text style={styles.error}>{localError || error}</Text>}
          <Pressable accessibilityRole="button" disabled={busy} onPress={submit} style={({ pressed }) => [styles.button, pressed && styles.buttonPressed, busy && styles.buttonDisabled]}>
            {busy ? <ActivityIndicator color="#ffffff" /> : <Text style={styles.buttonText}>Sign in</Text>}
          </Pressable>
        </View>
      </KeyboardAvoidingView>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { flex: 1, backgroundColor: '#0f172a' },
  container: { flex: 1, justifyContent: 'center', padding: 24, gap: 28 },
  brandBlock: { gap: 10 },
  eyebrow: { color: '#93c5fd', fontSize: 12, fontWeight: '700', letterSpacing: 1.5 },
  title: { color: '#ffffff', fontSize: 38, fontWeight: '800' },
  subtitle: { color: '#cbd5e1', fontSize: 16, lineHeight: 24 },
  formCard: { backgroundColor: '#ffffff', borderRadius: 20, padding: 20, gap: 10 },
  label: { color: '#334155', fontSize: 13, fontWeight: '700', marginTop: 4 },
  input: { backgroundColor: '#f8fafc', borderColor: '#cbd5e1', borderRadius: 10, borderWidth: 1, color: '#0f172a', fontSize: 16, paddingHorizontal: 14, paddingVertical: 13 },
  error: { color: '#b91c1c', fontSize: 14, lineHeight: 20 },
  button: { alignItems: 'center', backgroundColor: '#2563eb', borderRadius: 10, justifyContent: 'center', minHeight: 50, marginTop: 6 },
  buttonPressed: { opacity: 0.85 },
  buttonDisabled: { opacity: 0.6 },
  buttonText: { color: '#ffffff', fontSize: 16, fontWeight: '700' },
})
