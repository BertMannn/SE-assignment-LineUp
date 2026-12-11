from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .models import SimProviderOperation


def find_operation(session: Session, operation_key: str) -> SimProviderOperation | None:
    return session.get(SimProviderOperation, operation_key)


def record_charge_decision(
    session: Session, *, operation_key: str, amount_minor: int, method_reference: str, outcome: str,
) -> SimProviderOperation:
    statement = (
        insert(SimProviderOperation)
        .values(
            operation_key=operation_key, kind="charge", amount_minor=amount_minor,
            method_reference=method_reference, outcome=outcome, decided_at=func.clock_timestamp(),
        )
        .on_conflict_do_nothing(index_elements=[SimProviderOperation.operation_key])
        .returning(SimProviderOperation)
    )
    inserted = session.scalars(statement).one_or_none()
    if inserted is not None:
        return inserted
    # The unique index waited for a concurrent decision. Read it in a new Read Committed snapshot.
    return session.get_one(SimProviderOperation, operation_key)


def record_adjustment(
    session: Session, *, operation_key: str, kind: str, amount_minor: int, target_charge_key: str,
) -> SimProviderOperation | None:
    statement = (
        insert(SimProviderOperation)
        .values(
            operation_key=operation_key, kind=kind, amount_minor=amount_minor, target_charge_key=target_charge_key,
            outcome="succeeded", decided_at=func.clock_timestamp(),
        )
        .on_conflict_do_nothing()
        .returning(SimProviderOperation)
    )
    inserted = session.scalars(statement).one_or_none()
    if inserted is not None:
        return inserted
    # The operation key or the unique successful adjustment for the charge won the race.
    return find_operation(session, operation_key)
