# ODL Video Service — AI Agent Instructions

A video hosting platform for MIT's Office of Digital Learning (ODL). Videos are stored in AWS S3, transcoded via AWS MediaConvert (`mitol-django-transcoding`), and delivered through signed CloudFront URLs. Authentication is handled by Keycloak (federating to MIT Touchstone). Access control is managed via **KeycloakGroups** (historically called MoiraLists — renamed in migration `0040`).

---

## Technology Stack

| Layer | Technology |
|-------|-----------|
| Language | Python 3.13 |
| Framework | Django 4.2, Django REST Framework |
| Package manager | `uv` (not pip, not poetry) |
| Database | PostgreSQL 18 |
| Cache / broker | Redis 8 |
| Async tasks | Celery + celery-redbeat (scheduled tasks) |
| Auth | Keycloak OIDC via `social-auth-app-django` |
| Video delivery | AWS S3 + CloudFront (signed URLs) |
| Transcoding | AWS MediaConvert (via `mitol-django-transcoding`) |
| Frontend | React 18, Redux, TypeScript, Webpack 5 |
| JS test runner | Mocha + Chai + @testing-library/react |
| JS package manager | Yarn 1.22.22 |
| Node version | 24.20.0 |
| Linting (Python) | `ruff` |
| Linting (JS) | ESLint + prettier-eslint |
| Containerization | Docker Compose |

---

## Running Tests

### Python tests

```bash
# Full test suite (pytest + migration checks)
./scripts/test/python_tests.sh

# Just pytest directly
uv run pytest

# Single file or test
uv run pytest ui/models_test.py
uv run pytest ui/models_test.py::test_video_model_s3keys

# With coverage
uv run pytest --cov .
```

`pytest.ini` configures `--reuse-db` (schema is reused between runs; use `--create-db` to force a fresh schema). All AWS/Celery/external env vars are pre-set to fake values in `pytest.ini` so no real `.env` is needed for tests.

### JavaScript tests

```bash
# All JS tests
yarn test          # or: npm run test

# With coverage
yarn coverage

# Watch mode
yarn watch

# Single file
./scripts/test/js_test.sh static/js/components/VideoPlayer_test.tsx
```

---

## Linting and Formatting

### Python

```bash
# Check formatting
uv run ruff format --check . --exclude '*/migrations/'

# Apply formatting
uv run ruff format . --exclude '*/migrations/'

# Check lint rules (and auto-fix)
uv run ruff check --fix . --exclude '*/migrations/'
```

Migrations are excluded from ruff linting and formatting — never run ruff on migration files.

### JavaScript

```bash
# ESLint
yarn lint          # lint static/js

# Type-check everything except the tests
yarn tsc

# Format with prettier-eslint
yarn fmt           # write changes
yarn fmt:check     # check only (no writes)

# SCSS lint
yarn scss_lint
```

### prek (all checks)

```bash
uv sync
uv run prek install -f  # replaces an existing pre-commit git hook
uv run prek run --all-files
```

prek reads `.pre-commit-config.yaml` and runs: `ruff-check`, `ruff-format`, `detect-secrets`, `shellcheck`, `actionlint`, `zizmor`, `yamllint`, `shfmt`, and a custom `drf-lint` hook that detects N+1 risks in DRF serializers. The `drf_lint_baseline.json` file records known baseline violations.

---

## Development Server

```bash
# Start all services (web, celery, webpack watch, postgres, redis, nginx)
docker-compose up

# Access the app at http://localhost:8089 (via nginx proxy)
# Direct Django app at http://localhost:8087
# Webpack dev server at http://localhost:8082
```

The `web` service runs `uwsgi`, the `watch` service runs webpack in dev mode with HMR, and the `celery` service runs both the worker and beat scheduler (`-B` flag).

---

## Django Apps

| App | Location | Purpose |
|-----|----------|---------|
| `ui` | `ui/` | Core domain: Video, Collection, KeycloakGroup models; REST API; video upload/transcode/playback; edX integration |
| `cloudsync` | `cloudsync/` | Async tasks for syncing video data to AWS S3 and Cloudfront; YouTube sync |
| `mail` | `mail/` | Email notifications via Mailgun |
| `techtv2ovs` | `techtv2ovs/` | Migration data app for importing legacy TechTV content |
| `odl_video` | `odl_video/` | Project root: settings, URLs, Celery config, base models (`TimestampedModel`), custom envs helpers |
| `s3_sync` | `s3_sync/` | Standalone S3 sync scripts (not a Django app, no `apps.py`) |

### Key models in `ui`

