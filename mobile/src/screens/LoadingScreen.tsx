import { ActivityIndicator, SafeAreaView, StyleSheet, Text, View } from 'react-native'
import { StatusBar } from 'expo-status-bar'

export function LoadingScreen() {
  return (
    <SafeAreaView style={styles.safeArea}>
      <StatusBar style="light" />
      <View style={styles.container}>
        <ActivityIndicator color="#93c5fd" size="large" />
        <Text style={styles.title}>Loading Furnivo</Text>
        <Text style={styles.subtitle}>Checking your secure session.</Text>
      </View>
    </SafeAreaView>
  )
}

const styles = StyleSheet.create({
  safeArea: { backgroundColor: '#0f172a', flex: 1 },
  container: { alignItems: 'center', flex: 1, gap: 12, justifyContent: 'center', padding: 24 },
  title: { color: '#ffffff', fontSize: 24, fontWeight: '800' },
  subtitle: { color: '#cbd5e1', fontSize: 15 },
})
