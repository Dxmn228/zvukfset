FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home app

COPY --chown=app:app . .
# collectstatic runs as app; WORKDIR itself is owned by root.
RUN mkdir -p /app/staticfiles && chown app:app /app/staticfiles
USER app

EXPOSE 8000
CMD ["sh", "-c", "python manage.py collectstatic --noinput && exec gunicorn --config gunicorn.conf.py zvukfest.wsgi:application"]
