# Furnivo Mobile

Expo React Native TypeScript application for Furnivo. This app lives beside the existing `frontend/` and `backend/` folders and uses the Flask API as its backend.

## Start locally

```powershell
cd mobile
Copy-Item .env.example .env
npm install
npm run start
```

Set `EXPO_PUBLIC_API_URL` in `.env` to the reachable backend URL. For a physical device, `localhost` means the device itself; use the development machine's LAN IP instead, for example `http://192.168.1.10:5000/api`.

## Current foundation

- Expo React Native with TypeScript
- Shared API request client for the existing `/api` routes
- Secure session storage using `expo-secure-store`
- Login and MFA verification UI connected to the existing auth endpoints
- Secure session restoration and logout
- Tenant list loading and workspace switching
- Role-based navigation for admin, sales, designer, workshop, installer, accountant, and client users

Offline sync, camera/GPS workflows, push notifications, customer features, and field/workshop screens will be added in later mobile features.
