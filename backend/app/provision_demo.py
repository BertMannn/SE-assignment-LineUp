"""Explicit development and disposable-test provisioning for LineUp."""

import os
import sys
import warnings
from getpass import GetPassWarning, getpass

from argon2.exceptions import HashingError
from sqlalchemy import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.authentication.passwords import InvalidPassword, hash_password, validate_new_password
from app.config import ConfigurationError, Settings, load_settings
from app.data_access.database import (
    DatabaseConnectionError,
    create_database_engine,
    create_session_factory,
)
from app.data_access.demo import (
    DEMO_FACILITIES,
    ProvisioningConflict,
    ensure_demo_facility,
    ensure_demo_manager,
    lock_demo_provisioning,
)
from app.data_access.disposable import UnsafeTestDatabase, create_test_engine


class ProvisioningError(RuntimeError):
    """Provisioning could not safely create the demonstration records."""


def provision_demo(engine: Engine, passwords: dict[str, str]) -> int:
    """Create missing records atomically and return the number of managers created."""
    for facility in DEMO_FACILITIES:
        password = passwords.get(facility.manager_email)
        if password is None:
            raise ProvisioningError("A local password is required for each demonstration manager")
        validate_new_password(password)

    managers_created = 0
    sessions = create_session_factory(engine)
    with sessions.begin() as session:
        lock_demo_provisioning(session)
        for facility in DEMO_FACILITIES:
            venue_id = ensure_demo_facility(session, facility)
            password = passwords[facility.manager_email]
            if ensure_demo_manager(session, facility, venue_id, lambda: hash_password(password)):
                managers_created += 1
    return managers_created


def _provisioning_engine(settings: Settings) -> Engine:
    if settings.app_env == "development":
        return create_database_engine(settings.database_url)
    if settings.app_env == "test":
        return create_test_engine(settings, os.environ.get("LINEUP_TEST_DB_TOKEN"))
    raise ProvisioningError("Provisioning requires APP_ENV=development or APP_ENV=test")


def main() -> int:
    try:
        engine = _provisioning_engine(load_settings())
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                passwords = {
                    facility.manager_email: getpass(f"Password for {facility.manager_email}: ")
                    for facility in DEMO_FACILITIES
                }
            created = provision_demo(engine, passwords)
        finally:
            engine.dispose()
    except (
        ConfigurationError,
        DatabaseConnectionError,
        InvalidPassword,
        ProvisioningConflict,
        ProvisioningError,
        UnsafeTestDatabase,
    ) as error:
        print(str(error), file=sys.stderr)
        return 1
    except (EOFError, GetPassWarning, KeyboardInterrupt, OSError):
        print("Provisioning requires local, non-echoing password input", file=sys.stderr)
        return 1
    except (HashingError, SQLAlchemyError):
        print("Provisioning failed. Check the database configuration and migration status.", file=sys.stderr)
        return 1

    print(f"Demonstration data ready. Managers created: {created}. Existing passwords preserved.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit("Provisioning takes no arguments. Enter passwords at the hidden prompts.")
    raise SystemExit(main())
