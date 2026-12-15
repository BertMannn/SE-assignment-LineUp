import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { ActivityIndicator, Keyboard, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';
import { sportSlug, timestampFields, type Court, type PublicationInput, type PublicationResult } from './publicationApi';
import type { Activity } from './activityApi';
import { venueActivityCard, venueMonitoringMessage } from './venueMonitoring';
import {
  copenhagenOptions, formatCopenhagenTimestamp, formatPrice, publicationLabels as labels,
  publicationMessages as messages, validateDraft,
  type Draft, type PublicationEditor, type WallTime,
} from './publicationForm';
import type { SessionController, SessionState } from './session';

export function ManagerVenue({ controller, session, monitor }: {
  controller: SessionController; session: SessionState; monitor(): void;
}) {
  const facilities = useSyncExternalStore(controller.subscribe, controller.getPublicationFacilities);
  const editor = useSyncExternalStore(controller.subscribe, controller.getPublicationEditor);
  const published = useSyncExternalStore(controller.subscribe, controller.publicationReceipt);
  const uncertain = useSyncExternalStore(controller.subscribe, controller.hasUncertainPublication);
  const [loading, setLoading] = useState(true);
  const [venueError, setVenueError] = useState<string>();
  const [submittingSession, setSubmittingSession] = useState<SessionState>();
  const submitting = submittingSession === session;
  const generation = useRef(0);
  const mounted = useRef(false);
  const posting = useRef<SessionState | undefined>(undefined);

  const refresh = useCallback(async (notice?: string) => {
    if (controller.getSnapshot() !== session) return;
    const request = ++generation.current;
    setLoading(true);
    setVenueError(undefined);
    const result = await controller.loadVenue();
    if (!mounted.current || generation.current !== request || controller.getSnapshot() !== session) return;
    setLoading(false);
    if (!result.ok) setVenueError(messages[result.reason]);
    else if (notice) controller.changePublicationEditor(session, previous => ({ ...previous, feedback: notice }));
  }, [controller, session]);

  useEffect(() => {
    mounted.current = true;
    void refresh();
    return () => { mounted.current = false; generation.current += 1; };
  }, [refresh]);

  function changeEditor(edit: (current: PublicationEditor) => PublicationEditor) {
    controller.changePublicationEditor(session, edit);
  }

  function edit<K extends keyof Draft>(field: K, value: Draft[K]) {
    changeEditor(previous => ({ ...previous, draft: { ...previous.draft, [field]: value },
      errors: { ...previous.errors, [field]: undefined } }));
  }

  function reviewDraft() {
    if (!facilities || !editor) return;
    Keyboard.dismiss();
    const result = validateDraft(editor.draft, facilities.courts);
    if (!result.ok) {
      changeEditor(previous => ({ ...previous, errors: result.errors, feedback: 'Check the highlighted publication details.' }));
      return;
    }
    changeEditor(previous => ({ ...previous, errors: {}, feedback: undefined, review: result.input, phase: 'review' }));
  }

  async function submit() {
    const review = editor?.review;
    if (!review || posting.current === session || controller.getSnapshot() !== session) return;
    posting.current = session;
    setSubmittingSession(session);
    try {
      const result = await controller.publishActivity(review);
      if (!mounted.current || controller.getSnapshot() !== session || result.ok) return;
      if (result.reason === 'court-not-found' || result.reason === 'role-forbidden' ||
          result.reason === 'venue-unavailable') {
        await refresh(messages[result.reason]);
      }
    } finally {
      if (posting.current === session) {
        posting.current = undefined;
        if (mounted.current) setSubmittingSession(undefined);
      }
    }
  }

  if (!facilities || !editor) return <View style={styles.stack}>
    <Heading>Venue</Heading>
    {loading && <View style={styles.card}>
      <ActivityIndicator color="#205647" /><Text style={styles.body} accessibilityLiveRegion="polite">Loading your venue…</Text>
    </View>}
    {venueError && <View style={styles.card}>
      <Alert>{venueError}</Alert><Action title="Retry loading venue" onPress={() => void refresh()} />
    </View>}
  </View>;

  const { phase, draft, review, errors, feedback } = editor;
  const court = facilities.courts.find(candidate => candidate.id === draft.court_id);
  const sportExample = facilities.supported_sports.find(sport => sportSlug.test(sport));
  if (published) return (
    <View style={styles.card}>
      <Heading>Activity published</Heading>
      <Text style={styles.body} accessibilityLiveRegion="polite">
        Pending confirmation · Enrollment {published.enrollment_availability === 'closed' ? 'closed' : 'available'}
      </Text>
      <Summary activity={published} venue={published.venue.name} court={published.court} />
      <Text selectable style={styles.body}>Activity ID: {published.id}</Text>
      <Action title="Return to Venue" onPress={() => controller.dismissPublicationReceipt(session)} />
    </View>
  );

  return (
    <View style={styles.stack}>
      <Heading>{phase === 'venue' ? 'Venue' : phase === 'review' ? 'Review activity' : 'Publish activity'}</Heading>
      {uncertain && <View style={styles.card}>
        <Alert>{feedback ?? messages.uncertain}</Alert>
        <Action title="I’ve checked with my venue" onPress={() => {
          controller.acknowledgePublicationCheck(session);
          changeEditor(previous => ({ ...previous, feedback: undefined }));
        }} />
      </View>}
      {phase === 'venue' && <View style={styles.card}>
        <Text style={styles.venue}>{facilities.venue.name}</Text>
        <Text style={styles.body}>{facilities.venue.location}</Text>
        {facilities.courts.length === 0
          ? <Text style={styles.body}>Your venue has no courts or fields available to select.</Text>
          : <Action title="Publish activity" disabled={uncertain}
            onPress={() => changeEditor(previous => ({ ...previous, phase: 'form' }))} />}
        <Action secondary title="Refresh venue" onPress={() => void refresh()} />
        <Action secondary title="Monitor venue activities" onPress={monitor} />
      </View>}
      {feedback && !uncertain && phase !== 'form' && <Alert>{feedback}</Alert>}
      {phase === 'form' && <View style={styles.card}>
        <Text style={styles.body}>{facilities.venue.name}</Text>
        <Text style={styles.label}>Court or field</Text>
        {facilities.courts.map(item => <Choice key={item.id} title={`${item.label} (${item.kind})`}
          selected={draft.court_id === item.id} onPress={() => edit('court_id', item.id)} />)}
        {errors.court_id && <Alert>{errors.court_id}</Alert>}
        <Input label="Sport" value={draft.sport} placeholder={sportExample ?? 'Lowercase sport slug'} onChange={value => edit('sport', value)}
          error={errors.sport} />
        {!!facilities.supported_sports.length && <Text style={styles.body}>
          Venue sports: {facilities.supported_sports.join(', ')}
        </Text>}
        <Text style={styles.body}>Enter dates and times in Copenhagen time (24-hour clock).</Text>
        {timestampFields.map(field => <WallTimeInput key={field} label={labels[field]} value={draft[field]}
          error={errors[field]} onChange={value => {
            edit(field, value);
            if (field === 'starts_at' && !draft.ends_at.date && value.date.length === 10) {
              edit('ends_at', { ...draft.ends_at, date: value.date });
            }
          }} />)}
        <Input label={labels.minimum_participants} value={draft.minimum_participants} mode="numeric"
          onChange={value => edit('minimum_participants', value)} error={errors.minimum_participants} />
        <Input label={labels.maximum_participants} value={draft.maximum_participants} mode="numeric"
          onChange={value => edit('maximum_participants', value)} error={errors.maximum_participants} />
        <Input label={labels.price_minor} value={draft.price_minor} mode="decimal" placeholder="50.00"
          onChange={value => edit('price_minor', value)} error={errors.price_minor} />
        {feedback && !uncertain && <Alert>{feedback}</Alert>}
        <Action title="Review activity" disabled={uncertain || submitting} onPress={reviewDraft} />
        <Action secondary title="Back to Venue" disabled={submitting}
          onPress={() => changeEditor(previous => ({ ...previous, phase: 'venue', feedback: undefined }))} />
      </View>}
      {phase === 'review' && review && court && <View style={styles.card}>
        <Summary activity={review} venue={facilities.venue.name} court={court} />
        {submitting && <ActivityIndicator color="#205647" />}
        <Action title={submitting ? 'Publishing…' : 'Publish now'} disabled={submitting || uncertain}
          onPress={() => void submit()} />
        <Action secondary title="Back to edit" disabled={submitting}
          onPress={() => changeEditor(previous => ({ ...previous, phase: 'form' }))} />
      </View>}
    </View>
  );
}

export function VenueActivities({ controller, session, back }: {
  controller: SessionController; session: SessionState; back(): void;
}) {
  const [result, setResult] = useState<PublicationResult<Activity[]>>();
  const request = useRef<AbortController | null>(null);
  const refresh = useCallback(async () => {
    if (controller.getSnapshot() !== session) return;
    request.current?.abort();
    const active = new AbortController();
    request.current = active;
    setResult(undefined);
    const next = await controller.loadVenueActivities(active.signal);
    if (!active.signal.aborted && controller.getSnapshot() === session) setResult(next);
  }, [controller, session]);

  useEffect(() => {
    void refresh();
    return () => request.current?.abort();
  }, [refresh]);

  const message = venueMonitoringMessage(result);
  return <View style={styles.stack}>
    <Heading>Venue activities</Heading>
    <Action secondary title="Back to Venue" onPress={back} />
    <Action secondary title="Refresh activities" onPress={() => void refresh()} />
    {message && <View style={styles.card}>
      {!result && <ActivityIndicator color="#205647" />}
      {result && !result.ok ? <Alert>{message}</Alert>
        : <Text accessibilityLiveRegion="polite" style={styles.body}>{message}</Text>}
    </View>}
    {result?.ok && result.data.map(activity => {
        const card = venueActivityCard(activity);
        return <View style={styles.card} key={activity.id}>
          <Text style={styles.venue}>{card.sport}</Text>
          <Text style={styles.body}>{card.court}</Text>
          <Text style={styles.body}>Start: {card.start}</Text>
          <Text style={styles.body}>End: {card.end}</Text>
          <Text style={styles.body}>Price per player: {card.price}</Text>
          <Text style={styles.body}>Enrolled / capacity: {card.participants}</Text>
          <Text style={styles.body}>Minimum required: {card.minimum}</Text>
          <Text style={styles.body}>Confirmation: {card.confirmation}</Text>
          <Text style={styles.body}>Enrollment availability: {card.availability}</Text>
        </View>;
      })}
  </View>;
}

function Summary({ activity, venue, court }: {
  activity: Omit<PublicationInput, 'court_id'>; venue: string; court: Court;
}) {
  return <View style={styles.stack}>
    <Text style={styles.body}>{venue} · {court.label} ({court.kind})</Text>
    <Text style={styles.body}>Sport: {activity.sport}</Text>
    {timestampFields.map(field => <Text style={styles.body} key={field}>
      {labels[field]}: {formatCopenhagenTimestamp(activity[field])}
    </Text>)}
    <Text style={styles.body}>Participants: {activity.minimum_participants}–{activity.maximum_participants}</Text>
    <Text style={styles.body}>Price per player: {formatPrice(activity.price_minor)}</Text>
  </View>;
}

function WallTimeInput({ label, value, error, onChange }: {
  label: string; value: WallTime; error?: string; onChange(value: WallTime): void;
}) {
  const options = copenhagenOptions(value.date, value.time);
  return <View style={styles.group}>
    <Text style={styles.label}>{label}</Text>
    <Input label={`${label} date`} placeholder="YYYY-MM-DD" value={value.date}
      onChange={date => onChange({ ...value, date, offset: undefined })} />
    <Input label={`${label} time`} placeholder="HH:MM" value={value.time}
      onChange={time => onChange({ ...value, time, offset: undefined })} />
    {options.kind === 'valid' && options.choices.length > 1 && <>
      <Text style={styles.body}>This time occurs twice when Copenhagen clocks go back. Choose an occurrence.</Text>
      {options.choices.map((choice, index) => <Choice key={choice.offset} selected={value.offset === choice.offset}
        title={`${index === 0 ? 'First' : 'Second'} occurrence (UTC${choice.offset})`}
        onPress={() => onChange({ ...value, offset: choice.offset })} />)}
    </>}
    {error && <Alert>{error}</Alert>}
  </View>;
}

function Input({ label, value, onChange, error, mode = 'text', placeholder }: {
  label: string; value: string; onChange(value: string): void; error?: string;
  mode?: 'text' | 'numeric' | 'decimal'; placeholder?: string;
}) {
  return <View style={styles.inputGroup}>
    <Text style={styles.label}>{label}</Text>
    <TextInput value={value} onChangeText={onChange} autoCapitalize="none" autoCorrect={false} inputMode={mode}
      accessibilityLabel={label} placeholder={placeholder} placeholderTextColor="#527064"
      style={[styles.input, error && styles.invalid]} />
    {error && <Alert>{error}</Alert>}
  </View>;
}

function Heading({ children }: { children: string }) {
  return <Text accessibilityRole="header" style={styles.heading}>{children}</Text>;
}
function Alert({ children }: { children: string }) {
  return <Text accessibilityRole="alert" accessibilityLiveRegion="polite" style={styles.alert}>{children}</Text>;
}
function Action({ title, onPress, disabled = false, secondary = false }: {
  title: string; onPress(): void; disabled?: boolean; secondary?: boolean;
}) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled} onPress={onPress}
    style={[styles.action, secondary && styles.secondary, disabled && styles.disabled]}>
    <Text style={[styles.actionText, secondary && styles.secondaryText]}>{title}</Text>
  </Pressable>;
}
function Choice({ title, selected, onPress }: { title: string; selected: boolean; onPress(): void }) {
  return <Pressable accessibilityRole="radio" accessibilityState={{ checked: selected }} onPress={onPress}
    style={[styles.action, styles.secondary, selected && styles.selected]}>
    <Text style={[styles.actionText, selected ? styles.selectedText : styles.secondaryText]}>{title}</Text>
  </Pressable>;
}

