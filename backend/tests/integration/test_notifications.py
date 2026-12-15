from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID

import httpx
import pytest
from alembic import command
from fastapi import FastAPI
from sqlalchemy import delete, inspect, select, update
from sqlalchemy.exc import IntegrityError

from app.data_access.models import Enrollment, Notification, User
from app.data_access.notifications import record_notifications
from app.enrollment.service import EnrollmentAdmission
from app.main import lifespan, v1_router
from app.modules.notifications import Notifications

from .test_discovery_api import bearer
from .test_enrollment_admission import actors, request_join


pytestmark = pytest.mark.postgres
PATH = "/api/v1/me/notifications"


@pytest.mark.anyio
async def test_notification_contract_orders_owned_rows_and_rechecks_role(
    client, actors, request_join, postgres_sessions,
):
    request_join.submit(EnrollmentAdmission(postgres_sessions))
    when = datetime.now(UTC)
    with postgres_sessions.begin() as session:
        session.add_all([
            Notification(id=UUID(int=3), enrollment_id=request_join.identity, type="activity_confirmed",
                         created_at=when - timedelta(seconds=1)),
            Notification(id=UUID(int=2), enrollment_id=request_join.identity, type="activity_cancelled", created_at=when),
            Notification(id=UUID(int=1), enrollment_id=request_join.identity, type="payment_failed", created_at=when),
        ])

    headers = bearer(request_join.player)
    first = await client.get(PATH, headers=headers)
    assert first.status_code == 200
    expected = {"data": [
        {"id": str(UUID(int=index)), "activity_id": str(request_join.activity), "type": event,
         "created_at": timestamp.isoformat().replace("+00:00", "Z")}
        for index, event, timestamp in [
            (1, "payment_failed", when), (2, "activity_cancelled", when),
            (3, "activity_confirmed", when - timedelta(seconds=1)),
        ]
    ]}
    assert first.json() == expected
    assert (await client.get(PATH, headers=headers)).json() == expected
    restarted = FastAPI(lifespan=lifespan)
    restarted.include_router(v1_router)
    async with restarted.router.lifespan_context(restarted):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=restarted), base_url="http://test.invalid",
        ) as fresh_client:
            assert (await fresh_client.get(PATH, headers=headers)).json() == expected
    assert (await client.get(PATH, headers=bearer(actors.players[1]))).json() == {"data": []}
    assert (await client.get(PATH)).status_code == 401
    assert (await client.get(PATH, headers=bearer(actors.manager))).status_code == 403
    with postgres_sessions.begin() as session:
        session.execute(update(User).where(User.id == request_join.player).values(
            role="venue_manager", authorized_venue_id=actors.venue,
        ))
    forbidden = await client.get(PATH, headers=headers)
    assert forbidden.status_code == 403
    assert forbidden.json()["error"]["code"] == "ROLE_FORBIDDEN"


def test_notification_insert_rolls_back_and_concurrent_redelivery_deduplicates(request_join, postgres_sessions):
    request_join.submit(EnrollmentAdmission(postgres_sessions))
    when = datetime.now(UTC)
    with postgres_sessions() as session:
        record_notifications(session, [request_join.identity], "activity_cancelled", when)
        session.rollback()
    assert Notifications(postgres_sessions).list(request_join.player) == []

    barrier = Barrier(2, timeout=5)

    def deliver():
        with postgres_sessions.begin() as session:
            barrier.wait()
            record_notifications(session, [request_join.identity], "activity_cancelled", when)

    with ThreadPoolExecutor(2) as executor:
        deliveries = [executor.submit(deliver) for _ in range(2)]
        for delivery in deliveries:
            delivery.result(timeout=10)
    notice, = Notifications(postgres_sessions).list(request_join.player)
    assert (notice.type, notice.created_at) == ("activity_cancelled", when)


def test_notification_migration_preserves_existing_enrollment(
    request_join, postgres_sessions, migrated_database, alembic_config,
):
    request_join.submit(EnrollmentAdmission(postgres_sessions))
    with postgres_sessions.begin() as session:
        record_notifications(session, [request_join.identity], "activity_cancelled", datetime.now(UTC))
    with migrated_database.begin() as connection:
        enrollment = Enrollment.__table__
        original, = connection.execute(select(enrollment))
        with pytest.raises(IntegrityError) as error, connection.begin_nested():
            connection.execute(delete(enrollment).where(enrollment.c.id == request_join.identity))
        assert error.value.orig.diag.table_name == "notifications"
        alembic_config.attributes["connection"] = connection
        command.downgrade(alembic_config, "0006_payment_adjustments")
        assert "notifications" not in inspect(connection).get_table_names()
        assert connection.execute(select(enrollment)).one() == original
        command.upgrade(alembic_config, "0007_notifications")
        assert connection.execute(select(enrollment)).one() == original
        assert connection.execute(select(Notification.__table__)).all() == []
