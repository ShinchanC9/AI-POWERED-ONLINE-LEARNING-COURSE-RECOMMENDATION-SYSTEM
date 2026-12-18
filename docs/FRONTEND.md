# Frontend

React 19 + TypeScript single-page app in `frontend/`, built with Vite. Its only dependencies are React and React Router; there is no UI kit and no chart library. Charts are small hand-written components in `src/components/charts.tsx`.

## Running it

```powershell
. .\scripts\env.ps1 ; .\scripts\db.ps1 start
.\scripts\api.ps1                          # API on http://127.0.0.1:8000
cd frontend
$env:PATH = "D:\Big Data\tools\node;" + $env:PATH
npm ci                                     # first time only
npm run dev                                # http://localhost:5173
```

The Vite dev server proxies `/api` to the API. The browser therefore only ever talks to one origin, so the session and CSRF cookies are same-origin and CORS is not needed.

| Command | What it does |
|---|---|
| `npm run dev` | Dev server with the `/api` proxy |
| `npm run typecheck` | `tsc -b` in strict mode (app and tests) |
| `npm test` | Vitest + Testing Library in jsdom |
| `npm run build` | Type-checks, then writes the static bundle to `frontend/dist/` |

## Pages

| Route | Access | What it shows | API |
|---|---|---|---|
| `/` | public | Landing page, search box, example requests, dataset scale | `/api/analytics/overview` |
| `/courses` | public | Catalogue search with filters (domain, category, level, rating, sort), kept in the URL | `/api/courses`, `/api/categories` |
| `/courses/:slug` | public | Course facts, review statistics (stars vs. model sentiment, aspects), on-demand AI review summary with quoted evidence, reviews filtered by sentiment, similar courses | `/api/courses/{slug}`, `…/reviews`, `…/similar`, `…/review-summary` |
| `/recommend` | public | Request → ranked list with score breakdown; AI explanations replace the standard reasons when they arrive | `POST /api/recommendations`, `POST /api/recommendations/explain` |
| `/analytics` | public | Review analytics: sentiment shares, star distribution, aspects, domains, levels, languages; plus a Big Data section (Hive/Spark reports published to PostgreSQL: sentiment by subject, review length, top providers and skills, subject by difficulty) | `/api/analytics/overview`, `/api/analytics/bigdata` |
| `/login`, `/register` | public | Argon2-backed sign-in and registration with field errors from the password policy | `/api/auth/*` |
| `/dashboard` | signed in | Personal recommendations, saved courses, learning profile (level, interests), password change | `/api/me/*`, `/api/auth/change-password` |
| `/admin` | admin role | Service status, 7-day traffic, pipeline runs (stages, data-quality checks, dataset sources and licences), models and metrics, user management, audit log, reload ranking signals | `/api/admin/*` |

## How the AI output is shown

- **Ranking comes first.** `/recommend` renders the ranked results as soon as the recommender answers (about 10–70 ms). Only then does it call `/explain`. Each item starts with the deterministic reasons. When validated LLM text arrives, it replaces them per item.
- **Every explanation is labelled.** "AI-written" means the text passed the grounding validator. "Standard" means the template text, either because the validator rejected the item or because the model is unavailable. While the model is working the page shows "Writing AI explanations…". If the call fails, the page says so and keeps the standard reasons.
- **Review summaries are opt-in.** The model runs only when the user presses the button, and every strength or concern is shown with the review excerpts it cites.

## Security notes

- **Server-side enforcement.** Route guards (`RequireAuth`) only improve navigation. Every protected endpoint is enforced by the API, which returns 401 or 403.
- **Cookies and CSRF.**
  - Requests use `credentials: "same-origin"`.
  - Unsafe methods send `X-CSRF-Token`, read from the `csrf_token` cookie, or fetched from `/api/auth/csrf` when the cookie is missing.
  - The app never handles the session token, which lives in an HttpOnly cookie.
- **No raw HTML.** All dataset and model text (reviews, descriptions, LLM output) is rendered as React text. The app has no `dangerouslySetInnerHTML`. A test checks that review markup and script content stay inert.
- **Safe outbound links.**
  - Course links pass `safeCourseUrl()`, which allows only `https://www.coursera.org/learn/…`. Any other URL, including `javascript:` URLs, is not rendered as a link.
  - Post-login redirects (`?next=`) accept same-site paths only. `//host`, `/\host` and control characters are rejected.
