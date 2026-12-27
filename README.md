# Kalam Pay Gateway

A public, multi-user UPI payment gateway website with automatic payment
verification. Original branding/design — an independent tool, **not affiliated
with FamPay, Google, NPCI or any bank**.

- Customers pay **directly to each user's own UPI ID** — the gateway never holds money.
- Automatic verification reads payment-notification emails in the user's own
  Gmail inbox (IMAP + Google App Password) and matches the exact unique
  payable amount. One payment can never verify two orders (UTR + email dedupe).
- Colourful premium liquid-crystal glass UI, with a lighter mobile mode
  (no heavy blur/animation on small/coarse screens).

## Features

- Public landing page, pricing (Free plan), FAQ, Terms, Privacy
- Register/login (terms + under-18 guardian-consent wording), hashed passwords,
  JWT auth, strict per-user data isolation, disable flag, password change,
  delete account + stored Gmail credential
- Dashboard: today/total orders, success amount/rate, pending, setup checklist,
  recent orders, create test order
- Wallet settings: UPI ID, payee name, Gmail + App Password (encrypted at rest,
  never returned/logged), IMAP test, auto-verify toggle, disconnect/delete
  credential, webhook URL + secret (show once/regenerate), order expiry
- API keys: shown once, stored hashed, masked list, revoke, `X-Api-Key`
  header only (never accepted in URL/query)
- `POST /api/create-order` → `order_id`, `amount`, unique `payable_amount`
  (small paise offset), `payment_url`, `qr_code_url`, `upi_intent`, `expires_at`;
  idempotency-key support; `GET /api/orders/{order_id}` status check
- Public payment page `/pay/{order_id}`: server-generated QR PNG, exact payable
  amount, countdown, live status polling, SUCCESS + redirect, EXPIRED state
- Gmail IMAP worker (separate entrypoint + embedded single-runner fallback in
  the web service via DB claim/heartbeat), conservative email parsing
  (ambiguous/no match = stays pending, never guesses), order expiry
- Signed webhooks (HMAC-SHA256) for `payment.success` / `payment.expired`,
  outbox table with retry/backoff, delivery log, test webhook button
- Orders page: search/filter/pagination/detail/CSV export
- API docs page with curl + signature-verification examples
- Super-admin (seeded from `ADMIN_EMAIL`/`ADMIN_PASSWORD`): users, disable/enable,
  platform stats, recent orders — admin can never see Gmail passwords or full API keys
- Security: secure headers, configurable CORS, input validation, ORM queries,
  rate limiting (auth/create-order/public status), audit log, secrets via env only

## Architecture

```
frontend/   React + TypeScript + Tailwind (Vite) — landing, auth, dashboard,
            orders, settings, API keys, webhooks, docs, admin, /pay page
backend/
  app.py    FastAPI app: auth, settings, API keys, orders, payment page data,
            Gmail parser/matching, webhooks, admin, worker cycle, static hosting
  worker.py Background worker entrypoint (same code, claim/heartbeat)
tests/      pytest backend test suite
Dockerfile  Builds frontend, serves it from FastAPI
render.yaml Render Blueprint: web service + worker + PostgreSQL
```

Database: SQLite locally, PostgreSQL in production via `DATABASE_URL`.

## Run locally

```bash
# Backend
cd backend
python3 -m venv ../.venv && ../.venv/bin/pip install -r requirements.txt
SECRET_KEY=dev-secret ADMIN_EMAIL=you@example.com ADMIN_PASSWORD=change-me \
  ../.venv/bin/uvicorn app:app --reload --port 8000

# Frontend (separate terminal, for development)
cd frontend && npm install && npm run dev
# …or production build served by FastAPI:
npm run build   # then open http://localhost:8000
```

Optional separate worker locally: `cd backend && python worker.py`
(the web service already runs an embedded fallback poller; the DB claim
ensures only one of them polls at a time).

## Deploy on Render (Blueprint)

1. Push this folder to a **new** GitHub repository (do not reuse the Telegram
   bot repo). Never commit `.env` or real secrets.
