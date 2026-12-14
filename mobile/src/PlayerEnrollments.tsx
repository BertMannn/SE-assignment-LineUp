import { ActivityIndicator, Pressable, StyleSheet, Text, View } from 'react-native';
import type { Activity } from './activityApi';
import { discoveryCard, discoveryDetails, fullCapacityRow } from './discoveryPresentation';
import type { Enrollment, JoinIntent } from './enrollmentApi';
import { collectionNotice, enrollmentStatus } from './enrollmentPresentation';
import { canRequestCancellation, selectedJoinMethod, type EnrollmentController, type EnrollmentView } from './enrollments';
import type { MethodsView } from './paymentMethods';

function Action({ title, run, disabled = false }: { title: string; run(): void; disabled?: boolean }) {
  return <Pressable accessibilityRole="button" accessibilityState={{ disabled }} disabled={disabled}
    onPress={run} style={[styles.button, disabled && styles.disabled]}>
    <Text style={styles.buttonText}>{title}</Text>
  </Pressable>;
}

function Recovery({ intent, busy, recover }: { intent: JoinIntent; busy: boolean; recover(intent: JoinIntent, retry: boolean): void }) {
  return <View style={styles.card}>
    <Text style={styles.body}>Unresolved join · {intent.activityId.slice(0, 8)}</Text>
    <Text style={styles.body}>Simulated method · {intent.methodId.slice(0, 8)}</Text>
    <Action title="Check original join" disabled={busy} run={() => recover(intent, false)} />
    <Action title="Retry original join" disabled={busy} run={() => recover(intent, true)} />
  </View>;
}

type RecoveryAction = (intent: JoinIntent, retry: boolean) => void;

export function JoinActivity({ activity, view, methods, manage, submit, recover, load }: {
  activity: Activity; view: EnrollmentView; methods: MethodsView | null;
  manage(): void; submit(): void; recover: RecoveryAction; load(): void;
}) {
  const pending = view.intents?.find(intent => intent.activityId === activity.id);
  const method = selectedJoinMethod(activity, methods);
  const error = view.joinError;
  return <View style={styles.stack}>
    {error && (!error.activityId || error.activityId === activity.id) &&
      <Text accessibilityRole="alert" style={styles.body}>{error.text}</Text>}
    {view.busy && <ActivityIndicator color="#205647" />}
    {!view.intents && <Action title="Reload saved join requests" disabled={view.busy} run={load} />}
    {pending ? <Recovery intent={pending} busy={view.busy} recover={recover} /> :
      activity.enrollment_availability === 'available' && <>
        <Text style={styles.body}>{collectionNotice(activity)}</Text>
        <Text style={styles.body}>{method ? `Selected simulated method · ${method.slice(0, 8)}`
          : methods?.phase === 'loading' ? 'Checking your payment methods…' : 'Select a simulated payment method before joining.'}</Text>
        <Action title="Payment methods" run={manage} />
        <Action title="Confirm join" disabled={!method || !view.intents || view.busy} run={submit} />
      </>}
  </View>;
}

function EnrollmentCard({ row, open }: { row: Enrollment; open?: () => void }) {
  const activity = discoveryCard(row.activity);
  const status = enrollmentStatus(row);
  const full = fullCapacityRow(row.activity);
  return <View style={styles.card}>
    <Text accessibilityRole="header" style={styles.label}>{activity.sport} · {activity.venue}</Text>
    <Text style={styles.body}>{activity.location} · {activity.court}</Text>
    <Text style={styles.body}>{activity.start}</Text>
    <Text style={styles.body}>Price per player: {activity.price}</Text>
    <Text style={styles.body}>Participants: {activity.participants}</Text>
    <Text style={styles.body}>Participation: {status.participation}</Text>
    <Text style={styles.body}>Activity confirmation: {activity.confirmation}</Text>
    {open && full && <Text style={styles.body}>{full[0]}: {full[1]}</Text>}
    {!open && discoveryDetails(row.activity).rows.filter(([label]) =>
      label === 'Cancellation deadline' || label === 'Enrollment availability' || label === 'Capacity').map(([label, value]) =>
      <Text key={label} style={styles.body}>{label}: {value}</Text>)}
    <Text style={styles.body}>Simulated payment: {status.payment}</Text>
    {status.adjustmentText && <Text style={styles.body}>{status.adjustmentText}</Text>}
    {status.notice && <Text style={styles.body}>{status.notice}</Text>}
    {open && <Action title="View enrollment details" run={open} />}
  </View>;
}

