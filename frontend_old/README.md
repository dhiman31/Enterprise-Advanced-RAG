# Atlas — Enterprise RAG Frontend

A small React frontend for the existing FastAPI multi-tenant Enterprise RAG backend. It uses JavaScript (not TypeScript), Vite, and a local development proxy. There is no Docker requirement.

## Features

- Create a tenant and its first administrator, or sign in.
- Restore a saved login token and validate it with `/api/v1/auth/me`.
- Upload PDF, DOCX, TXT and Markdown files.
- Select the roles allowed to retrieve each uploaded document.
- View documents available to the signed-in user's role; tenant admins can delete documents.
- Ask grounded questions, browse prior conversations, and inspect answer sources.
- Test retrieval independently from LLM generation and inspect retrieved text and scores.
- Show API connectivity and useful backend error messages.

## Requirements

- Node.js 20 or newer (Node.js 22 recommended).
- The FastAPI backend running locally at `http://127.0.0.1:8000`.
- A configured `GROQ_API_KEY` in the backend `.env` for generated answers. The API key must stay on the backend; it is not used by this frontend.

## Run on Windows PowerShell

Open two PowerShell terminals.

### Terminal 1 — backend

Change to the backend folder (the folder containing its `pyproject.toml`):

```powershell
uv sync --group dev
uv run python -m uvicorn app.main:app --reload
```

The backend should be available at `http://127.0.0.1:8000`.

### Terminal 2 — frontend

Extract this frontend folder alongside your backend folder, open PowerShell inside `enterprise-rag-frontend`, and run:

```powershell
npm install
npm run dev
```

Open the URL printed by Vite, normally `http://127.0.0.1:5173`.

The Vite server proxies `/api/*` and `/health` to `http://127.0.0.1:8000`. This keeps local development same-origin and avoids requiring a CORS change in FastAPI.

## Configure a different backend address

Create a `.env` file in the frontend folder (copy `.env.example`) and change:

```env
VITE_PROXY_TARGET=http://127.0.0.1:8000
```

Restart Vite after changing environment variables.

For a separately hosted frontend, set `VITE_API_BASE_URL` to the backend origin and configure CORS on FastAPI to allow that frontend origin. Do not expose `GROQ_API_KEY` in any `VITE_*` variable.

## First-time use

1. Choose **New workspace** on the sign-in screen.
2. Keep or change the suggested tenant name (`BluePeak Logistics`) and slug (`bluepeak-logistics`).
3. Enter the administrator's name, email and a password of at least 10 characters.
4. The frontend creates the tenant via `POST /api/v1/auth/register-tenant` and signs in via `POST /api/v1/auth/login`.
5. Upload documents from **Documents**. The default access selection is `admin` only; deliberately add other roles if they should read the document.
6. Test a query in **Retrieval lab**. Once relevant passages appear, use **Ask Atlas** to ask the LLM.

A tenant slug and email must be unique. If registration reports a conflict, sign in with the existing administrator account instead.

## Backend contract used by this frontend

The frontend intentionally follows the current backend routes and field names:

| Purpose | Method and route |
|---|---|
| Health | `GET /health` |
| Create tenant/admin | `POST /api/v1/auth/register-tenant` |
| Login | `POST /api/v1/auth/login` |
| Current user | `GET /api/v1/auth/me` |
| Upload | `POST /api/v1/documents/upload` (`file`, repeated `allowed_roles` form fields) |
| List documents | `GET /api/v1/documents` |
| Delete document | `DELETE /api/v1/documents/{document_id}` |
| Retrieval-only test | `POST /api/v1/retrieval/search` (`query`, `top_k`) |
| Chat | `POST /api/v1/chat` (`message`, `conversation_id`, `top_k`) |
| Conversation list/detail | `GET /api/v1/chat/sessions`, `GET /api/v1/chat/sessions/{id}` |

The authenticated user's tenant and role are never sent as user-controlled request fields. The backend derives them from the bearer token.

## Notes

- The access token is stored in browser `localStorage` for this local development app. Sign out removes it. Do not treat this setup as a production authentication architecture without reviewing the browser threat model and deployment requirements.
- Upload size is capped at 10 MB because that is the current backend limit.
- The frontend does not validate whether a cited passage semantically supports every sentence. It displays the structured sources returned by the backend.
- Chat requests are synchronous; large uploads or long model responses can take a little time. The UI disables duplicate submissions while a request is running.
- This frontend does not alter the backend database, chunking, embedding model, Qdrant collection, or Groq configuration.
