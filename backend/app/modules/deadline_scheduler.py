import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy import Connection, event
from sqlalchemy.orm import Session, SessionTransaction, sessionmaker

from app.data_access.recovery import RECOVERY_REQUESTED
from app.enrollment.recovery import EnrollmentRecovery


logger = logging.getLogger(__name__)


def bound_recovery_transactions(sessions: sessionmaker[Session]) -> None:
    @event.listens_for(sessions, "after_begin")
    def set_timeouts(_session: Session, _transaction, connection: Connection) -> None:
        connection.exec_driver_sql("SET LOCAL lock_timeout = '2s'")
        connection.exec_driver_sql("SET LOCAL statement_timeout = '10s'")


@asynccontextmanager
async def schedule_recovery(
    recovery: EnrollmentRecovery, runtime_sessions: sessionmaker[Session], *, interval: float = 30,
) -> AsyncIterator[None]:
    loop = asyncio.get_running_loop()
    wake = asyncio.Event()
    stopping = False

    def wake_after_commit(session: Session) -> None:
        requests = session.info.get(RECOVERY_REQUESTED)
        transaction = session.get_nested_transaction() or session.get_transaction()
        if not requests or transaction not in requests:
            return
        if transaction.parent is not None:
            # A committed savepoint only promotes its signal. The outer transaction can still roll back.
            requests.add(transaction.parent)
        else:
            loop.call_soon_threadsafe(wake.set)

    def clear_ended_transaction(session: Session, transaction: SessionTransaction) -> None:
        requests = session.info.get(RECOVERY_REQUESTED)
        if requests is not None:
            requests.discard(transaction)
            if not requests:
                session.info.pop(RECOVERY_REQUESTED, None)

    async def run_pass() -> bool:
        try:
            return await asyncio.to_thread(recovery.run_pass)
        except Exception as error:
            logger.error("Enrollment recovery pass failed (type=%s)", type(error).__name__)
            return False

    async def periodic() -> None:
        while not stopping:
            try:
                await asyncio.wait_for(wake.wait(), timeout=interval)
            except TimeoutError:
                pass
            wake.clear()
            # One wake may represent several commits. Sweep remaining expiry and charge pages before sleeping.
            while not stopping and await run_pass():
                pass

    event.listen(runtime_sessions, "after_commit", wake_after_commit)
    event.listen(runtime_sessions, "after_transaction_end", clear_ended_transaction)
    worker = None
    try:
        if await run_pass():
            wake.set()
        worker = asyncio.create_task(periodic(), name="lineup-enrollment-recovery")
        yield
    finally:
        event.remove(runtime_sessions, "after_commit", wake_after_commit)
        event.remove(runtime_sessions, "after_transaction_end", clear_ended_transaction)
        stopping = True
        wake.set()
        if worker is not None:
            await worker
