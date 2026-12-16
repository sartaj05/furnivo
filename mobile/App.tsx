import { AuthProvider, useAuth } from './src/auth/AuthContext'
import { LoadingScreen } from './src/screens/LoadingScreen'
import { LoginScreen } from './src/screens/LoginScreen'
import { RoleHomeScreen } from './src/screens/RoleHomeScreen'

export default function App() {
  return (
    <AuthProvider>
      <AppContent />
    </AuthProvider>
  )
}

function AppContent() {
  const { loading, isAuthenticated } = useAuth()
  if (loading) return <LoadingScreen />
  if (!isAuthenticated) return <LoginScreen />
  return <RoleHomeScreen />
}
