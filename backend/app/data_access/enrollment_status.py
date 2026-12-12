from typing import NamedTuple
from uuid import UUID

from sqlalchemy import and_, select, true
from sqlalchemy.orm import Session, aliased

from .activities import DiscoveryFacts, select_discovery_facts
from .models import Activity, Enrollment, Payment, PaymentAdjustment, PaymentAttempt


class EnrollmentStatusFacts(NamedTuple):
    enrollment: Enrollment
    activity: DiscoveryFacts
    payment_state: str | None
    adjustment_kind: str | None
    adjustment_state: str | None


def read_enrollment_statuses(
    session: Session, player_id: UUID, enrollment_id: UUID | None = None,
) -> list[EnrollmentStatusFacts]:
    owned_rows = select(Enrollment).where(Enrollment.player_id == player_id)
    if enrollment_id is not None:
        owned_rows = owned_rows.where(Enrollment.id == enrollment_id)
    owned = owned_rows.cte()
    activities = select_discovery_facts().where(Activity.id.in_(select(owned.c.activity_id))).subquery()
    latest = (
        select(Payment.id, Payment.state).where(Payment.enrollment_id == owned.c.id)
        .order_by(Payment.sequence_no.desc()).limit(1).lateral()
    )
    statement = (
        select(
            aliased(Enrollment, owned), aliased(Activity, activities),
            activities.c.venue_id, activities.c.venue_name, activities.c.venue_location,
            activities.c.facility_court_id, activities.c.court_label, activities.c.court_kind,
            activities.c.participant_count, activities.c.checked_at,
            latest.c.state, PaymentAdjustment.kind, PaymentAdjustment.state,
        )
        .select_from(owned)
        .join(activities, activities.c.id == owned.c.activity_id)
        .outerjoin(latest, true())
        .outerjoin(PaymentAttempt, and_(
            PaymentAttempt.payment_id == latest.c.id, PaymentAttempt.state == "succeeded",
        ))
        .outerjoin(PaymentAdjustment, PaymentAdjustment.charge_attempt_id == PaymentAttempt.id)
        .order_by(owned.c.accepted_at.desc(), owned.c.id)
    )
    # One statement supplies all status facts and one reference time for the response.
    return [
        EnrollmentStatusFacts(enrollment, DiscoveryFacts(*activity), payment, kind, adjustment)
        for enrollment, *activity, payment, kind, adjustment in session.execute(statement)
    ]