2. Render Dashboard → **New → Blueprint** → select the repository.
   `render.yaml` creates:
   - `kalam-pay-gateway` (web, Docker, free plan)
   - `kalam-pay-worker` (worker, Docker, starter plan)
   - `kalam-pay-db` (PostgreSQL)
   `SECRET_KEY` is generated on the web service and shared to the worker;
   `DATABASE_URL` comes from the database. **Both services must share the
   same `SECRET_KEY` and `DATABASE_URL`** — the blueprint wires this for you.
3. When prompted, set:
   - `PUBLIC_BASE_URL` = your web URL, e.g. `https://kalam-pay-gateway.onrender.com`
     (set it on **both** web and worker; update it if you add a custom domain)
   - `ADMIN_EMAIL` / `ADMIN_PASSWORD` = your super-admin login (web service)
4. Deploy. Open the web URL, register your account, and log in as admin with
   `ADMIN_EMAIL` to check the Admin page.
5. **24/7 note:** free web services sleep when idle, so Gmail verification
   pauses while asleep. For real use, keep the worker on an always-on plan
   (starter or above) or upgrade the web service. The embedded fallback means
   a single always-on web service also works without the worker.

## User setup (each registered user)

1. Register and login.
2. **Settings →** enter UPI ID + payee name.
3. In Gmail: Settings → Forwarding and POP/IMAP → **Enable IMAP**.
   In Google Account → Security → 2-Step Verification → **App passwords**,
   create an App Password. Paste the Gmail address + App Password into
   **Settings** on the deployed dashboard only (never share it in chat),
   enable auto-verification, Save, then **Test Gmail Connection**.
4. **API Keys →** generate a key and copy it (shown once).
5. Optional: set a webhook URL in Settings and copy the webhook secret.
6. **Dashboard → Create Test Order** with a small amount (e.g. ₹10), pay the
   exact payable amount (₹10.01) from another UPI app, and confirm the page
   turns SUCCESS automatically.

## API reference

Create order:

```bash
curl -X POST https://your-domain.com/api/create-order \
  -H "X-Api-Key: YOUR_API_KEY" -H "Content-Type: application/json" \
  -H "Idempotency-Key: my-unique-ref-123" \
  -d '{"amount":100,"customer_name":"Ravi","customer_email":"ravi@example.com",
       "redirect_url":"https://your-site.com/thanks",
       "webhook_url":"https://your-site.com/webhook","reference":"ORDER-123"}'
```

Response: `success`, `order_id`, `amount`, `payable_amount`, `status` (PENDING),
`payment_url`, `qr_code_url`, `upi_intent`, `expires_at`. Redirect the customer
to `payment_url`.

Check status: `GET /api/orders/{order_id}` with `X-Api-Key` header.
Statuses: `PENDING`, `SUCCESS`, `EXPIRED`, `FAILED`.

Webhook (on success/expire): POST JSON with headers `X-KalamPay-Event`,
`X-KalamPay-Timestamp`, `X-KalamPay-Signature: sha256=<HMAC-SHA256 of raw body
using your webhook secret>`. Verify the signature and re-check order status on
your server before delivering goods. Retries: up to 5 attempts with backoff.

## Security & privacy notes

- Gmail App Passwords and webhook secrets are encrypted with a key derived
  from `SECRET_KEY`; API keys/passwords are stored hashed. Plaintext secrets
  are never returned by the API or logged. **If you change `SECRET_KEY`,
  stored Gmail credentials can no longer be decrypted** — users must reconnect.
- Keep `SECRET_KEY`, `ADMIN_PASSWORD` and `DATABASE_URL` only in Render
  Environment settings. Restrict `CORS_ORIGINS` to your domain in production.
- Rate limits are in-memory per instance; use a reverse proxy/WAF for stricter limits.

## Known limits

- Email-based verification is **not** a bank/UPI settlement guarantee. It
  depends on credit-notification emails arriving and containing the amount.
  Ambiguous emails never auto-verify. Always live-test with a small amount,
  and verify important payments in your UPI/bank app.
- Payable amount = amount + a few paise (unique per pending order). Customers
  must pay the exact payable amount shown on the QR page.
- The worker/hosting must stay awake 24/7 for timely verification.
- No refunds, settlements, or dispute handling — money moves directly
  between customer and the user's UPI account.

## Tests

```bash
.venv/bin/pip install -r backend/requirements.txt pytest httpx
.venv/bin/python -m pytest tests -q
cd frontend && npm install && npm run build
```