- `Collection` — a grouping of videos with KeycloakGroup-based view/admin access control
- `Video` — video record with S3 keys, transcode status, subtitle support, YouTube status
- `VideoFile` — individual encoded video file linked to a Video
- `KeycloakGroup` — replaces the old `MoiraList` (renamed in migration `0040`); used for collection/video access control
- `EdxEndpoint` — an Open edX instance to which video metadata is posted (uses `EncryptedTextField` for credentials)

---

## Key Architectural Patterns

### Authentication and Authorization
- Keycloak OIDC via `social-auth-app-django` backend (`odl_video.backends.KeycloakJWKSOAuth2`, a `KeycloakOAuth2` subclass that verifies access tokens against the realm JWKS)
- `USE_KEYCLOAK=True` (default) enables Keycloak; set `False` for local dev without Keycloak (falls back to `ModelBackend`)
- Keycloak groups from the JWT `user_groups` claim are synced to Django `is_staff`/`is_superuser` via `odl_video.pipeline.assign_user_groups`
- Access to Collections/Videos is controlled via `KeycloakGroup` M2M fields (`view_lists`, `admin_lists`, `video_view_lists`)
- **Historical note**: `KeycloakGroup` was previously called `MoiraList` (MIT's mailing list permission system). Migration `0040` renamed it. Old variable names or comments may still reference "Moira."

### AWS Integration
- Four S3 buckets: upload (`VIDEO_S3_BUCKET`), transcode (`VIDEO_S3_TRANSCODE_BUCKET`), thumbnail (`VIDEO_S3_THUMBNAIL_BUCKET`), subtitle (`VIDEO_S3_SUBTITLE_BUCKET`)
- CloudFront delivers private video content via signed URLs (requires `CLOUDFRONT_PRIVATE_KEY` and `CLOUDFRONT_KEY_ID`)
- Video transcoding uses **AWS MediaConvert** via `mitol-django-transcoding`; job template is at `config/mediaconvert.json`

### edX Integration
- `EdxEndpoint` records (created in Django admin) hold the `base_url`, OAuth2 `client_id`/`secret_key` (encrypted), and `edx_video_api_path` for each Open edX instance
- A `Collection` is linked to an `EdxEndpoint` via `CollectionEdxEndpoint` (M2M through-table); `edx_course_id` on the collection identifies the target course
- When `edx_course_id` is first set, OVS **auto-assigns** an endpoint: course IDs containing `:xpro+` → endpoint with `.xpro.` in its URL; all others → endpoint with `.learn.` in its URL
- The **Sync Videos with edX** button triggers `post_collection_videos_to_edx` (Celery task in `ui/tasks.py`), which POSTs all `COMPLETE` video files to `<base_url>/api/val/v0/videos/` using a short-lived JWT fetched via `client_credentials` grant
- Both HLS and MP4 formats (excluding `ORIGINAL`) are pushed; verify at `<edx-base>/admin/edxval/video/`

### Celery
- Tasks are defined in `ui/tasks.py`, `cloudsync/tasks.py`, `mail/tasks.py`
- Scheduled tasks use `celery-redbeat` (Redis-backed beat scheduler)
- In tests: `CELERY_TASK_ALWAYS_EAGER=True` executes tasks synchronously

### Frontend (React)
- **React 18** (`createRoot`) — class components throughout, no hooks; `@testing-library/react` for testing
- **TypeScript**, not yet `strict` — Babel strips the types, so a type error does not fail the build; `yarn tsc` and the CI ledger (`scripts/test/ledger.sh`) check them. Shared types live in `static/js/types/`
- Redux + redux-thunk + redux-actions for state management
- Video.js 8 for video playback with quality selector, HLS, annotations
- Material Design via `@material/*` v0.33 (old MDC Web API)
- Entry points in `static/js/entry/`; bundled via Webpack 5

### N+1 Detection
- `nplusone` middleware is enabled in `DEBUG=True` mode (dev/local only)
- `drf-lint` prek hook catches ORM queries inside DRF serializer methods
- `drf_lint_baseline.json` tracks known baseline violations — update it when adding intentional query access in serializers
- Baseline entries are **line-keyed** (`path:line:col:CODE`), so any edit that shifts lines in `ui/serializers.py` makes them stale and reds the hook on code you did not change. Regenerate with:

  ```bash
  drf-lint --baseline drf_lint_baseline.json --generate-baseline ui/serializers.py
  ```

  Always read the resulting diff before committing — `--generate-baseline` records *every* current violation, so it will silently baseline a real N+1 you just introduced.
- `mitol-drf-lint` is unpinned in `.pre-commit-config.yaml` (no version under `additional_dependencies`), so prek picks up the newest release whenever it rebuilds the hook environment. A release that adds rules can therefore red the build on unchanged code — inspect the findings, then fix or baseline them.

---

## Test File Naming Conventions

- **Python**: `*_test.py` suffix (e.g., `models_test.py`, `views_test.py`) — MIT ODL convention
- **TypeScript**: `*_test.ts` / `*_test.tsx` suffix (e.g., `VideoPlayer_test.tsx`, `App_test.tsx`)
- **Do not** create `test_*.py` or `test_*.ts` files — they break from convention and may not be picked up by the test scripts correctly

---

## Settings and Environment

- Settings module: `odl_video.settings` (specified in `pytest.ini` as `--ds=odl_video.settings`)
- Custom env helpers (`get_string`, `get_bool`, `get_int`, etc.) live in `odl_video/envs.py` — use these instead of `os.environ` directly
- Copy `.env.example` to `.env` for local setup
- `DISABLE_WEBPACK_LOADER_STATS=True` is required in test environments (set in `pytest.ini`) to avoid webpack stats file errors

### Important environment variables

| Variable | Purpose |
|----------|---------|
| `SECRET_KEY` | Django secret key |
| `DATABASE_URL` | Postgres connection string |
| `REDIS_URL` | Redis URL |
| `USE_KEYCLOAK` | Enable/disable Keycloak auth (default `True`) |
| `VIDEO_S3_BUCKET` | Upload bucket |
| `VIDEO_CLOUDFRONT_DIST` | CloudFront distribution ID |
| `VIDEO_CDN_DISTRIBUTION_ID` | CloudFront CDN distribution ID (mandatory; used alongside `VIDEO_CLOUDFRONT_DIST`) |
| `CLOUDFRONT_PRIVATE_KEY` | RSA private key for signed URLs (single-line, `\n` escaped) |
| `FIELD_ENCRYPTION_KEY` | Key for `EncryptedTextField` fields |
| `VIDEO_S3_TRANSCODE_ENDPOINT` | MediaConvert endpoint URL for your AWS region |
| `TRANSCODE_JOB_TEMPLATE` | Path to job template (default: `config/mediaconvert.json`) |
| `AWS_ACCOUNT_ID` | 12-digit AWS account ID (used to build the MediaConvert IAM role ARN) |
| `AWS_ROLE_NAME` | IAM role name that MediaConvert assumes for transcoding |
| `MAILGUN_URL` / `MAILGUN_KEY` | Email delivery |
| `ODL_VIDEO_DB_DISABLE_SSL` | Set `True` for local dev without SSL on Postgres |

---

## Common Gotchas for AI Agents

1. **React 18, class components only** — The codebase has no hooks or stateful function components; match it with `React.Component`. `setState` outside event handlers is batched, so the DOM updates later, not inside the call — tests must `waitFor` it.
2. **TypeScript, not Flow** — New files under `static/js` are `.ts`, or `.tsx` if they contain JSX. Don't add Flow syntax (`// @flow`, `?string`).
3. **`uv` for Python** — All Python commands must be prefixed with `uv run` (e.g., `uv run pytest`, `uv run python manage.py`). Do not use `pip install`.
4. **`yarn` for JS** — Use `yarn add` / `yarn install`, not `npm install`.
5. **Moira → KeycloakGroup rename** — The permission group model was `MoiraList`, now `KeycloakGroup`. Migrations reference both names. Don't re-introduce `MoiraList`.
6. **Migrations excluded from ruff** — Never run `ruff format` or `ruff check` on files in any `migrations/` directory.
7. **`--reuse-db` is the default** — Tests reuse the DB schema. If you add a migration, run `uv run pytest --create-db` on the first run.
8. **Warnings-as-errors in tests** — `conftest.py` turns warnings into errors. New deprecation warnings from your code will fail tests.
9. **`social_django` conditionally enabled** — It is commented out of `INSTALLED_APPS`/`MIDDLEWARE` defaults but added at runtime when `USE_KEYCLOAK=True`. Don't hardcode it into the base lists.
10. **Encrypted fields** — `EdxEndpoint.client_id` and `secret_key` use `EncryptedTextField` from `django-encrypted-model-fields`. They require `FIELD_ENCRYPTION_KEY` to be set.
11. **`TimestampedModel` base** — All domain models should extend `TimestampedModel` from `odl_video.models`, which provides `created_at`, `updated_at`, and a custom manager with auto-updated `updated_at` on `.update()`.
12. **Front-end test files must match `*_test.{js,ts,tsx}`** — The test runner glob is `static/**/*/*_test.{js,ts,tsx}`. Files not matching this pattern are silently ignored.
