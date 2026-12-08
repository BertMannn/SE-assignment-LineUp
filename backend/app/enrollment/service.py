from sqlalchemy.orm import Session

from app.data_access.activities import database_clock
from app.data_access.models import Activity


def expire_unconfirmed_activity(session: Session, activity: Activity) -> None:
    """Apply the expiry transition to a freshly read, locked activity."""
    if (activity.confirmation_state in {"pending", "payment_processing"}
            and activity.enrollment_deadline_at <= database_clock(session)):
        # P8.02 adds the enrollment and payment effects to this transaction.
        activity.confirmation_state = "cancelled"
