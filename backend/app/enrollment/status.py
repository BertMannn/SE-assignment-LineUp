from dataclasses import dataclass
from datetime import datetime
from typing import Literal, cast
from uuid import UUID

from app.activity.service import ActivityDetails, project_activity
from app.data_access.enrollment_status import EnrollmentStatusFacts
from app.modules.payment import PaymentStatusDetails, project_payment


ParticipationStatus = Literal[
    "holding_place", "cancelled_by_player", "removed_for_payment_failure", "cancelled_by_activity",
]


@dataclass(frozen=True)
class EnrollmentDetails:
    id: UUID
    activity: ActivityDetails
    payment_method_id: UUID
    accepted_at: datetime
    ended_at: datetime | None
    participation_status: ParticipationStatus
    cancellation_allowed: bool
    payment: PaymentStatusDetails


def project_enrollment(facts: EnrollmentStatusFacts) -> EnrollmentDetails:
    row = facts.enrollment
    activity = project_activity(facts.activity)
    checked_at = facts.activity.checked_at
    participation = cast(ParticipationStatus, row.participation_state)
    cancellation_allowed = (
        participation == "holding_place"
        and checked_at < activity.schedule.cancellation_deadline_at
        and (
            activity.confirmation_status == "confirmed"
            or (activity.confirmation_status == "pending" and checked_at < activity.schedule.enrollment_deadline_at)
        )
    )
    return EnrollmentDetails(
        row.id, activity, row.payment_method_id, row.accepted_at, row.ended_at, participation, cancellation_allowed,
        project_payment(facts.payment_state, facts.adjustment_kind, facts.adjustment_state),
    )
