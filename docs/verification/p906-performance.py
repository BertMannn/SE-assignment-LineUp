"""Time authenticated HTTP discovery in the isolated Compose test project."""

import json
import math
import os
import platform
import statistics
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from importlib.metadata import version
from pathlib import Path
from secrets import token_hex
from threading import Barrier
from time import perf_counter_ns, sleep
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.authentication.passwords import hash_password
from app.config import load_settings
from app.data_access.database import create_session_factory
from app.data_access.disposable import create_test_engine
from app.data_access.models import Activity, Court, Enrollment, PaymentMethod, User, Venue


ORIGIN = "http://127.0.0.1:8000"
PATH = "/api/v1/activities"
USERS = 10
ROUNDS = 10
ZONE = ZoneInfo("Europe/Copenhagen")


def seed(sessions, password):
    day = datetime.now(ZONE).date() + timedelta(days=2)
    identities = [uuid4() for _ in range(USERS)]
    locations = ["Odense", "Svendborg", "Nyborg", "Middelfart", "Assens"]
    sports = ["badminton", "tennis", "padel", "volleyball", "basketball"]
    available = []
    with sessions.begin() as session:
        for index, player_id in enumerate(identities):
            session.add(User(id=player_id, email=f"p906-{index}@example.test",
                             password_hash=hash_password(password), role="player"))
        venues = [Venue(id=uuid4(), name=f"Fixture sports centre {index + 1}", location=location)
                  for index, location in enumerate(locations)]
        session.add_all(venues)
        session.flush()
        courts = [Court(id=uuid4(), venue_id=venue.id, label=f"Hall {number + 1}", kind="court")
                  for venue in venues for number in range(2)]
        methods = [PaymentMethod(id=uuid4(), player_id=player_id, provider_reference=f"fixture-{uuid4()}",
                                 registered_at=datetime.now(UTC)) for player_id in identities]
        session.add_all([*courts, *methods])
        session.flush()
        for index in range(100):
            court_number = index % len(courts)
            location = locations[court_number // 2]
            sport = sports[(index + index // 10) % len(sports)]
            start_day = day + timedelta(days=index // 20)
            hour = 17 + (index // 10) % 2
            start = datetime.combine(start_day, time(hour), ZONE).astimezone(UTC)
            state = "pending" if index < 80 else "confirmed" if index < 90 else "cancelled"
            deadline = start - timedelta(hours=1) if index < 80 else datetime.now(UTC) - timedelta(hours=1)
            activity = Activity(
                id=uuid4(), court_id=courts[court_number].id, sport=sport, starts_at=start,
                ends_at=start + timedelta(hours=1), enrollment_deadline_at=deadline,
                cancellation_deadline_at=start - timedelta(hours=1), minimum_participants=4,
                maximum_participants=8, price_minor=5250, confirmation_state=state,
            )
            session.add(activity)
            if index < 80:
                available.append((start, str(activity.id), sport, location, start_day.isoformat()))
                if index % 4 == 0:
                    session.flush()
                    session.add(Enrollment(
                        id=uuid4(), player_id=identities[court_number], activity_id=activity.id,
                        payment_method_id=methods[court_number].id, participation_state="holding_place",
                        accepted_at=datetime.now(UTC),
                    ))
    return day.isoformat(), sorted(available)


def exercise(password, day, available):
    filters = [
        {}, {"sport": "badminton"}, {"location": "odense"}, {"date": day},
        {"sport": "badminton", "location": "odense", "date": day},
    ]
    expected = [
        [activity_id for _, activity_id, sport, location, date in available
         if all(params.get(key, value) == value for key, value in
                (("sport", sport), ("location", location.lower()), ("date", date)))]
        for params in filters
    ]
    ready = Barrier(USERS, timeout=60)

    def player(index):
        samples = []
        with httpx.Client(base_url=ORIGIN, timeout=10, trust_env=False) as client:
            login = client.post("/api/v1/auth/login", json={"email": f"p906-{index}@example.test", "password": password})
            login.raise_for_status()
            client.headers["Authorization"] = f"Bearer {login.json()['data']['access_token']}"
            warmup = client.get(PATH)
            if warmup.status_code != 200 or [row["id"] for row in warmup.json()["data"]] != expected[0]:
                raise RuntimeError("Discovery warm-up did not match seeded availability")
            for round_number in range(ROUNDS):
                variant = (index + round_number) % len(filters)
                ready.wait()
                before = perf_counter_ns()
                status = None
                error = None
                try:
                    response = client.get(PATH, params=filters[variant])
                    status = response.status_code
                    elapsed = perf_counter_ns() - before
                    if status != 200:
                        error = "HTTP failure"
                    elif [row["id"] for row in response.json()["data"]] != expected[variant]:
                        error = "Unexpected result"
                except (httpx.HTTPError, ValueError, TypeError, KeyError) as failure:
                    elapsed = perf_counter_ns() - before
                    error = type(failure).__name__
                samples.append({"user": index + 1, "round": round_number + 1, "variant": variant,
                                "ms": elapsed / 1e6, "status": status, "error": error})
        return samples

    with ThreadPoolExecutor(max_workers=USERS) as pool:
        return filters, [sample for rows in pool.map(player, range(USERS)) for sample in rows]


def main():
    if "DATABASE_URL" in os.environ:
        raise RuntimeError("Run only through p906-performance.sh")
    settings = load_settings()
    engine = create_test_engine(settings, os.environ.get("LINEUP_TEST_DB_TOKEN"))
    password = token_hex(16)
    with engine.begin() as connection:
        if inspect(connection).get_table_names():
            raise RuntimeError("Performance fixtures require a fresh disposable database")
        migration = Config("alembic.ini")
        migration.attributes["connection"] = connection
        command.upgrade(migration, "head")
        postgres = connection.exec_driver_sql("SHOW server_version").scalar_one()
    day, available = seed(create_session_factory(engine), password)
    engine.dispose()
    env = dict(os.environ, DATABASE_URL=settings.test_database_url.get_secret_value(),
               JWT_SIGNING_SECRET=token_hex(32), JWT_ISSUER="lineup-p906", JWT_AUDIENCE="lineup-p906")
    with subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                           "--lifespan", "on", "--no-access-log", "--log-level", "warning"], env=env) as server:
        try:
            for _ in range(100):
                try:
                    if httpx.get(f"{ORIGIN}/health", timeout=1, trust_env=False).status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                if server.poll() is not None:
                    raise RuntimeError("FastAPI process exited before measurement")
                sleep(0.1)
            else:
                raise RuntimeError("FastAPI did not start")
            filters, samples = exercise(password, day, available)
        finally:
            server.terminate()

    times = sorted(row["ms"] for row in samples)
    good = sum(row["error"] is None for row in samples)
    on_time = sum(row["error"] is None and row["ms"] <= 2000 for row in samples)
    result = {
        "run_utc": datetime.now(UTC).isoformat(),
        "environment": {"os": platform.platform(), "python": platform.python_version(),
                        "cpu": next((line.split(":", 1)[1].strip()
                                     for line in Path("/proc/cpuinfo").read_text().splitlines()
                                     if line.startswith("model name")), platform.machine()),
                        "logical_cpus": os.cpu_count(),
                        "memory": next(line.split(":", 1)[1].strip()
                                       for line in Path("/proc/meminfo").read_text().splitlines()
                                       if line.startswith("MemTotal:")),
                        "postgresql": postgres, "fastapi": version("fastapi"), "uvicorn": version("uvicorn"),
                        "httpx": version("httpx"), "transport": "HTTP loopback"},
        "dataset": {"activities": 100, "available_pending": 80, "closed_confirmed": 10, "cancelled": 10,
                    "held_places": 20, "venues": 5, "courts": 10, "first_copenhagen_date": day},
        "filters": filters,
        "summary": {"requests": len(times), "users": USERS, "successful": good, "unsuccessful": len(times) - good,
                    "min_ms": times[0], "median_ms": statistics.median(times),
                    "p95_nearest_rank_ms": times[math.ceil(0.95 * len(times)) - 1], "max_ms": times[-1],
                    "responses_within_2s": sum(elapsed <= 2000 for elapsed in times),
                    "successful_within_2s": on_time, "percentage": 100 * on_time / len(times),
                    "criterion": "Pass" if on_time >= 95 else "Fail"},
        "samples": samples,
    }
    print(json.dumps(result, indent=2))
    return 0 if on_time >= 95 else 1


if __name__ == "__main__":
    sys.exit(main())
