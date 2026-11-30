#!/bin/sh
# Starts the API in Docker: wait for Postgres, migrate, seed demo data on the first start only, then serve.
set -e

echo "Waiting for the database..."
python - <<'PY'
import os, time
import psycopg
for attempt in range(60):
    try:
        psycopg.connect(host=os.environ["DB_HOST"], port=os.environ.get("DB_PORT", "5432"),
                        dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                        password=os.environ["DB_PASSWORD"]).close()
        break
    except Exception:
        time.sleep(2)
else:
    raise SystemExit("The database did not come up")
PY

python manage.py migrate --noinput

if python manage.py shell -c "import sys; from accounts.models import User; sys.exit(0 if User.objects.filter(phone='+919000010001').exists() else 1)"; then
  echo "Demo data already present, skipping the seed."
else
  echo "First start: seeding demo data (a café and a salon, about 60 days of bills). This takes a few minutes."
  for cmd in seed_demo seed_sales seed_money seed_stock seed_team seed_restaurant seed_extras seed_licences; do
    echo "== $cmd"
    python manage.py "$cmd"
  done
fi

echo "Vidhura API ready. Open http://localhost:5173"
exec python manage.py runserver 0.0.0.0:8000
