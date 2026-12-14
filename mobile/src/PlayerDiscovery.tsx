import type { ReactNode } from 'react';
import { ActivityIndicator, Keyboard, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import type { DiscoveryController, DiscoveryError, DiscoveryView } from './discovery';
import { discoveryCard, discoveryDetails, discoveryEmptyMessage, discoveryMessages } from './discoveryPresentation';

export function PlayerDiscovery({ controller, view, join }: {
  controller: DiscoveryController; view: DiscoveryView; join?: ReactNode;
}) {
  const { page } = view;
  if (page.kind === 'detail') {
    const details = page.result.kind === 'ready' ? discoveryDetails(page.result.data) : undefined;
    return <View style={styles.stack}>
      <Heading>{details?.title ?? 'Activity details'}</Heading>
      <View style={styles.actions}>
        <Action title="Back to Discover" onPress={() => controller.back()} secondary />
        <Action title="Refresh details" onPress={() => void controller.refresh()} secondary />
      </View>
      {page.result.kind === 'loading' && <Loading label="Loading activity details…" />}
      {page.result.kind === 'error' && <Failure reason={page.result.reason} onRetry={() => void controller.refresh()} />}
      {details && <View style={styles.card}>
        {details.rows.map(([label, value]) => <View key={label} style={styles.fact}>
          <Text style={styles.label}>{label}</Text>
          <Text style={styles.body}>{value}</Text>
        </View>)}
        {details.notice && <Text style={styles.body} accessibilityLiveRegion="polite">{details.notice}</Text>}
        {join}
      </View>}
    </View>;
  }

  const apply = () => {
    Keyboard.dismiss();
    controller.applyFilters();
  };
  const { sport, location, date } = view.filters;
  const applied = [sport && `Sport: ${sport}`, location && `Location: ${location}`, date && `Date: ${date}`].filter(Boolean);
  return <View style={styles.stack}>
    <Heading>Discover</Heading>
    <View style={styles.card}>
      <Text style={styles.label}>Sport</Text>
      <TextInput value={view.inputs.sport} placeholder="e.g. badminton" placeholderTextColor="#576963"
        accessibilityLabel="Sport filter" autoCapitalize="none" autoCorrect={false} returnKeyType="search"
        onChangeText={value => controller.editFilter('sport', value)} onSubmitEditing={apply} style={styles.input} />
      <Text style={styles.label}>Location</Text>
      <TextInput value={view.inputs.location} placeholder="e.g. Odense" placeholderTextColor="#576963"
        accessibilityLabel="Location filter" autoCorrect={false} returnKeyType="search"
        onChangeText={value => controller.editFilter('location', value)} onSubmitEditing={apply} style={styles.input} />
      <Text style={styles.label}>Date (Copenhagen)</Text>
      <TextInput value={view.inputs.date} placeholder="YYYY-MM-DD" placeholderTextColor="#576963"
        accessibilityLabel="Copenhagen date filter, YYYY-MM-DD" autoCorrect={false} returnKeyType="search"
        onChangeText={value => controller.editFilter('date', value)} onSubmitEditing={apply} style={styles.input} />
      {view.filterError && <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.error}>
        {view.filterError}
      </Text>}
      <View style={styles.actions}>
        <Action title="Apply filters" onPress={apply} />
        <Action title="Clear filters" secondary onPress={() => { Keyboard.dismiss(); controller.clearFilters(); }} />
        <Action title="Refresh activities" secondary onPress={() => void controller.refresh()} />
      </View>
      {applied.length > 0 && <Text style={styles.body}>{applied.join(' · ')}</Text>}
    </View>
    {page.result.kind === 'loading' && <Loading label="Loading activities…" />}
    {page.result.kind === 'error' && <Failure reason={page.result.reason} onRetry={() => void controller.refresh()} />}
    {page.result.kind === 'ready' && (page.result.data.length === 0
      ? <View style={styles.card}>
          <Text style={styles.body} accessibilityLiveRegion="polite">
            {discoveryEmptyMessage(view.filters)}
          </Text>
        </View>
      : page.result.data.map(activity => {
        const card = discoveryCard(activity);
        return <Pressable key={activity.id} accessibilityRole="button" accessibilityHint="Opens current activity details"
          onPress={() => controller.open(activity.id)} style={({ pressed }) => [styles.card, pressed && styles.pressed]}>
          <Text style={styles.cardTitle}>{card.sport}</Text>
          <Text style={styles.label}>{card.venue}</Text>
          <Text style={styles.body}>{card.location} · {card.court}</Text>
          <Text style={styles.body}>{card.start}</Text>
          <Text style={styles.body}>Price per player: {card.price}</Text>
          <Text style={styles.body}>Participants: {card.participants}</Text>
          <Text style={styles.body}>Confirmation: {card.confirmation}</Text>
          <Text style={styles.link}>View details</Text>
        </Pressable>;
      }))}
  </View>;
}

function Heading({ children }: { children: string }) {
  return <Text accessibilityRole="header" style={styles.heading}>{children}</Text>;
}

function Loading({ label }: { label: string }) {
  return <View style={styles.card}>
    <ActivityIndicator color="#205647" />
    <Text accessibilityLiveRegion="polite" style={styles.body}>{label}</Text>
  </View>;
}

function Failure({ reason, onRetry }: { reason: DiscoveryError; onRetry(): void }) {
  return <View style={styles.card}>
    <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.error}>
      {discoveryMessages[reason]}
    </Text>
    {reason !== 'not-found' && <Action title="Retry" onPress={onRetry} />}
  </View>;
}

function Action({ title, onPress, secondary, disabled = false }: {
  title: string; onPress?: () => void; secondary?: boolean; disabled?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={[styles.button, secondary && styles.secondary, disabled && styles.disabled]}>
    <Text style={[styles.buttonText, secondary && styles.secondaryText]}>{title}</Text>
  </Pressable>;
}

const styles = StyleSheet.create({
  stack: { gap: 16 },
  heading: { color: '#142f28', fontSize: 32, fontWeight: '700' },
  card: { padding: 18, gap: 10, borderRadius: 16, backgroundColor: '#fff' },
  cardTitle: { color: '#142f28', fontSize: 22, fontWeight: '700' },
  label: { color: '#142f28', fontSize: 16, fontWeight: '600' },
  body: { color: '#38534a', fontSize: 16, lineHeight: 23 },
  fact: { gap: 2, paddingBottom: 4 },
  input: { minHeight: 44, padding: 10, color: '#142f28', borderColor: '#aabbb3', borderWidth: 1, borderRadius: 10, fontSize: 16 },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  button: { minHeight: 44, paddingHorizontal: 13, justifyContent: 'center', borderRadius: 10, backgroundColor: '#205647' },
  secondary: { backgroundColor: '#dcebe3' },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  secondaryText: { color: '#205647' },
  disabled: { backgroundColor: '#587065', alignSelf: 'flex-start' },
  link: { color: '#205647', fontSize: 16, fontWeight: '700' },
  error: { color: '#8a2c25', fontSize: 16, lineHeight: 23 },
  pressed: { opacity: 0.75 },
});
