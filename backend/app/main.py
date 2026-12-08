from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api.v1 import router as v1_router
from .authentication.service import Authentication
from .authentication.tokens import AccessTokens
from .config import ConfigurationError, load_settings
from .data_access.database import create_database_engine, create_session_factory


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = load_settings()
    app.state.settings = settings
    app.state.authentication = None
    engine = None
    try:
        try:
            tokens = AccessTokens(settings.jwt_settings())
            engine = create_database_engine(settings.database_url)
        except ConfigurationError:
            # Liveness is available even when authentication cannot be configured.
            pass
        else:
            app.state.authentication = Authentication(create_session_factory(engine), tokens)
        yield
    finally:
        if engine is not None:
            engine.dispose()
        del app.state.authentication
        del app.state.settings


app = FastAPI(title="LineUp", lifespan=lifespan)
app.include_router(v1_router)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
