import { useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import type { SessionController, SessionState } from './session';

type Props = {
  state: Extract<SessionState, { kind: 'unauthenticated' | 'authenticating' }>;
  controller: SessionController;
};

export function AuthForm({ state, controller }: Props) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const busy = state.kind === 'authenticating';
  const registering = mode === 'register';

  async function submit() {
    const enteredPassword = password;
    setPassword('');
    const success = await controller.submit(mode, { email, password: enteredPassword });
    if (registering && success) setMode('login');
  }

  return (
    <View style={styles.form}>
      <Text accessibilityRole="header" style={styles.title}>
        {registering ? 'Create a player account' : 'Sign in'}
      </Text>
      <Text style={styles.label}>Email</Text>
      <TextInput
        accessibilityLabel="Email"
        autoCapitalize="none"
        autoComplete="email"
        autoCorrect={false}
        editable={!busy}
        inputMode="email"
        onChangeText={setEmail}
        style={styles.input}
        value={email}
      />
      <Text style={styles.label}>Password</Text>
      {registering && <Text style={styles.hint}>Use 15 to 128 characters.</Text>}
      <TextInput
        accessibilityLabel="Password"
        autoCapitalize="none"
        autoComplete={registering ? 'new-password' : 'current-password'}
        autoCorrect={false}
        editable={!busy}
        onChangeText={setPassword}
        onSubmitEditing={() => { if (!busy) void submit(); }}
        returnKeyType="go"
        secureTextEntry
        style={styles.input}
        value={password}
      />
      {state.kind === 'unauthenticated' && state.error &&
        <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.error}>
          {state.error}
        </Text>}
      {state.kind === 'unauthenticated' && state.notice &&
        <Text accessibilityLiveRegion="polite" style={styles.hint}>{state.notice}</Text>}
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ disabled: busy, busy }}
        disabled={busy}
        onPress={() => void submit()}
        style={[styles.button, busy && styles.disabled]}
      >
        {busy && <ActivityIndicator color="#fff" />}
        <Text style={styles.buttonText}>
          {busy ? (registering ? 'Creating account…' : 'Signing in…') :
            (registering ? 'Create account' : 'Sign in')}
        </Text>
      </Pressable>
      <Pressable
        accessibilityRole="button"
        disabled={busy}
        accessibilityState={{ disabled: busy }}
        onPress={() => {
          controller.clearFormFeedback();
          setMode(registering ? 'login' : 'register');
          setPassword('');
        }}
        style={styles.link}
      >
        <Text style={styles.linkText}>{registering ? 'Back to sign in' : 'Create a player account'}</Text>
      </Pressable>
      {busy && !registering &&
        <Pressable accessibilityRole="button" onPress={() => void controller.logout()} style={styles.link}>
          <Text style={styles.linkText}>Cancel sign in</Text>
        </Pressable>}
    </View>
  );
}

const styles = StyleSheet.create({
  form: { gap: 12, padding: 20, borderRadius: 16, backgroundColor: '#fff' },
  title: { color: '#142f28', fontSize: 28, fontWeight: '700' },
  label: { color: '#142f28', fontSize: 16, fontWeight: '600' },
  hint: { color: '#38534a', fontSize: 15, lineHeight: 22 },
  input: {
    minHeight: 48, borderColor: '#82978e', borderWidth: 1, borderRadius: 10,
    paddingHorizontal: 12, paddingVertical: 10, color: '#142f28', fontSize: 16,
  },
  error: { color: '#932521', fontSize: 16, lineHeight: 24 },
  button: {
    minHeight: 48, flexDirection: 'row', gap: 8, alignItems: 'center',
    justifyContent: 'center', paddingHorizontal: 12, borderRadius: 10, backgroundColor: '#205647',
  },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  disabled: { opacity: 0.7 },
  link: { minHeight: 44, justifyContent: 'center', alignItems: 'center' },
  linkText: { color: '#205647', fontSize: 16, fontWeight: '600' },
});
