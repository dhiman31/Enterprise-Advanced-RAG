# Atlas — Enterprise RAG Frontend

React 18 + Vite frontend for the multi-tenant FastAPI Enterprise RAG backend. This project does not require Docker.

## Requirements

- Node.js 20 or newer (Node.js 22 recommended).
- FastAPI backend reachable at `http://127.0.0.1:8000` for local development.

## Local development (Windows PowerShell)

Terminal 1 — backend:

```powershell
# Run from the backend directory
uv sync --group dev
uv run python -m uvicorn app.main:app --reload
```

Terminal 2 — frontend:

```powershell
# Run from the frontend directory
npm ci
Copy-Item .env.example .env
npm run dev
```

Open `http://127.0.0.1:5173`. The Vite development server proxies `/api/*` and `/health` to `VITE_PROXY_TARGET` (default `http://127.0.0.1:8000`).

## Production deployment — Cloudflare Pages

The frontend is a static site. Deploy it to Cloudflare Pages with:

- Framework preset: **Vite** (or none, with the same commands below).
- Build command: `npm run build`.
- Build output directory: `dist`.
- Root directory: `frontend` (if the repository contains both `frontend/` and `backend/`).
- Node version: `22` (set `NODE_VERSION=22` in Pages build environment variables if needed).

Set this build-time environment variable in **Cloudflare Pages → Settings → Environment variables** for both Production and Preview as appropriate:

```text
VITE_API_BASE_URL=https://YOUR-DEPLOYED-FASTAPI-BACKEND
```

Use the backend origin only: HTTPS, no trailing path, no `/api`, no credentials, no query string. Vite embeds `VITE_*` values into the browser bundle, so never put database passwords, JWT signing keys, R2 credentials, Groq keys, or other secrets in a `VITE_*` variable.

The production Vite build intentionally fails if `VITE_API_BASE_URL` is absent or invalid. This prevents accidentally publishing a frontend that sends requests to its own Pages domain instead of the API.

### Deploy without connecting GitHub

From the frontend folder, install and build:

```powershell
npm ci
$env:VITE_API_BASE_URL = "https://YOUR-DEPLOYED-FASTAPI-BACKEND"
npm run build
```

Install Wrangler if it is not already available, authenticate, then create/deploy the Pages project:

```powershell
npx wrangler login
npx wrangler pages project create atlas-frontend
npx wrangler pages deploy dist --project-name atlas-frontend
```

If the project already exists, omit `pages project create` and run only the deploy command. For repeatable production deploys, set `VITE_API_BASE_URL` in the build environment before every build; the Pages project environment variable is used for builds triggered by the connected build system, while a direct local Wrangler upload uses the local build output.

## Required backend CORS configuration

Because Cloudflare Pages and the API use different origins, FastAPI must allow the exact Pages origin. Configure the backend environment variable `CORS_ORIGINS` with comma-separated origins, for example:

```text
CORS_ORIGINS=https://atlas-frontend.pages.dev,https://app.yourdomain.com
```

For local development, the backend default should allow `http://127.0.0.1:5173` and `http://localhost:5173`. Do not use `*` for production. The frontend sends bearer tokens in the `Authorization` header; it does not use cross-site cookies.

After the first Pages deployment, add the actual `https://<project>.pages.dev` origin to the backend's `CORS_ORIGINS` setting and redeploy/restart the backend.

## API contract

The UI calls these existing backend routes:

| Purpose | Method and route |
|---|---|
| Health | `GET /health` |
| Create tenant/admin | `POST /api/v1/auth/register-tenant` |
| Login / current user | `POST /api/v1/auth/login`, `GET /api/v1/auth/me` |
| Upload / list / delete documents | `/api/v1/documents...` |
| Retrieval-only test | `POST /api/v1/retrieval/search` |
| Chat | `POST /api/v1/chat` |
| Conversation list/detail | `GET /api/v1/chat/sessions...` |

No WebSocket connection is currently used by this frontend; chat requests are regular HTTPS requests.

## Conversation history and browser cache

After authentication, the frontend loads the complete conversation index for the signed-in user and preloads every conversation's messages. It writes each conversation to **IndexedDB** (not `localStorage`, which has a small quota). The cache is partitioned by both `tenant_id` and `user_id`.

When the app is opened again, cached conversations are rendered immediately. The frontend then requests the user's session index and fetches message history only for conversations that are new or whose server `updated_at` value changed. Switching between conversations already in the cache is local and does not issue another history request.

The backend's session-list query returns all of the current user's conversations; it is no longer limited to the latest 50. The API still enforces both user and tenant ownership. On sign-out, the current account's browser cache is deleted to avoid leaving private conversation content on a shared device. If IndexedDB is unavailable or blocked, the app continues with in-memory state and can still fetch history from the API, but the cache will not persist across reloads.

## Security and production notes

- The frontend stores the bearer access token in browser `localStorage`. This is convenient for the current app, but JavaScript-accessible tokens are exposed if the page ever suffers an XSS vulnerability. Before a security-sensitive public launch, consider migrating authentication to Secure, HttpOnly, SameSite cookies with corresponding backend CSRF protection. Do not claim `localStorage` is equivalent to HttpOnly cookie storage.
- Restrict backend CORS to the exact frontend origins. CORS is not authentication and does not replace tenant/role authorization in the backend.
- Keep all backend secrets exclusively in the backend hosting environment.
- Tenant registration is currently exposed by the backend API. Before a public launch, add signup controls/rate limits or an invitation flow if unrestricted workspace creation is not intended.
- Upload size is currently capped at 10 MB by the backend.
- Original files are uploaded to R2 through the backend; the browser does not receive R2 credentials or direct bucket access.
- `public/_headers` adds baseline browser security headers. Review any future third-party scripts before introducing a restrictive Content-Security-Policy.

## Troubleshooting

- **CORS error:** Ensure `CORS_ORIGINS` contains the exact scheme + hostname of the Pages site (no path, no trailing slash), then restart/redeploy the backend.
- **API unavailable:** Confirm `VITE_API_BASE_URL` is the HTTPS backend origin and that `https://.../health` returns `{"status":"ok"}`.
- **Wrong API after editing variables:** Vite embeds environment variables at build time. Rebuild and redeploy after changing `VITE_API_BASE_URL`.
- **401:** The stored access token may have expired. Sign out and sign in again.