- **Safe errors.** Error messages come from a fixed list or from the API's `detail` string. Validation errors never echo the submitted input.
- **Confirmed admin actions.** Admin user changes ask for confirmation. Administrators cannot change their own role or status; the API enforces this and returns 409.

## Charts

Charts follow the project's data-viz rules:

- **Bars:** horizontal bars at most 24 px tall, with a 4 px rounded data end and a square baseline. The value sits at the tip.
- **Shares:** sentiment shares use a tall segmented bar with a 2 px surface gap between segments.
- **Interaction:** every mark has a hover or focus tooltip.
- **Legends and tables:** every chart with two or more series has a legend, and every chart has a "Show table" view.
- **Text colour:** text uses text colours, never series colours.

The palette is blue for positive, neutral grey and red for negative, chosen as a diverging scale with a grey midpoint. It passed the palette validator's CVD separation check (ΔE 19.2 light, 12.6 dark). Dark mode uses its own selected steps rather than an automatic flip. In forced-colours mode, bars get outlines and the neutral segment gets a hatched texture.

## Design system and motion

The interface is dark and data-forward (`src/styles.css`). Each colour has one role:

| Colour | Role |
|---|---|
| Blue `#3d7bff` | Anything you can click: buttons, links, focus |
| Green `#2fd37a` | Good outcomes and higher values: success, higher ratings |
| Red `#ff5a5f` | Problems and attention: errors, destructive actions |
| Amber `#f5b83d` | Neutral or caution: warnings, star icons |

Chart colours are separate and unchanged: the validated blue / grey / red sentiment palette, which keeps its CVD separation.

- **Type:** Space Grotesk (headings), Geist (body) and Geist Mono (labels and numbers), all self-hosted through `@fontsource-variable`, so no request goes to a font CDN and the same-origin CSP holds.
- **3D course galaxy** (`src/components/Galaxy.tsx`, three.js):
  - every point is one real course, clustered by subject;
  - cluster size is the real course count, and colour runs from blue to green with the subject's average rating;
  - only the positions are a seeded layout.

  It is loaded lazily, so three.js stays out of the main bundle. It pauses off screen and in hidden tabs, has a Pause control (WCAG 2.2.2), and renders one still frame under `prefers-reduced-motion`. Without WebGL it shows a text fallback.
- **Page transitions:** React's `<ViewTransition>` (from the installed `vercel-react-view-transitions` skill).
  - Routes cross-fade and rise.
  - The navigation underline slides between links as a shared element.
  - A course title morphs from its card into the detail heading when the detail data is already cached.
  - The header is pinned out of the transition.
- **Micro-interactions** (`src/motion.tsx`):
  - sections fade up once as they scroll into view, but content already on screen is never hidden;
  - cards tilt up to 5° under a fine pointer, with a light that follows the cursor;
  - landing stats count up while screen readers get the final value.

  All of it animates only `transform` and `opacity`.
- **Accessibility:** `prefers-reduced-motion` disables every animation, tilt and transition. Focus rings are visible everywhere, and placeholders and loading text end with "…" (checked against the installed `web-design-guidelines` skill).

## Tests

`npm test` runs 29 tests:

| File | What it covers |
|---|---|
| `client.test.ts` | CSRF header only on unsafe methods, fetching a CSRF token when the cookie is missing, 422 field errors, 429 with `Retry-After`, network errors, query strings, `safeCourseUrl` and `safeNext` allow and deny cases |
| `guards.test.tsx` | Signed-out redirect with `next`; learners blocked from `/admin` with no admin API calls; admin overview rendering; 404 page |
| `pages.test.tsx` | Recommend page: results before explanations, per-item AI/Standard badges, the explain request body, fallback when the explain call fails. Course page: review HTML rendered inert, non-Coursera links dropped |

A manual end-to-end run through the Vite proxy, against the real API, PostgreSQL and Ollama, covered:

- register, session, profile update, save course, saved list and personal recommendations;
- 403 for a learner on `/api/admin`, 422 for a weak new password, 403 for a request without a CSRF token, and 401 after logout;
- recommendations plus a live Qwen explanation. The validator rejected one item for `contradicts_level_relation`, and that item fell back to the template.
