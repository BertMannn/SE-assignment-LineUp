import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type ComponentRef } from 'react';
import { fetch } from 'expo/fetch';
import { randomUUID } from 'expo-crypto';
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
import { createDiscoveryApi, type DiscoveryResult } from './discoveryApi';
import { createEnrollmentApi, type JoinIntent } from './enrollmentApi';
import { EnrollmentController } from './enrollments';
import { createEnrollmentStorage } from './enrollmentStorage';
import { probeHealth, type HealthResult } from './health';
import { ManagerVenue, VenueActivities } from './ManagerVenue';
import { createNotificationsApi, notificationText, type Notification } from './notificationsApi';
import { PlayerDiscovery } from './PlayerDiscovery';
import { JoinActivity, MyGames } from './PlayerEnrollments';
import type { MethodsView } from './paymentMethods';
import { createPaymentMethodsApi } from './paymentMethodsApi';
import { createPublicationApi } from './publicationApi';
import { navigationFor, SessionController } from './session';
import { createSessionStorage } from './sessionStorage';

const config = readApiConfig();
const origin = config.kind === 'ready' ? config.origin : undefined;
const secure = {
  get: SecureStore.getItemAsync,
  set: (key: string, value: string) => SecureStore.setItemAsync(key, value, {
    keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
  }),
  remove: SecureStore.deleteItemAsync,
};
const storage = createSessionStorage(origin, secure);
const enrollments = new EnrollmentController(createEnrollmentStorage(origin, secure), randomUUID);
const controller = new SessionController(
  createAuthApi(origin, fetch), storage, undefined, createPublicationApi(origin, fetch), createDiscoveryApi(origin, fetch),
  createPaymentMethodsApi(origin, fetch), { controller: enrollments, api: createEnrollmentApi(origin, fetch) },
  createNotificationsApi(origin, fetch),
);
type Tab = 'home' | 'account' | 'health' | 'methods' | 'games' | 'notifications' | 'venue-activities';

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
  const methods = useSyncExternalStore(controller.paymentMethods.subscribe, controller.paymentMethods.getSnapshot);
  const enrollment = useSyncExternalStore(enrollments.subscribe, enrollments.getSnapshot);
  const healthContent = useHealth();
  const role = navigationFor(state);
  const [tab, setTab] = useState<Tab>('home');
  const [foreground, setForeground] = useState(
    AppState.currentState !== 'background' && AppState.currentState !== 'inactive',
  );
  const [methodsBack, setMethodsBack] = useState<'home' | 'account'>('account');
  const scroll = useRef<ComponentRef<typeof ScrollView>>(null);
  const homeTitle = role === 'player' ? 'Discover' : role === 'venue_manager' ? 'Venue' : 'Sign in';
  const tabs: { id: Tab; label: string }[] = [{ id: 'home', label: homeTitle }];
  if (role === 'player') tabs.push({ id: 'games', label: 'My Games' });
  if (role) tabs.push({ id: 'account', label: 'Account' });
  tabs.push({ id: 'health', label: 'Backend health' });
  const playerTab = tab === 'methods' || tab === 'games' || tab === 'notifications';
  const selectedTab = (tab === 'account' && !role) || (playerTab && role !== 'player') ||
    (tab === 'venue-activities' && role !== 'venue_manager') ? 'home' : tab;
  const selectedTabRef = useRef(selectedTab);
  selectedTabRef.current = selectedTab;
  const navigationTab = selectedTab === 'methods' || selectedTab === 'notifications' ? 'account'
    : selectedTab === 'venue-activities' ? 'home' : selectedTab;
  const submitting = state.kind === 'authenticating';
  const discoveryPage = discovery?.page.kind === 'detail' ? discovery.page.id : discovery?.page.kind;

  useEffect(() => {
    void controller.restore();
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active') {
        controller.foreground();
        setForeground(true);
      } else {
        controller.discovery.setFocused(false);
        controller.paymentMethods.setFocused(false);
        enrollments.setVisibility(false, false);
        setForeground(false);
      }
    });
    return () => {
      subscription.remove();
      enrollments.setVisibility(false, false);
      controller.stop();
    };
  }, [controller]);

  useEffect(() => {
    controller.discovery.setFocused(tab === 'home' && foreground);
  }, [tab, foreground]);

  useEffect(() => {
    controller.paymentMethods.setFocused(foreground && (tab === 'methods' ||
      tab === 'home' && discovery?.page.kind === 'detail'));
    if (tab === 'methods') scroll.current?.scrollTo({ y: 0, animated: false });
  }, [tab, foreground, discovery?.page.kind]);

  useEffect(() => {
    enrollments.setVisibility(selectedTab === 'games', foreground);
  }, [selectedTab, foreground]);

  useEffect(() => {
    if (selectedTab === 'games') scroll.current?.scrollTo({ y: 0, animated: false });
  }, [selectedTab, enrollment.detailId]);

  useEffect(() => {
    if (playerTab && (state.kind === 'unauthenticated' || role === 'venue_manager')) setTab('home');
    if (tab === 'venue-activities' && (state.kind === 'unauthenticated' || role === 'player')) setTab('home');
  }, [tab, playerTab, role, state.kind]);

  useEffect(() => {
    if (selectedTab === 'notifications' || selectedTab === 'venue-activities') {
      scroll.current?.scrollTo({ y: 0, animated: false });
    }
  }, [selectedTab]);

  useEffect(() => {
    if (role === 'player' && selectedTab === 'home' && discoveryPage) scroll.current?.scrollTo({ y: 0, animated: false });
  }, [role, selectedTab, discoveryPage]);

  const signOut = () => {
    setTab('home');
    void controller.logout();
  };
  const refreshRejected = (method?: boolean) => {
    if (method) {
      controller.paymentMethods.clearProtectedData();
      void controller.paymentMethods.refresh();
    } else {
      void controller.discovery.refresh();
    }
  };
  const goToEnrollment = (result: unknown) => {
    if (result && selectedTabRef.current === 'home') setTab('games');
  };
  const recover = (intent: JoinIntent, retry: boolean) => {
    void enrollments.recover(intent, retry, refreshRejected)?.then(goToEnrollment);
  };
  const openMethods = (from: 'home' | 'account') => {
    setMethodsBack(from);
    setTab('methods');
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
        if (selectedTab === 'venue-activities') return foreground &&
          <VenueActivities key={`${state.account.id}:${state.account.authorized_venue_id}`}
            controller={controller} session={state} back={() => setTab('home')} />;
        if (selectedTab === 'notifications') return foreground && <PlayerNotifications key={state.account.id}
          back={() => setTab('account')}
          open={id => {
            controller.discovery.openPublished(id);
            setTab('home');
          }} />;
        if (selectedTab === 'games') return <MyGames view={enrollment} controller={enrollments} recover={recover}
          refreshDiscovery={() => void controller.discovery.refresh()} />;
        if (selectedTab === 'methods') return <PaymentMethods view={methods} back={() => setTab(methodsBack)} />;
        if (selectedTab === 'account') return (
          <View style={styles.card}>
            <Text accessibilityRole="header" style={styles.title}>Account</Text>
            <Text style={styles.body}>{state.account.email}</Text>
            <Text style={styles.body}>{role === 'player' ? 'Player' : 'Venue manager'}</Text>
            {role === 'player' && <Button title="Payment methods" onPress={() => openMethods('account')} />}
            {role === 'player' && <Button title="Notifications" onPress={() => setTab('notifications')} />}
            <Button title="Sign out" onPress={signOut} />
          </View>
        );
        if (role === 'venue_manager') return null;
        if (!discovery) return null;
        const page = discovery.page;
        return <PlayerDiscovery controller={controller.discovery} view={discovery}
          join={page.kind === 'detail' && page.result.kind === 'ready' &&
            <JoinActivity activity={page.result.data} view={enrollment} methods={methods}
              manage={() => openMethods('home')} recover={recover} load={() => void enrollments.loadIntents()}
              submit={() => {
                const current = controller.discovery.getSnapshot()?.page;
                if (current?.kind === 'detail' && current.result.kind === 'ready' && current.id === page.id) {
                  void enrollments.join(current.result.data, controller.paymentMethods.getSnapshot(), refreshRejected)
                    .then(goToEnrollment);
                }
              }} />} />;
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
                  controller={controller} session={state} monitor={() => setTab('venue-activities')} />
              </View>
            )}
          </ScrollView>
          <View accessibilityRole="tablist" style={styles.navigation}>
            {tabs.map(({ id, label }) => (
              <Pressable
                key={id}
                accessibilityRole="tab"
                accessibilityState={{ selected: navigationTab === id, disabled: submitting }}
                disabled={submitting}
                onPress={() => setTab(id)}
                style={[styles.tab, navigationTab === id && styles.selected]}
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

function PlayerNotifications({ open, back }: { open(id: string): void; back(): void }) {
  const [result, setResult] = useState<DiscoveryResult<Notification[]>>();
  const request = useRef<AbortController | null>(null);
  const refresh = useCallback(() => {
    request.current?.abort();
    const active = new AbortController();
    request.current = active;
    setResult(undefined);
    void controller.loadNotifications(active.signal).then(next => {
      if (!active.signal.aborted) setResult(next);
    });
  }, []);

  useEffect(() => {
    refresh();
    return () => request.current?.abort();
  }, [refresh]);

  return <>
    <Text accessibilityRole="header" style={styles.title}>Notifications</Text>
    <Button title="Back to Account" onPress={back} />
    <Button title="Refresh notifications" onPress={refresh} />
    {!result && <Text accessibilityLiveRegion="polite" style={styles.body}>Loading notifications…</Text>}
    {result && !result.ok && <Text accessibilityRole="alert" style={styles.body}>
      Unable to load notifications. Try refreshing.
    </Text>}
    {result?.ok && (result.data.length === 0
      ? <Text style={styles.body}>You have no notifications yet.</Text>
      : result.data.map(row => {
        const { message, timestamp } = notificationText(row);
        return <View key={row.id} style={styles.card}>
          <Text style={styles.body}>{message}</Text>
          <Text style={styles.body}>{timestamp}</Text>
          <Button title="View activity details" onPress={() => open(row.activity_id)} />
        </View>;
      }))}
  </>;
}

function PaymentMethods({ view, back }: { view: MethodsView | null; back(): void }) {
  const busy = !view || view.phase !== 'idle';
  return (
    <>
      <Button title="Back" onPress={back} />
      <Text accessibilityRole="header" style={styles.title}>Payment methods</Text>
      <Text style={styles.body}>These methods are simulated. No real payments are processed.</Text>
      <View style={styles.card}>
        {busy && <ActivityIndicator color="#205647" />}
        {view?.phase === 'registering' && <Text accessibilityLiveRegion="polite" style={styles.body}>Registering method…</Text>}
        {(!view || view.phase === 'loading') &&
          <Text accessibilityLiveRegion="polite" style={styles.body}>Loading payment methods…</Text>}
        {view && view.recovery !== 'none' && (
          <Text accessibilityLiveRegion="polite" style={styles.body}>
            {view.recovery === 'required'
              ? 'The registration outcome is unknown. Refresh your methods before registering again.'
              : 'Methods refreshed. Check the list for your registration and select a method. If needed, register another explicitly.'}
          </Text>
        )}
        {view?.error && <Text accessibilityRole="alert" style={styles.body}>{view.error}</Text>}
        {view?.methods?.length === 0 && <Text style={styles.body}>You have no simulated payment methods.</Text>}
        {view?.methods?.map(method => {
          const selected = method.id === view.selected;
          return (
            <Pressable key={method.id} accessibilityRole="radio" accessibilityState={{ checked: selected, disabled: busy }}
              disabled={busy} onPress={() => controller.paymentMethods.select(method.id)}
              style={[styles.method, selected && styles.selected]}>
              <Text style={styles.body}>Simulated method · {method.id.slice(0, 8)}</Text>
              <Text style={styles.body}>{method.registered_at.slice(0, 19).replace('T', ' ')} UTC{selected ? ' · Selected' : ''}</Text>
            </Pressable>
          );
        })}
        <Button title="Refresh methods" disabled={busy} onPress={() => void controller.paymentMethods.refresh()} />
        <Button title="Register simulated method" disabled={busy || !view?.methods || view.recovery === 'required'}
          onPress={() => void controller.paymentMethods.register()} />
      </View>
    </>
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
  method: { alignSelf: 'stretch', minHeight: 44, padding: 10, borderRadius: 10, borderWidth: 1, borderColor: '#aabbb3' },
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
