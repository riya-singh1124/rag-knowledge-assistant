#!/usr/bin/env sh
# Production entrypoint (Render / Docker).
set -e

python manage.py migrate --noinput
# Index + pin the sample documents. Idempotent; never blocks startup.
python manage.py seed_demo || echo "seed_demo failed; continuing without samples"

# Optional admin user from env (DJANGO_SUPERUSER_USERNAME/_EMAIL/_PASSWORD).
if [ -n "$DJANGO_SUPERUSER_USERNAME" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
  python manage.py createsuperuser --noinput 2>/dev/null || true
fi

exec gunicorn config.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --timeout 120 \
  --access-logfile /dev/null
