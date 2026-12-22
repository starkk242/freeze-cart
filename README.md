# Freeze the cart

A cart whose payment is taken from a frozen snapshot, plus an order-history
import and a versioned return-risk model. The reasoning is in [DESIGN.md](DESIGN.md).

- Python 3.12 or newer (tested on 3.12 and 3.14), Django 5.2, DRF, PostgreSQL 17, scikit-learn
- **Time spent:** about 1.5 hours, working with Claude Code (see [AI tools](#ai-tools))

## Setup

Needs Docker and Python 3.12.

```sh
docker compose up -d --wait        # Postgres on localhost:5433
python3.12 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate           # also seeds the catalogue
python manage.py import_history order_history.csv
python manage.py train_return_model
```

If 5433 is taken, `export POSTGRES_PORT=5434` before the first command; Compose
and Django both read it.

## Run

```sh
python manage.py runserver         # http://127.0.0.1:8000
```

Open http://127.0.0.1:8000/api/docs/ for Swagger, where every endpoint can be tried from
the browser. It is served only while `DEBUG` is on, and loads its assets from a CDN.

```sh
curl -X POST localhost:8000/api/carts/
curl -X POST localhost:8000/api/predictions/return-risk -H 'Content-Type: application/json' \
  -d '{"email":"new@example.com","sku":"lamp","extraCode":null,"channel":"app","createdAt":"2026-07-01T22:15:00Z"}'
```

## Run it as in production

```sh
docker compose --profile app up -d --build --wait app sweeper   # port 8000, or $APP_PORT
docker compose exec app python manage.py import_history order_history.csv --rejects /tmp/rejects.csv
docker compose exec app python manage.py train_return_model
```

This runs the migrations, gunicorn and a sweeper that expires due holds every minute. The
containers have `DEBUG` off, a non-root user, a read-only file system and no capabilities.

## Deploy

1. Build the image once, and run `python manage.py migrate` as a single job. Two at the same
   time can fail.
2. Replace the app containers one by one, waiting for `/healthz`. Restart one if `/livez`
   fails. Both answer by IP address and over plain HTTP.
3. Run one sweeper. Extra ones are harmless.

| Variable | In production |
|---|---|
| `DJANGO_SECRET_KEY` | required, long and random |
| `DJANGO_ALLOWED_HOSTS` | your domain |
| `DJANGO_HTTPS` | `1`, behind a TLS proxy that overwrites `X-Forwarded-Proto` |
| `DJANGO_HSTS_SECONDS` | 3600 by default; raise it once HTTPS is proven |
| `EXPIRE_ENDPOINT` | `0`, because the endpoint trusts the caller's clock |
| `POSTGRES_*`, `PGSSLMODE` | the managed database, with `verify-full` |
| `MODEL_DIR` | storage that every app server shares |

Left to the platform: authentication and rate limiting in front of the API, database
backups, metrics and tracing. Alert on 5xx answers, on a failed `train_return_model`, and on
pending attempts more than five minutes past `hold_expires_at` (the sweeper has stopped).

## Test

```sh
python manage.py test              # against the Compose Postgres
```

## Layout

| Path | What |
|---|---|
| `shop/services.py` | cart, snapshot, stock and payment rules |
| `returns/cleaning.py`, `returns/importer.py` | row checks (shared with the API); streaming import |
| `returns/ml.py` | features, training, activation gate, prediction |
| `*/views.py` | JSON in and out only |
| `config/docs.py` | endpoint descriptions for Swagger |
| `config/errors.py` | error code to HTTP status |
| `config/health.py`, `config/parsers.py` | probes; limits on request bodies |

## Commands

- `import_history PATH [--rejects rejects.csv]` creates 112 rows from the supplied
  file and rejects 10. A second run creates 0 and skips 112.
- `train_return_model [--min-auc 0.60]` writes to `artifacts/` (or `$MODEL_DIR`). It
  exits with 1 if the new version is saved but not activated.
- `activate_model VERSION` rolls back to a saved version, after checking that it loads.
- `expire_holds` expires the holds that are due now. The sweeper runs it.

## Where the brief left room

- A pending attempt is returned **before** the cart is checked. Otherwise a cart
  emptied, or stock used up, after the first begin would turn the second into an error.
- `status` alone decides whether an attempt has expired. A hold that is past its time
  but not yet swept can still be completed, because its stock is still reserved.
- `PUT lines` accepts an unknown sku, which `begin_payment` then rejects as
  `invalid_cart`. A negative qty is refused immediately with the same code.
- `duplicate_order_id` also applies when the earlier line was itself rejected.
- Values are trimmed only where the brief says so, so `H0001` and `H0001 ` are two order ids.
- An email over 254 characters is `invalid_email`: the index could not store it.
- Creating a cart answers 201; every other success answers 200.
- Malformed input that has no code in the brief answers 400: `invalid_request`, or for
  predictions the import's code (`bad_date`, `extra_not_allowed`, ...).
- Three codes are added: `payload_too_large` (413, a body over 64 KB), `unavailable` (503,
  the database is down, or a lock or query took too long) and `model_unavailable` (503, the
  active version's artifact cannot be loaded).

## Not included

- There is no authentication (out of scope). `POST /api/payments/expire/` trusts the
  caller's `now`, as specified; set `EXPIRE_ENDPOINT=0` to remove it.

## Commit history

The first 33 commits share a timestamp: the first working version and the first round of
fixes were split into small steps afterwards. A later round of nine was also committed together.

## AI tools

- **Claude Code (Claude Opus 5.6)** wrote the code, tests, README and DESIGN.md from the
  brief, and ran the checks.
- **My part** was directing and challenging it. On the design, I pressed on why this is
  one app and not microservices, how it would be deployed and rolled back, and what leaving
  out authentication exposes. The outcome is at the
  top of DESIGN.md and under "Deploy" above. On the code, my requests led to:
  - a production-level check and a second pass over the brief: the `expire_holds` command
    and its sweeper, safer import and training failures, JSON errors, logging and `/healthz`
  - a review of the tests: stricter checks on restocking, UTC hours, tied order times and
    the training split, plus a coverage measurement
  - an API that can be tried from the browser: Swagger, in development only
- **Where I disagreed:** it called the first version finished and I did not accept that.
  Its tests passed, but the second pass found that nothing ever ran `expire_holds`, so
  abandoned carts would have held stock forever, and that one malformed email could stop a
  whole import. Later the tests had 97% coverage, yet missed 5 of 22 bugs planted on
  purpose. Passing tests and high coverage were not enough evidence, so both were fixed.
