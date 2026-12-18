# Backend API

FastAPI application in `backend/app/`, served by uvicorn. It reads the catalogue, review and ML tables written by the pipeline and `ml.publish`. It writes only application data: users, sessions, saved courses, audit log and usage events.

```powershell
. .\scripts\env.ps1
.\scripts\db.ps1 start
alembic -c backend\alembic.ini upgrade head        # as the schema owner (OWNER_DATABASE_URL)
python -m backend.manage create-admin --email you@example.org --name "Your Name"
.\scripts\api.ps1                                   # http://127.0.0.1:8000 ; docs: /api/docs (dev only)
```

There is no default administrator account. `create-admin` reads the password from a hidden prompt, or from `ADMIN_PASSWORD`; it never takes it as a command-line argument.

## Layout

| Path | Purpose |
|---|---|
| `app/main.py` | App factory, middleware, error handlers |
| `app/config.py` | Settings from environment / `.env` |
| `app/security.py` | Argon2id, session tokens, CSRF tokens, rate limiter |
| `app/middleware.py` | Request IDs, security headers, body size limit |
| `app/deps.py` | DB transaction per request, current user, role checks, CSRF, rate-limit dependencies |
| `app/services/recommender.py` | Loads the active retrieval artifact and ranks with `ml.ranking`; full-text fallback |
| `app/services/catalog.py` | Catalogue SQL (bound parameters, whitelisted sort orders) |
| `app/routers/*` | Endpoints, listed below |
| `manage.py` | Operator CLI (`create-admin`) |
| `migrations/versions/0003_*`, `0004_*` | Application tables; materialised per-course sentiment |

## Endpoints

| Method and path | Access | Notes |
|---|---|---|
| `GET /api/health` | public | Database and recommender state only |
| `GET /api/auth/csrf` | public | Issues the CSRF cookie |
| `POST /api/auth/register`, `POST /api/auth/login` | public, rate-limited | |
| `POST /api/auth/logout` | public | |
| `GET /api/auth/me`, `GET /api/auth/session` | user / public | |
| `POST /api/auth/change-password` | user | Ends all other sessions |
| `GET /api/courses` | public | `q`, `domain`, `category`, `level`, `min_rating`, `sort`, `page`, `page_size` (≤ 50) |
| `GET /api/categories` | public | |
| `GET /api/courses/{slug}` | public | Includes skills, star histogram, model sentiment, aspects |
| `GET /api/courses/{slug}/reviews` | public | Paginated; filter by `sentiment` |
| `GET /api/courses/{slug}/similar` | public | |
| `POST /api/recommendations` | public, rate-limited | `{query, level?, k?, exclude_saved?}` |
| `GET /api/me/recommendations` | user | From saved courses and stated interests |
| `POST /api/recommendations/explain` | public, LLM rate limit (12/min) | `{query, level?, slugs[≤10]}`; grounded Qwen explanations with per-item template fallback (see [LLM.md](LLM.md)) |
| `GET /api/courses/{slug}/review-summary` | public, LLM rate limit | Strengths and concerns citing real review excerpts |
| `GET /api/llm/status` | public | Whether the local model is reachable |
| `PATCH /api/me` | user | `display_name`, `preferred_level`, `interests` |
| `GET /api/me/saved`, `PUT /api/me/saved/{slug}`, `DELETE /api/me/saved/{slug}` | user | |
| `GET /api/analytics/overview` | public | Aggregates only; cached for 10 min |
| `GET /api/analytics/courses/{slug}` | public | |
| `GET /api/admin/overview` | admin | |
| `GET /api/admin/pipeline/runs`, `GET /api/admin/pipeline/runs/{run_id}` | admin | Runs, stages, quality checks, source provenance |
| `GET /api/admin/models` | admin | |
| `GET /api/admin/users`, `PATCH /api/admin/users/{id}` | admin | |
| `GET /api/admin/audit` | admin | |
| `POST /api/admin/recommender/reload` | admin | |

Every recommendation response carries `meta`:
- `retrieval`: `index` or `fulltext_fallback`;
- the artifact version and active sentiment model;
- `explanation_source`: `template` (instant). The client then requests LLM wording separately from `/api/recommendations/explain`, so a slow or unavailable model never delays results;
- `latency_ms`.

## Security controls

