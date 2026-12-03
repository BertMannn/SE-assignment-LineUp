import { useRef, useState } from 'react';
import { fetch } from 'expo/fetch';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StatusBar,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { readApiConfig } from './config';
import { probeHealth, type HealthResult } from './health';

const tabs = ['Discover', 'Backend health'] as const;
const config = readApiConfig();

function healthMessage(result: HealthResult): string {
  switch (result.kind) {
    case 'healthy':
      return 'Backend is responding.';
    case 'unavailable':
      return `Backend returned HTTP ${result.statusCode}.`;
    case 'invalid-response':
      return 'Backend returned an unexpected health response.';
    case 'network-error':
      return 'Unable to reach the backend over HTTPS.';
    case 'timeout':
      return 'The backend did not respond in time.';
  }
}

export default function App() {
  const [tab, setTab] = useState<(typeof tabs)[number]>('Discover');
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState<HealthResult>();
  const probeInFlight = useRef(false);
  const probeMessage = checking
    ? 'Checking backend…'
    : result
      ? healthMessage(result)
      : 'Check whether the backend is responding.';

  async function checkHealth() {
    if (config.kind !== 'ready' || probeInFlight.current) return;
    probeInFlight.current = true;
    setChecking(true);
    try {
      setResult(await probeHealth(config.origin, fetch));
    } finally {
      probeInFlight.current = false;
      setChecking(false);
    }
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.screen}>
        <StatusBar barStyle="dark-content" />
        <View style={styles.header}>
          <Text style={styles.wordmark}>LineUp</Text>
        </View>
        <ScrollView contentContainerStyle={styles.content}>
          <Text accessibilityRole="header" style={styles.title}>
            {tab}
          </Text>
          {tab === 'Discover' ? (
            <Text style={styles.body}>Activity discovery is pending.</Text>
          ) : config.kind !== 'ready' ? (
            <Text style={styles.body}>
              {config.kind === 'missing'
                ? 'Backend URL is missing. Set EXPO_PUBLIC_API_BASE_URL to an HTTPS origin.'
                : 'Backend URL is invalid. Use an HTTPS origin without a path, query, or credentials.'}
            </Text>
          ) : (
            <View style={styles.card}>
              {checking && <ActivityIndicator color="#205647" />}
              <Text accessibilityLiveRegion="polite" style={styles.body}>
                {probeMessage}
              </Text>
              <Pressable
                accessibilityRole="button"
                disabled={checking}
                onPress={() => void checkHealth()}
                style={[styles.button, checking && styles.disabled]}
              >
                <Text style={styles.buttonText}>{result ? 'Retry' : 'Check backend'}</Text>
              </Pressable>
            </View>
          )}
        </ScrollView>
        <View accessibilityRole="tablist" style={styles.navigation}>
          {tabs.map((destination) => (
            <Pressable
              key={destination}
              accessibilityRole="tab"
              accessibilityState={{ selected: tab === destination }}
              onPress={() => setTab(destination)}
              style={[styles.tab, tab === destination && styles.selected]}
            >
              <Text style={styles.tabText}>{destination}</Text>
            </Pressable>
          ))}
        </View>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f5f7f3' },
  header: { paddingHorizontal: 24, paddingVertical: 16 },
  wordmark: { color: '#205647', fontSize: 24, fontWeight: '800' },
  content: { padding: 24, gap: 16 },
  title: { color: '#142f28', fontSize: 32, fontWeight: '700' },
  body: { color: '#38534a', fontSize: 16, lineHeight: 24 },
  card: {
    alignItems: 'flex-start', gap: 16, padding: 20, borderRadius: 16, backgroundColor: '#fff',
  },
  button: {
    minHeight: 44, justifyContent: 'center', paddingHorizontal: 16,
    borderRadius: 10, backgroundColor: '#205647',
  },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  disabled: { opacity: 0.6 },
  navigation: {
    flexDirection: 'row', gap: 8, padding: 12,
    borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: '#aabbb3',
  },
  tab: {
    flex: 1, alignItems: 'center', justifyContent: 'center',
    minHeight: 48, padding: 8, borderRadius: 10,
  },
  selected: { backgroundColor: '#dcebe3' },
  tabText: { color: '#205647', textAlign: 'center', fontSize: 15, fontWeight: '600' },
});
