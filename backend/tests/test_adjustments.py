import asyncio
from uuid import uuid4

import pytest
from sqlalchemy.orm import sessionmaker

from app.data_access.recovery import request_recovery
from app.integrations.payment_provider import AdjustmentRequest
from app.modules.deadline_scheduler import schedule_recovery


@pytest.mark.parametrize(("kind", "key_kind", "target", "amount"), [
    ("refund", "reversal", "charge-ref", 0),
    ("reversal", "reversal", "", 0),
    ("refund", "refund", "charge-ref", -1),
    ("refund", "refund", "charge-ref", True),
    ("unknown", "unknown", "charge-ref", 0),
])
def test_invalid_adjustment_requests_are_rejected(kind, key_kind, target, amount):
    with pytest.raises(ValueError):
        AdjustmentRequest(kind, f"{key_kind}:{uuid4()}", target, amount)


def test_adjustment_request_keeps_provider_identifiers_private():
    key = f"reversal:{uuid4()}"
    request = AdjustmentRequest("reversal", key, "private-fixture-charge", 0)
    assert key not in repr(request)
    assert request.target_charge_key not in repr(request)


@pytest.mark.anyio
async def test_runtime_commit_wakes_recovery_without_waiting_for_periodic_interval():
    runtime_sessions = sessionmaker()
    loop = asyncio.get_running_loop()
    woken = asyncio.Event()
    passes = []

    class Recovery:
        def run_pass(self):
            passes.append(None)
            if len(passes) == 2:
                loop.call_soon_threadsafe(woken.set)

    async with schedule_recovery(Recovery(), runtime_sessions, interval=60):
        assert len(passes) == 1
        with runtime_sessions.begin() as session:
            request_recovery(session)
        async with asyncio.timeout(2):
            await woken.wait()
    assert len(passes) == 2


@pytest.mark.anyio
async def test_runtime_continues_a_full_charge_scan_without_another_commit():
    runtime_sessions = sessionmaker()
    loop = asyncio.get_running_loop()
    drained = asyncio.Event()
    passes = []

    class Recovery:
        def run_pass(self):
            passes.append(None)
            if len(passes) == 4:
                loop.call_soon_threadsafe(drained.set)
            return len(passes) in {2, 3}

    async with schedule_recovery(Recovery(), runtime_sessions, interval=60):
        assert len(passes) == 1
        with runtime_sessions.begin() as session:
            request_recovery(session)
        await asyncio.wait_for(drained.wait(), timeout=2)
    assert len(passes) == 4


@pytest.mark.anyio
@pytest.mark.parametrize("completion", ["commit", "rollback", "savepoint_rollback", "direct_rollback"])
async def test_recovery_wake_requires_committed_work_in_the_outer_transaction(completion):
    runtime_sessions = sessionmaker()
    loop = asyncio.get_running_loop()
    woken = asyncio.Event()
    passes = []

    class Recovery:
        def run_pass(self):
            passes.append(None)
            if len(passes) > 1:
                loop.call_soon_threadsafe(woken.set)

    async with schedule_recovery(Recovery(), runtime_sessions, interval=60):
        with runtime_sessions() as session:
            outer = session.begin()
            if completion == "direct_rollback":
                request_recovery(session)
            else:
                nested = session.begin_nested()
                request_recovery(session)
                if completion == "savepoint_rollback":
                    nested.rollback()
                else:
                    nested.commit()
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(woken.wait(), timeout=0.03)
            if completion in {"commit", "savepoint_rollback"}:
                outer.commit()
            else:
                outer.rollback()
                # Reuse the same session for an unrelated commit.
                with session.begin():
                    pass
        if completion == "commit":
            await asyncio.wait_for(woken.wait(), timeout=2)
        else:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(woken.wait(), timeout=0.03)
    assert len(passes) == (2 if completion == "commit" else 1)


@pytest.mark.anyio
@pytest.mark.parametrize("failure_pass", [1, 2])
async def test_unexpected_startup_or_periodic_failure_keeps_recovery_running(failure_pass, caplog):
    loop = asyncio.get_running_loop()
    recovered = asyncio.Event()
    passes = []

    class Recovery:
        def run_pass(self):
            passes.append(None)
            if len(passes) == failure_pass:
                raise RuntimeError("private fixture details")
            if len(passes) == 3:
                loop.call_soon_threadsafe(recovered.set)

    async with schedule_recovery(Recovery(), sessionmaker(), interval=0.01):
        await asyncio.wait_for(recovered.wait(), timeout=2)
    assert "Enrollment recovery pass failed (type=RuntimeError)" in caplog.text
    assert "private fixture details" not in caplog.text
