from collections.abc import Generator

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--postgres", action="store_true", help="run PostgreSQL integration tests")
    parser.addoption(
        "--require-postgres",
        action="store_true",
        help="fail if PostgreSQL integration tests are missing or skipped",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if not config.getoption("--postgres"):
        skip = pytest.mark.skip(reason="enable with --postgres in the disposable Compose stack")
        for item in items:
            if item.get_closest_marker("postgres"):
                item.add_marker(skip)


def pytest_collection_finish(session: pytest.Session) -> None:
    if session.config.getoption("--require-postgres"):
        if not session.config.getoption("--postgres"):
            raise pytest.UsageError("--require-postgres requires --postgres")
        if not any(item.get_closest_marker("postgres") for item in session.items):
            raise pytest.UsageError("No PostgreSQL integration tests were selected")


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report(
    collector: pytest.Collector,
) -> Generator[None, pytest.CollectReport, pytest.CollectReport]:
    report = yield
    if collector.config.getoption("--require-postgres") and report.skipped:
        report.outcome = "failed"
        report.longrepr = f"Test collection unexpectedly skipped: {report.nodeid}"
    return report


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if (
        report.skipped
        and item.get_closest_marker("postgres")
        and item.config.getoption("--require-postgres")
    ):
        report.outcome = "failed"
        report.longrepr = "PostgreSQL integration test unexpectedly skipped"
    return report


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
