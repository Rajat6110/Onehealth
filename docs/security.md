# Security notes

- **Secrets.** All secrets come from environment variables (`.env`, never committed). The JWT
  secret must be at least 32 characters; the development default and the `.env.example` placeholder are rejected when
  `ENVIRONMENT=production`.
  LLM keys are read only by the backend and are never sent to the browser.
- **Passwords.** bcrypt hashes. Demo accounts use `DEMO_PASSWORD`. In production no demo accounts are created
  unless it is set.
- **Access control.** Role-based permissions on every route and organisation scoping on every query.
- **Uploads.** Size limit (`MAX_UPLOAD_MB`), CSV/JSON only, column validation, rejection of
  patient-level identifier columns, and a preview step before anything is written.
- **Privacy.** Clinical data is aggregate only, and small counts are suppressed (`MIN_GROUP_SIZE`).
- **Audit.** State changes are written to `audit_logs`.
- **Rate limiting.** Requests per minute per client (`RATE_LIMIT_PER_MINUTE`).
- **Not done yet.** No refresh tokens or token revocation, no SSO, the rate limiter is in-process,
  and no external penetration test has been done.
