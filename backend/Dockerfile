FROM python:3.12.16-slim-trixie AS backend

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.in constraints.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.in \
    && python -m pip check \
    && useradd --system --user-group --no-create-home lineup

COPY app/ ./app/
COPY alembic.ini ./
COPY alembic/ ./alembic/

USER lineup

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--lifespan", "on", "--no-access-log"]

FROM backend AS test

USER root
COPY requirements-dev.in pytest.ini ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements-dev.in \
    && python -m pip check
COPY tests/ ./tests/
USER lineup
CMD ["python", "-m", "pytest", "-W", "error", "--postgres", "-p", "no:cacheprovider"]

FROM backend AS runtime
