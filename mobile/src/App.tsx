import { useEffect, useRef, useState, useSyncExternalStore, type ComponentRef } from 'react';
import { fetch } from 'expo/fetch';
import * as SecureStore from 'expo-secure-store';
import {
  ActivityIndicator,
  AppState,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StatusBar,
  StyleSheet,
  Text,
  View,
} from 'react-native';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { AuthForm } from './AuthForm';
import { createAuthApi } from './authApi';
import { readApiConfig } from './config';
import { createDiscoveryApi } from './discoveryApi';
import { probeHealth, type HealthResult } from './health';
import { ManagerVenue } from './ManagerVenue';
import { PlayerDiscovery } from './PlayerDiscovery';
import { createPublicationApi } from './publicationApi';
import { navigationFor, SessionController } from './session';
import { createSessionStorage } from './sessionStorage';

const config = readApiConfig();
const origin = config.kind === 'ready' ? config.origin : undefined;
const storage = createSessionStorage(origin, {
  get: SecureStore.getItemAsync,
  set: (key, value) => SecureStore.setItemAsync(key, value, {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
  }),
  remove: SecureStore.deleteItemAsync,
});
const controller = new SessionController(
  createAuthApi(origin, fetch), storage, undefined, createPublicationApi(origin, fetch), createDiscoveryApi(origin, fetch),
);
type Tab = 'home' | 'account' | 'health';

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
  const state = useSyncExternalStore(controller.subscribe, controller.getSnapshot);
  const discovery = useSyncExternalStore(controller.discovery.subscribe, controller.discovery.getSnapshot);
  const healthContent = useHealth();
  const role = navigationFor(state);
  const [tab, setTab] = useState<Tab>('home');
  const [foreground, setForeground] = useState(AppState.currentState !== 'background');
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const homeTitle = role === 'player' ? 'Discover' : role === 'venue_manager' ? 'Venue' : 'Sign in';
  const tabs: { id: Tab; label: string }[] = [{ id: 'home', label: homeTitle }];
  if (role) tabs.push({ id: 'account', label: 'Account' });
  tabs.push({ id: 'health', label: 'Backend health' });
  const selectedTab = tab === 'account' && !role ? 'home' : tab;
  const submitting = state.kind === 'authenticating';
  const discoveryPage = discovery?.page.kind === 'detail' ? discovery.page.id : discovery?.page.kind;

  useEffect(() => {
    void controller.restore();
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active') {
        controller.foreground();
        setForeground(true);
      } else if (next === 'background') {
        controller.discovery.setFocused(false);
        setForeground(false);
      }
    });
    return () => {
      subscription.remove();
      controller.stop();
    };
  }, [controller]);

  useEffect(() => {
    controller.discovery.setFocused(tab === 'home' && foreground);
  }, [tab, foreground]);

  useEffect(() => {
    if (role === 'player' && selectedTab === 'home' && discoveryPage) scroll.current?.scrollTo({ y: 0, animated: false });
  }, [role, selectedTab, discoveryPage]);

  const signOut = () => {
    setTab('home');
    void controller.logout();
  };

  function content() {
    if (selectedTab === 'health') return healthContent;
    switch (state.kind) {
      case 'unauthenticated':
      case 'authenticating':
        return <AuthForm state={state} controller={controller} />;
      case 'restoring':
      case 'signing-out':
        return (
          <View style={styles.card}>
            <ActivityIndicator color="#205647" />
            <Text accessibilityLiveRegion="polite" style={styles.body}>
              {state.kind === 'restoring' ? 'Checking your session…' : 'Signing out…'}
            </Text>
            {state.kind === 'restoring' && <Button title="Sign out" onPress={signOut} />}
          </View>
        );
      case 'restore-error':
      case 'logout-error':
        return (
          <View style={styles.card}>
            <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.body}>
              {state.error}
            </Text>
            {state.kind === 'restore-error' &&
              <Button title="Retry session check" onPress={() => void controller.restore()} />}
            <Button
              title={state.kind === 'restore-error' ? 'Remove saved session' : 'Retry sign out'}
              onPress={signOut}
            />
          </View>
        );
      case 'authenticated':
        if (selectedTab === 'account') return (
          <View style={styles.card}>
            <Text accessibilityRole="header" style={styles.title}>Account</Text>
            <Text style={styles.body}>{state.account.email}</Text>
            <Text style={styles.body}>{role === 'player' ? 'Player' : 'Venue manager'}</Text>
            <Button title="Sign out" onPress={signOut} />
          </View>
        );
        if (role === 'venue_manager') return null;
        return discovery ? <PlayerDiscovery controller={controller.discovery} view={discovery} /> : null;
    }
  }

  return (
    <SafeAreaProvider>
      <SafeAreaView style={styles.screen}>
        <StatusBar barStyle="dark-content" />
        <View style={styles.header}>
          <Text style={styles.wordmark}>LineUp</Text>
        </View>
        <KeyboardAvoidingView style={styles.screen} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
          <ScrollView ref={scroll} contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
            {content()}
            {state.kind === 'authenticated' && role === 'venue_manager' && (
              <View style={selectedTab !== 'home' && styles.hidden}>
                <ManagerVenue key={`${state.account.id}:${state.account.authorized_venue_id}`}
                  controller={controller} session={state} />
              </View>
            )}
          </ScrollView>
          <View accessibilityRole="tablist" style={styles.navigation}>
            {tabs.map(({ id, label }) => (
              <Pressable
                key={id}
                accessibilityRole="tab"
                accessibilityState={{ selected: selectedTab === id, disabled: submitting }}
                disabled={submitting}
                onPress={() => setTab(id)}
                style={[styles.tab, selectedTab === id && styles.selected]}
              >
                <Text style={styles.tabText}>{label}</Text>
              </Pressable>
            ))}
          </View>
        </KeyboardAvoidingView>
      </SafeAreaView>
    </SafeAreaProvider>
  );
}

function Button({ title, onPress, disabled = false }: {
  title: string; onPress(): void; disabled?: boolean;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      disabled={disabled}
      onPress={onPress}
      style={[styles.button, disabled && styles.disabled]}
    >
      <Text style={styles.buttonText}>{title}</Text>
    </Pressable>
  );
}

function useHealth() {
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
    <>
      <Text accessibilityRole="header" style={styles.title}>Backend health</Text>
      {config.kind !== 'ready' ? (
        <Text style={styles.body}>
          {config.kind === 'missing'
            ? 'Backend URL is missing. Set EXPO_PUBLIC_API_BASE_URL to an HTTPS origin.'
            : 'Backend URL is invalid. Use an HTTPS origin without a path, query, or credentials.'}
        </Text>
      ) : (
        <View style={styles.card}>
          {checking && <ActivityIndicator color="#205647" />}
          <Text accessibilityLiveRegion="polite" style={styles.body}>{probeMessage}</Text>
          <Button
            title={result ? 'Retry' : 'Check backend'}
            disabled={checking}
            onPress={() => void checkHealth()}
          />
        </View>
      )}
    </>
  );
}

const styles = StyleSheet.create({
  hidden: { display: 'none' },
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
