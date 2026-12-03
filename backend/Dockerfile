FROM python:3.12.16-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.in constraints.txt ./
RUN python -m pip install --no-cache-dir --only-binary=:all: -r requirements.in \
    && python -m pip check \
    && useradd --system --user-group --no-create-home lineup

COPY app/ ./app/

USER lineup

EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--lifespan", "on"]
