from pathlib import Path
import subprocess
import sys

import httpx
import pytest

from app.config import ConfigurationError
from app.main import app


@pytest.fixture(autouse=True)
def isolate_backend_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("APP_ENV", "DATABASE_URL", "TEST_DATABASE_URL"):
        monkeypatch.delenv(name, raising=False)


def test_app_can_be_imported_before_settings_are_available() -> None:
    subprocess.run(
        [sys.executable, "-c", "from app.main import app; assert app.title == 'LineUp'"],
        cwd=Path(__file__).resolve().parents[1],
        check=True,
    )


@pytest.mark.anyio
async def test_health_with_only_app_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")

    async with app.router.lifespan_context(app):
        assert app.state.settings.app_env == "test"
        assert app.state.settings.database_url is None
        assert app.state.settings.test_database_url is None
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test.invalid"
        ) as client:
            response = await client.get("/health")
            versioned_response = await client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.content == b'{"status":"ok"}'
    assert versioned_response.status_code == 404
    assert not hasattr(app.state, "settings")


@pytest.mark.anyio
async def test_health_with_unreachable_database_hides_settings(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    password = "p202-synthetic-password"
    dsn = f"postgresql+psycopg://lineup:{password}@db.invalid:5432/lineup"
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("DATABASE_URL", dsn)

    with caplog.at_level("INFO"):
        async with app.router.lifespan_context(app):
            settings = app.state.settings
            assert settings.database_url.get_secret_value() == dsn
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test.invalid"
            ) as client:
                response = await client.get("/health")

    assert response.status_code == 200
    assert response.content == b'{"status":"ok"}'
    assert password not in repr(settings)
    assert password not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("app_env", [None, "", "   "])
async def test_startup_rejects_missing_or_blank_app_env(
    app_env: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    if app_env is not None:
        monkeypatch.setenv("APP_ENV", app_env)

    with pytest.raises(ConfigurationError, match=r"settings: APP_ENV$"):
        async with app.router.lifespan_context(app):
            pytest.fail("Startup unexpectedly succeeded")


@pytest.mark.anyio
@pytest.mark.parametrize("variable", ["DATABASE_URL", "TEST_DATABASE_URL"])
@pytest.mark.parametrize(
    "dsn",
    [
        "postgresql+psycopg://lineup:p202-invalid-secret@db.invalid:bad/lineup",
        "postgresql://lineup:p202-invalid-secret@db.invalid/lineup",
        "postgresql+psycopg://lineup:p202-invalid-secret@db.invalid/",
    ],
)
async def test_startup_rejects_invalid_database_urls_without_disclosing_input(
    variable: str,
    dsn: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv(variable, dsn)

    with caplog.at_level("INFO"), pytest.raises(
        ConfigurationError, match=rf"settings: {variable}$"
    ) as failure:
        async with app.router.lifespan_context(app):
            pytest.fail("Startup unexpectedly succeeded")

    assert "p202-invalid-secret" not in str(failure.value)
    assert failure.value.__cause__ is None
    assert failure.value.__context__ is None
    assert "p202-invalid-secret" not in caplog.text