| Threat | Control |
|---|---|
| Password theft | Argon2id (argon2-cffi defaults, RFC 9106 low-memory profile); transparent rehash on login. Policy: 10–128 characters, rejects common or repetitive passwords and ones containing the e-mail name or display name. |
| Session theft | Random 256-bit token in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over HTTPS or in production). Only its SHA-256 digest is stored. Sessions expire after 7 days, or 24 h idle. A new token is issued on login and on password change. Deactivating a user or changing their role ends their sessions at once. |
| CSRF | Signed double-submit token: a cookie plus an `X-CSRF-Token` header, HMAC'd with `SECRET_KEY`, required on every POST/PUT/PATCH/DELETE. If the browser sends an `Origin`, it must be an allowed origin. |
| Brute force | Per-IP sliding-window limits (auth 10/min, recommendations 30/min, other 240/min) returning `429` with `Retry-After`. Accounts lock for 15 min after 8 failed logins. |
| User enumeration | Identical login error for unknown e-mail, wrong password and locked accounts. Unknown e-mails are verified against a dummy hash so timing matches. (Registration does report a duplicate e-mail; it is rate-limited.) |
| SQL injection | SQLAlchemy `text()` with bound parameters everywhere. The few dynamic fragments (sort order, updated columns) come from fixed whitelists, never from input. Tested with injection payloads. |
| XSS | The API returns JSON only, with `Content-Security-Policy: default-src 'none'` and `nosniff`. Review text is untrusted data, rendered as text by React (never as HTML). |
| Mass assignment | Request models use `extra="forbid"`: `role`, `is_admin` and other unknown fields are rejected with `422`. |
| Information leakage | Unhandled errors return a generic `500` with a request ID; details go to the server log only. Validation errors never echo submitted values (passwords). The `Server` header is removed. Interactive API docs are disabled in production. Password hashes and session data never appear in responses. |
| Oversized requests | 64 KiB request body limit, enforced on both declared and streamed length. |
| Database privileges | The API connects as `course_app`. It can only read catalogue, pipeline and ML tables. It writes users, sessions and saved courses, and can only insert into the audit log and usage events. Tests assert `permission denied` for catalogue and audit tampering. |
| Secrets | `DATABASE_URL` and `SECRET_KEY` come from the environment or `.env` (gitignored; `.env.example` lists the keys). The app refuses to start without a 32+ character secret. |
| CORS | Explicit origin list with credentials; no wildcard. |
| Host header attacks | `ALLOWED_HOSTS` is enforced by Starlette `TrustedHostMiddleware`; other `Host` values get `400`. `*` is accepted only outside production. |
| Spoofed client IP | With `TRUST_PROXY_HEADERS=true` the client address is the `X-Forwarded-For` entry `PROXY_HOPS` places from the right, so client-supplied left entries are ignored. A missing, short or malformed header falls back to the socket peer; with trust off the header is ignored. Rate limits and audit logs use this address. |
| Frontend serving | `SERVE_FRONTEND=true` serves the built SPA (`FRONTEND_DIST`, default `frontend/dist`) from the API origin: static assets plus an `index.html` fallback for client-side routes. `/api/*` is never shadowed (unknown API paths return a JSON `404`). Security headers still apply, with a same-origin CSP for the SPA. Startup fails if `index.html` is missing. |
| Unsafe production config | With `ENVIRONMENT=production` the app refuses to start (`ConfigError`) on a placeholder `SECRET_KEY` or database password, wildcard `ALLOWED_HOSTS`, non-https `CORS_ORIGINS`, or a remote Ollama endpoint without https. Invalid settings are reported by name only, never by value. |
| Supply chain at runtime | Embedding models load from the local cache with `HF_HUB_OFFLINE=1`; no calls to the model hub while serving. |
| Privacy | Recommendation usage events store counts and latency only, never the query text. Review data contains no reviewer names. |

## Recommendation serving

At startup the service:
1. Loads the active retrieval artifact (`artifacts/retrieval/ACTIVE`). The MiniLM query encoder runs on the **CPU**, keeping the GPU free for the local LLM.
2. Reads per-course ranking signals from PostgreSQL: catalogue rating, review star statistics, model-based sentiment shares and skills.

Each request then:
- Retrieves the top 100 candidates and re-ranks them with `ml.ranking.rank`.
- Builds explanations from measured facts only:
  - skills that appear in the request;
  - rating;
  - review sentiment share;
  - level match;
  - "Similar to *X*, which you saved".

  Generic words such as "data" do not count as a skill match on their own.

Personal recommendations use each user's saved courses (a centroid of item similarities) plus their stated interests. These are real, explicit interactions. They are stored in `saved_courses`, which a future collaborative-filtering model could use once enough users exist.

If the artifact is missing or fails to load, candidates come from PostgreSQL full-text search instead, and `meta.retrieval` reports `fulltext_fallback`. Admins can reload the signals after a pipeline or model publish without restarting the server.

Measured on the real catalogue (3,424 courses, laptop CPU, warm):
- free-text recommendation: 55–75 ms server time;
- course list and search: 8–60 ms;
- course detail and similar courses: under 10 ms.

`course_sentiment` became a materialised view (migration 0004) after the plain view made course pages take about 300 ms.

## Tests

`tests/backend/` (24 tests) runs the real pipeline on fixture zips into `coursedb_test` and exercises the API through `TestClient`:
- auth flows, lockout, CSRF and Origin checks;
- headers, rate limits, body limit;
- role enforcement, database privilege denial;
- search, filters and injection payloads;
- recommendations and the fallback;
- saved courses and personal recommendations;
- analytics;
- admin user management and audit.

## Known limitations

- The rate limiter and analytics cache live in process memory. Running several API workers would need a shared store (e.g. Redis).
- There are no verification e-mails and no password-reset flow yet. A signed-in user can change their password; an administrator can reactivate an account.
- Registration reveals whether an e-mail is already registered. That is a usability trade-off, mitigated by rate limiting.