export function MyGames({ view, controller, recover, refreshDiscovery }: {
  view: EnrollmentView; controller: EnrollmentController; recover: RecoveryAction; refreshDiscovery(): void;
}) {
  return <View style={styles.stack}>
    <Text accessibilityRole="header" style={styles.heading}>{view.detailId ? 'Enrollment details' : 'My Games'}</Text>
    {view.detailId && <Action title="Back to My Games" run={() => controller.open()} />}
    <Action title={view.error ? 'Retry enrollments' : 'Refresh enrollments'} disabled={view.loading}
      run={() => void controller.refresh()} />
    {view.loading && <Text accessibilityLiveRegion="polite" style={styles.body}>Loading enrollment status…</Text>}
    {view.error && <Text accessibilityRole="alert" style={styles.body}>{view.error}</Text>}
    {view.joinError && <Text accessibilityRole="alert" style={styles.body}>{view.joinError.text}</Text>}
    {!view.intents && <Action title="Reload saved join requests" disabled={view.busy} run={() => void controller.loadIntents()} />}
    {!view.detailId && view.intents?.map(intent =>
      <Recovery key={intent.id} intent={intent} busy={view.busy} recover={recover} />)}
    {view.rows?.length === 0 && !view.error && <Text style={styles.body}>You have no enrollments yet.</Text>}
    {view.rows?.map(row => <EnrollmentCard key={row.id} row={row}
      open={view.detailId ? undefined : () => controller.open(row.id)} />)}
    {view.cancellationFeedback && <Text accessibilityRole="alert" style={styles.body}>{view.cancellationFeedback.text}</Text>}
    {view.detailId && view.cancelling === view.detailId &&
      <Text accessibilityLiveRegion="polite" style={styles.body}>Submitting cancellation…</Text>}
    {view.confirmingCancellation && <View style={styles.card}>
      <Text accessibilityRole="header" style={styles.label}>Cancel this enrollment?</Text>
      <Text style={styles.body}>Cancelling releases your place. Any applicable simulated refund may take time to process.</Text>
      <Action title="Keep my place" run={() => controller.dismissCancellation()} />
      <Action title="Confirm cancellation" disabled={!canRequestCancellation(view)}
        run={() => void controller.confirmCancellation(refreshDiscovery)} />
    </View>}
    {!view.confirmingCancellation && view.rows?.some(row => row.id === view.detailId && row.cancellation_allowed) &&
      <Action title={view.cancellationFeedback?.uncertain ? 'Retry cancellation' : 'Cancel enrollment'}
        disabled={!canRequestCancellation(view)} run={() => controller.requestCancellation()} />}
  </View>;
}

const styles = StyleSheet.create({
  stack: { gap: 12 },
  heading: { color: '#142f28', fontSize: 32, fontWeight: '700' },
  label: { color: '#142f28', fontSize: 18, fontWeight: '600' },
  body: { color: '#38534a', fontSize: 16, lineHeight: 23 },
  card: { padding: 18, gap: 10, borderRadius: 16, backgroundColor: '#fff' },
  button: { minHeight: 44, padding: 12, justifyContent: 'center', backgroundColor: '#205647', borderRadius: 10 },
  buttonText: { color: '#fff', fontSize: 16, fontWeight: '600' },
  disabled: { backgroundColor: '#587065' },
});
