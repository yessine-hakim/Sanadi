# Sanadi frontend

Next.js 16 (App Router), React 19, TypeScript, Tailwind and shadcn/ui on Radix, managed with pnpm. It talks to two backends, Django and FastAPI, always through same-origin paths: the auth cookie is `httpOnly`, so a cross-site API origin does not work. System overview: [backend/ARCHITECTURE.md](../backend/ARCHITECTURE.md).

## Routing to the backends

- Backend path prefixes are listed once, in [lib/backend-routes.json](lib/backend-routes.json): `django` (`/api/auth`, `/api/v1`, `/admin`, `/media`) and `fastapi` (`/screening`, `/psychology`, `/clinic`, …).
- [next.config.mjs](next.config.mjs) turns that list into `beforeFiles` rewrites to `BACKEND_URL` (default `http://localhost:8000`) and `FASTAPI_URL` (default `http://localhost:8001`).
- [proxy.ts](proxy.ts) runs the `next-intl` locale middleware. Its `config.matcher` is a **static literal** that excludes every backend prefix, because Next truncates proxied bodies over 10 MB and uploads must never pass through `proxy()`. [proxy.test.ts](proxy.test.ts) fails when the matcher and the JSON disagree: change both together.

## API types

The types are generated, not hand-written. From the repository root, `make api-schema` writes [lib/api/schema/](lib/api/schema/) (`django.json`, `fastapi.json`) and then runs `pnpm gen:api-types`, which writes `lib/api/django.d.ts` and `lib/api/fastapi.d.ts`. All four files are committed, and CI fails if they are stale. [lib/api/client.ts](lib/api/client.ts) wraps `openapi-fetch` for both schemas; a non-OK response rejects with an `Error` whose message is the raw body.

A Django endpoint appears in the schema only when it is listed in `ALLOWED_OPERATIONS` in `backend/django_app/core/api_schema.py`.

## Loading data

- New screens read and poll through the TanStack Query hooks in [lib/queries/](lib/queries/) (documents, wellness, audit so far). Screens not yet migrated still use `useEffect` loaders in the `lib/*-api.ts` modules; do not add new ones.
- Query keys ([lib/queries/keys.ts](lib/queries/keys.ts)) always include the patient or resource id.
- Polling uses `pollWhile` from [lib/queries/polling.ts](lib/queries/polling.ts) as `refetchInterval`. It is safe to call inline, but every observer of one query must pass the same options, since they share that query's clock.
- Polling tests call `useFakeTimersAsClient()` from [lib/queries/test-env.ts](lib/queries/test-env.ts); without it TanStack thinks it runs on a server and never polls.

## Pages and i18n

Pages live under `app/[locale]/` (`dashboard/*`, `login`, `signup`). Locale routing is in [i18n/](i18n/), and strings are in [messages/](messages/) (`en`, `fr`, `ar`).

## Commands

```bash
pnpm install
pnpm dev
pnpm lint
pnpm test
pnpm exec tsc --noEmit
pnpm build
```

CI runs lint, tests, the type check and the build.
