from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI

from .activity.service import ActivityDiscovery, ActivityMonitoring
from .api.v1 import router as v1_router
from .authentication.service import Authentication
from .authentication.tokens import AccessTokens
from .config import ConfigurationError, load_settings
from .data_access.database import create_database_engine, create_session_factory
from .enrollment.recovery import EnrollmentRecovery
from .enrollment.service import EnrollmentAdmission, EnrollmentCancellation, EnrollmentStatus
from .integrations.payment_provider import SimulatedPaymentProvider
from .modules.deadline_scheduler import bound_recovery_transactions, schedule_recovery
from .modules.notifications import Notifications
from .modules.payment import Payment
from .modules.publication import ActivityPublication
from .venue.service import VenueAccess


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    app.state.settings = settings
    app.state.authentication = None
    app.state.venue_access = None
    app.state.activity_discovery = None
    app.state.activity_monitoring = None
    app.state.activity_publication = None
    app.state.enrollment_admission = None
    app.state.enrollment_status = None
    app.state.enrollment_cancellation = None
    app.state.payment = None
    app.state.notifications = None
    engine = None
    try:
        async with AsyncExitStack() as tasks:
            try:
                tokens = AccessTokens(settings.jwt_settings())
                engine = create_database_engine(settings.database_url)
            except ConfigurationError:
                # Liveness is available even when authentication cannot be configured.
                pass
            else:
                sessions = create_session_factory(engine)
                app.state.authentication = Authentication(sessions, tokens)
                app.state.venue_access = VenueAccess(sessions)
                app.state.activity_discovery = ActivityDiscovery(sessions)
                app.state.activity_monitoring = ActivityMonitoring(sessions)
                app.state.activity_publication = ActivityPublication(sessions)
                app.state.enrollment_admission = EnrollmentAdmission(sessions)
                app.state.enrollment_status = EnrollmentStatus(sessions)
                app.state.enrollment_cancellation = EnrollmentCancellation(sessions)
                app.state.payment = Payment(sessions, SimulatedPaymentProvider(sessions))
                app.state.notifications = Notifications(sessions)

                recovery_sessions = create_session_factory(engine)
                bound_recovery_transactions(recovery_sessions)
                recovery_payment = Payment(recovery_sessions, SimulatedPaymentProvider(recovery_sessions))
                await tasks.enter_async_context(schedule_recovery(EnrollmentRecovery(recovery_sessions, recovery_payment), sessions))
            yield
    finally:
        if engine is not None:
            engine.dispose()
        del app.state.payment
        del app.state.notifications
        del app.state.enrollment_cancellation
        del app.state.enrollment_status
        del app.state.enrollment_admission
        del app.state.activity_publication
        del app.state.activity_discovery
        del app.state.activity_monitoring
        del app.state.venue_access
        del app.state.authentication
        del app.state.settings


app = FastAPI(title="LineUp", lifespan=lifespan)
app.include_router(v1_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
