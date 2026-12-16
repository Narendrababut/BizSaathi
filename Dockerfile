FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8080
WORKDIR /srv

COPY pyproject.toml ./
COPY app ./app
COPY alembic.ini ./
COPY migrations ./migrations
RUN pip install --no-cache-dir --upgrade pip && pip install --no-cache-dir . && useradd --create-home appuser
# The bold PDF font (an instance of the variable Noto font) is made here once, not in the first bill after a deploy.
RUN python -c "from app.engines.bills import UNICODE, _bold_font; UNICODE and _bold_font()"
USER appuser

# Migrations first (Alembic's version table makes a repeat run a no-op), then the app.
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
