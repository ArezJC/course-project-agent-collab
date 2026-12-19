# Frontend · DEV-010 foundation

The course workspace uses the real same-origin backend API. It contains login, logout, scope-filtered project listing, project detail, and eligible student project creation. Teacher and student course access is server-defined. Browser controls are never authorization. No model, external repository, diagram generation or adoption gate is enabled in this tranche.

## Local development

For Windows with MySQL in WSL Podman, use the [local stack guide](../docs/development/podman-wsl.md). Its launcher starts Vite and the API together. The instructions below cover standalone frontend development.

Use Node.js 24 and an isolated FastAPI backend with synthetic accounts. Use `npm ci` with the checked-in lockfile just as the web image does. For intentional dependency changes, update the manifest and regenerate the lock with `npm install --package-lock-only --omit-lockfile-registry-resolved --no-audit --no-fund`. This keeps package versions and integrity hashes without hardcoding a developer's registry.

An unresolved creation attempt retains its key for the same normalized draft during this page session, even after successfully creating a different draft. Only a confirmed success removes that draft's key. Refresh, sign-out and session expiration clear all keys. If an earlier result is unclear after reload, check the project list before creating again.

    cd frontend
    npm ci --no-audit --no-fund
    npm run test
    npm run build
    npm run dev

Vite development listens on loopback at port 5173 by default and forwards `/api` to `http://127.0.0.1:8000`. Set backend `APP_ORIGIN` to the exact browser origin shown by Vite. Configure `VITE_API_PROXY` when the internal API port is different. Serve `frontend/dist/` at the same origin as the backend `/api` in the review deployment. Standard deployment requires HTTPS and Secure cookies; do not weaken those settings to serve a public local demo.

For concurrent worktrees, prefer the [whole-stack local workflow](../docs/development/local-development.md). For standalone Vite with a separate local API, use a different Vite port in each worktree (`npm run dev -- --port 5174 --strictPort` is an example), and a matching `APP_ORIGIN` and `VITE_API_PROXY`; do not send a different Vite origin to an API launched with the Compose origin.

## Verification

- `npm run test` executes the isolated client protocol and idempotency tests with synthetic responses. This is not database, browser, or live backend integration evidence.
- `npm run build` type-checks Vue SFCs and builds into `frontend/dist/`. Run before calling it buildable.
- In a test browser, first confirm the default language is Simplified Chinese and theme light. Change theme/language while a project draft is still in the form; verify text survives, authored titles remain unchanged and preferences survive refresh. Test keyboard focus, error states and small-screen reflow in both themes.
- For the DEV-010 portion of TC-01 and TC-12.A, use only synthetic accounts. Confirm the server keeps another group's data out of list/detail, eligible students can create and become project leaders, and other accounts cannot create. Do not count placeholder screens or fake API data as pass.
