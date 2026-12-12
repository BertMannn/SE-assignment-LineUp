import logging
from collections.abc import Callable
from threading import Lock
from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.activity.service import lock_activity_for_enrollment
from app.data_access.database import DatabaseConnectionError
from app.data_access.recovery import (
    RecoveryWork, read_due_activities, read_due_runs, read_recoverable_charges, read_recoverable_refunds,
    read_recoverable_reversals,
)
from app.modules.payment import (
    AdjustmentStateRejected, ChargeDispatchRejected, ChargeOutcomeRejected, OperationPayloadConflict,
    Payment, PaymentProviderUnavailable,
)

from .compensation import EnrollmentCompensation
from .confirmation import EnrollmentConfirmation
from .service import expire_unconfirmed_activity


logger = logging.getLogger(__name__)
ReadBatch = Callable[[Session, UUID | None, int], list[RecoveryWork]]


class EnrollmentRecovery:
    def __init__(self, sessions: sessionmaker[Session], payment: Payment, *, batch_size: int = 16) -> None:
        if batch_size < 1:
            raise ValueError("Recovery batch size must be positive")
        self._sessions = sessions
        self._confirmation = EnrollmentConfirmation(sessions, payment)
        self._compensation = EnrollmentCompensation(sessions, payment)
        self._batch_size = batch_size
        self._cursors: dict[ReadBatch, UUID | None] = {}
        self._pass_lock = Lock()

    def run_pass(self) -> bool:
        """Recover one bounded batch per queue and report whether expiry or charges may have another page."""
        if not self._pass_lock.acquire(blocking=False):
            return False
        try:
            more_expiry = self._process(read_due_activities, lambda work: self._expire_activity(work.activity_id))
            self._process(read_due_runs, lambda work: self._compensation.advance_run(work.activity_id, work.id))
            more_charges = self._process(read_recoverable_charges, self._recover_charge)
            self._process(read_recoverable_reversals, lambda work: self._compensation.reverse(work.activity_id, work.id))
            self._process(read_recoverable_refunds, lambda work: self._compensation.refund(work.activity_id, work.id))
            return more_expiry or more_charges
        finally:
            self._pass_lock.release()

    def _process(
        self, read_batch: ReadBatch,
        recover: Callable[[RecoveryWork], object],
    ) -> bool:
        try:
            with self._sessions() as session:
                items = read_batch(session, self._cursors.get(read_batch), self._batch_size)
        except (DatabaseConnectionError, DBAPIError):
            logger.warning("Enrollment recovery scan will retry after a database failure")
            return False
        except Exception as error:
            logger.error("Enrollment recovery skipped a failed scan (type=%s)", type(error).__name__)
            return False
        # Rotate even when a candidate remains unresolved, so one failure cannot starve the queue.
        page_full = len(items) == self._batch_size
        self._cursors[read_batch] = items[-1].id if page_full else None
        for item in items:
            try:
                recover(item)
            except (ChargeDispatchRejected, ChargeOutcomeRejected, AdjustmentStateRejected):
                # Another phase or worker may have changed the candidate since the scan.
                logger.debug("Enrollment recovery skipped a candidate after checking its current state")
            except (DatabaseConnectionError, DBAPIError, PaymentProviderUnavailable):
                logger.warning("Enrollment recovery left an operation pending after a temporary failure")
            except OperationPayloadConflict:
                logger.warning("Enrollment recovery found an incompatible payment operation")
            except Exception as error:
                logger.error("Enrollment recovery left an operation pending (type=%s)", type(error).__name__)
        return page_full

    def _recover_charge(self, work: RecoveryWork) -> None:
        if work.stopped:
            self._confirmation.resolve_stopped(work.activity_id, work.id)
        else:
            self._confirmation.collect(work.activity_id, work.id)

    def _expire_activity(self, activity_id: UUID) -> None:
        with self._sessions.begin() as session:
            activity = lock_activity_for_enrollment(session, activity_id)
            if activity is not None:
                expire_unconfirmed_activity(session, activity)
