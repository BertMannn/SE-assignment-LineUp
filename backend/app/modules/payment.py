from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy.orm import Session, sessionmaker

from app.data_access.accounts import find_current_account
from app.data_access.models import Payment as PaymentRecord
from app.data_access.models import PaymentAttempt
from app.data_access.payment_methods import insert_payment_method, list_payment_methods, lock_owned_method
from app.data_access.payments import add_initial_collection, read_latest_payment_sequences
from app.integrations.payment_provider import IPaymentProvider, PaymentProviderUnavailable


class PaymentAccountNotFound(LookupError):
    """The token subject no longer identifies an account."""


class PaymentRoleForbidden(PermissionError):
    """Payment method operations require the current Player role."""


class MethodRegistrationUnavailable(RuntimeError):
    """The provider could not register the method."""


@dataclass(frozen=True)
class RegisteredMethod:
    id: UUID
    registered_at: datetime


def _authorize_player(session: Session, account_id: UUID, *, lock: bool = False) -> None:
    account = find_current_account(session, account_id, lock=lock)
    if account is None:
        raise PaymentAccountNotFound
    if account.role != "player":
        raise PaymentRoleForbidden


def authorize_enrollment_method(session: Session, player_id: UUID, method_id: UUID) -> bool:
    """Check and preserve method ownership within Enrollment's transaction."""
    return lock_owned_method(session, player_id, method_id)


def prepare_confirmation_payments(
    session: Session, *, run_id: UUID, enrollment_ids: Sequence[UUID], amount_minor: int, created_at: datetime,
) -> None:
    """Queue each member's original attempt under Enrollment's activity lock and transaction."""
    latest_sequences = read_latest_payment_sequences(session, enrollment_ids)
    payments = [
        PaymentRecord(
            id=uuid4(), enrollment_id=enrollment_id, confirmation_run_id=run_id,
            sequence_no=latest_sequences.get(enrollment_id, 0) + 1,
            amount_minor=amount_minor, state="queued", created_at=created_at,
        )
        for enrollment_id in enrollment_ids
    ]
    attempts = [
        PaymentAttempt(id=uuid4(), payment_id=payment.id, attempt_no=1, state="ready", created_at=created_at)
        for payment in payments
    ]
    add_initial_collection(session, payments, attempts)


class Payment:
    def __init__(self, sessions: sessionmaker[Session], provider: IPaymentProvider) -> None:
        self._sessions = sessions
        self._provider = provider

    def list_methods(self, account_id: UUID) -> list[RegisteredMethod]:
        with self._sessions() as session:
            _authorize_player(session, account_id, lock=True)
            return [
                RegisteredMethod(method_id, registered_at)
                for method_id, registered_at in list_payment_methods(session, account_id)
            ]

    def register_method(self, account_id: UUID) -> RegisteredMethod:
        with self._sessions() as session:
            _authorize_player(session, account_id)

        try:
            reference = self._provider.register_method()
        except PaymentProviderUnavailable:
            raise MethodRegistrationUnavailable from None

        with self._sessions.begin() as session:
            # Keep the fresh role and account existence stable through commit.
            _authorize_player(session, account_id, lock=True)
            method = RegisteredMethod(uuid4(), datetime.now(UTC))
            insert_payment_method(
                session, method_id=method.id, player_id=account_id,
                provider_reference=reference, registered_at=method.registered_at,
            )
        return method