const styles = StyleSheet.create({
  stack: { gap: 12 }, heading: { color: '#142f28', fontSize: 30, fontWeight: '700' },
  venue: { color: '#142f28', fontSize: 23, fontWeight: '700' }, card: { backgroundColor: '#fff', borderRadius: 16, padding: 18, gap: 12 },
  group: { gap: 8, borderTopColor: '#bacbc2', borderTopWidth: StyleSheet.hairlineWidth, paddingTop: 12 },
  inputGroup: { gap: 5 }, label: { color: '#142f28', fontSize: 16, fontWeight: '600' },
  body: { color: '#38534a', fontSize: 16, lineHeight: 23 }, alert: { color: '#8b211b', fontSize: 16, lineHeight: 23 },
  input: { color: '#142f28', minHeight: 48, borderColor: '#829e91', borderWidth: 1, borderRadius: 8, padding: 10, fontSize: 17 },
  invalid: { borderColor: '#8b211b' }, action: { backgroundColor: '#205647', borderRadius: 9, padding: 11, minHeight: 46, justifyContent: 'center' },
  secondary: { backgroundColor: '#edf4ef' }, selected: { backgroundColor: '#205647' }, disabled: { opacity: 0.6 },
  actionText: { color: '#fff', fontSize: 16, fontWeight: '600' }, secondaryText: { color: '#205647' }, selectedText: { color: '#fff' },
});
