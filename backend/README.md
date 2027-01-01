# Enterprise RAG Chatbot — Local Backend

A simple local-first, multi-tenant RAG backend. Each user belongs to exactly one tenant. Documents are scoped to a tenant and one or more allowed roles.

## Setup

```powershell
uv sync
```

Set a local JWT signing secret in PowerShell before starting the API:

```powershell
$env:JWT_SECRET_KEY = "replace-this-with-a-long-random-secret"
uv run python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000/docs`.

## First-time usage

1. Call `POST /api/v1/auth/register-tenant` to create a tenant and its first administrator.
2. Call `POST /api/v1/auth/login` and copy the returned access token.
3. Click **Authorize** in Swagger and enter `Bearer <access_token>`.
4. As the tenant admin, create users with `POST /api/v1/admin/users`.
5. Upload documents with `POST /api/v1/documents/upload`. Supply the file and one or more repeated `allowed_roles` form fields.
6. Document listing, details, chunks, parent chunks and vector counts are scoped to the authenticated user's tenant and role.

## Security rules

- A user has one `tenant_id` column, so they belong to one tenant only.
- Email addresses are globally unique, so one account cannot be registered into multiple tenants.
- Tenant identity is taken from the verified access token and reloaded from SQLite. It is never accepted from document upload input.
- Every document and chunk stores `tenant_id`, `tenant_name` and `allowed_roles`.
- Every Qdrant point stores the same tenant and role metadata.
- Qdrant dense search always filters by `tenant_id`; non-admin roles also filter by `allowed_roles`.
- SQL document, chunk and parent lookups apply tenant and role filters too.
- Tenant admins can manage all documents inside their own tenant. They cannot access another tenant.
- Existing pre-multitenant documents are assigned to a `Legacy Local Tenant` and marked admin-only in SQLite. Old Qdrant points do not have tenant payloads and therefore will not match the new mandatory filters. Re-upload those documents into the intended tenant to index them safely.

## Storage

- SQLite: `storage/enterprise_rag.db`
- Uploaded files: `storage/uploads/`
- Qdrant local data: `storage/qdrant/`

Do not commit the database, uploaded documents, Qdrant data or JWT secrets.

## Tests

```powershell
uv run pytest -q
```

The Qdrant integration tests use a temporary local Qdrant directory. They require `qdrant-client`, installed by `uv sync`.

## Current scope

Implemented: tenant registration, login, tenant-scoped user creation, role-protected document upload, parsing, chunking, embeddings, SQLite persistence, Qdrant metadata and tenant/role-filtered dense-search helper.

Not yet implemented: refresh tokens, password reset, invitation flow, audit UI, tenant billing, production deployment, and a public chat/search endpoint.
