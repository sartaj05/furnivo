import { StyleSheet, Text, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'
import { APP_NAME, API_URL } from '../config'

export function WelcomeScreen() {
  return (
    <View style={styles.container}>
      <StatusBar style="light" />
      <View style={styles.card}>
        <Text style={styles.eyebrow}>MOBILE FOUNDATION</Text>
        <Text style={styles.title}>{APP_NAME}</Text>
        <Text style={styles.description}>
          The mobile app foundation is ready. Authentication, secure session storage, and the shared API client are prepared for the next mobile feature.
        </Text>
        <View style={styles.endpointBox}>
          <Text style={styles.endpointLabel}>API endpoint</Text>
          <Text style={styles.endpoint}>{API_URL}</Text>
        </View>
      </View>
    </View>
  )
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#0f172a',
    justifyContent: 'center',
    padding: 24,
  },
  card: {
    backgroundColor: '#172554',
    borderRadius: 24,
    padding: 28,
    gap: 16,
  },
  eyebrow: {
    color: '#93c5fd',
    fontSize: 12,
    fontWeight: '700',
    letterSpacing: 1.4,
  },
  title: {
    color: '#ffffff',
    fontSize: 40,
    fontWeight: '800',
  },
  description: {
    color: '#dbeafe',
    fontSize: 16,
    lineHeight: 24,
  },
  endpointBox: {
    backgroundColor: '#0f172a',
    borderRadius: 12,
    padding: 14,
    gap: 6,
  },
  endpointLabel: {
    color: '#93c5fd',
    fontSize: 12,
    fontWeight: '700',
  },
  endpoint: {
    color: '#ffffff',
    fontSize: 13,
  },
})
