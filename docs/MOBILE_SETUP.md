# P2.05 mobile foundation

The Expo Go app opens on Discover. A typed two-tab shell keeps Discover and the development-facing Backend health screen reachable using React state. Role navigation and product screens can be added when their tasks land. Safe-area insets use the native module already included in Expo Go on iOS and Android. [Expo SDK 58 safe-area documentation](https://docs.expo.dev/versions/v58.0.0/sdk/safe-area-context/)

## Open in Expo Go

From the repository root in PowerShell, with Node.js 22.23.5 and npm 11.17.0 active:

```powershell
Set-Location mobile
npm.cmd ci --engine-strict
node node_modules/expo/bin/cli start --go --lan
```

If Expo Go requests authentication, run `node node_modules/expo/bin/cli login` and use the same account on the iPhone. Connect the phone and computer to the same Wi-Fi and scan the terminal's QR code with the iPhone camera. Check that LineUp opens to Discover, then tap **Backend health** and return to **Discover**. Record the device OS and Expo Go version with the result. [Expo Go device setup](https://docs.expo.dev/get-started/start-developing/#open-the-app-on-your-device)

## Verify the health screen

`EXPO_PUBLIC_API_BASE_URL` is public and bundled into the app. It accepts an HTTPS origin with an optional port and optional trailing slash. Enter it in ignored `mobile/.env` or set it in the shell that starts Expo. Leave it unset to verify the missing-configuration message. Use `https://lineup.example.invalid` to verify the failure and **Retry** states without a reachable backend. Reload the app after an environment change so Metro can embed the new value. The probe calls the unversioned `GET /health`, omits credentials, rejects redirects, expects HTTP 200 with `{"status":"ok"}`, and times out after eight seconds. Device launch checks Metro connectivity. P2.06 supplies the TLS proxy and P2.07 verifies trusted HTTPS from the phone. [Expo public environment variables](https://docs.expo.dev/guides/environment-variables/)

## Physical-device evidence

The project owner verified LineUp on a physical iPhone running iOS 27.2 and Expo Go 58.0.5, connected over Metro LAN to the Windows development host. LineUp opened to **Discover**, both tabs worked, missing configuration displayed the expected message, and an unreachable HTTPS origin displayed **Unable to reach the backend over HTTPS.** **Retry** worked without crashing. The owner captured three screenshots. P2.07 subsequently verified trusted backend HTTPS on the iPhone 17. Android physical-device execution remains pending. [P2.07 device evidence](EXPO_HTTPS_VERIFICATION.md#expo-go-evidence)

Use the [local HTTPS guide](LOCAL_HTTPS.md) to prepare the iPhone and set its API origin.
