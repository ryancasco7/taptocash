# Security Notes

## Secret exposure response

If an application secret, webhook secret, database password, or provider credential is committed to Git, treat it as compromised:
1. Rotate it at the issuing service immediately.
2. Update deployment secrets and restart affected services.
3. Review authentication, webhook, payment, and administrative logs for suspicious activity.
4. Coordinate Git-history cleanup with all repository collaborators. Removing a file in a later commit does not remove earlier copies or forks.

Never paste production secrets into issues, pull requests, logs, or support messages.

## Production requirements

- Use unique, randomly generated `SECRET_KEY`, `TAP_SIGNING_SECRET`, and `WEBHOOK_SIGNING_SECRET` values of at least 32 characters.
- Use PostgreSQL and Redis in production; production startup rejects SQLite and missing secrets.
- Keep `.env` out of version control. Use `.env.example` only as a placeholder template.
- Configure `ProxyFix` only for the exact number of trusted reverse-proxy hops. The bundled Nginx configuration overwrites forwarding headers.
- Keep HTTPS enabled and secure session cookies on production deployments.

## Tap session threat model

The browser receives a tap-session secret so it can sign requests. A user controlling the browser can extract that secret and automate validly signed requests. HMAC therefore provides request integrity and replay resistance, not proof of human interaction. Server-side rate limits, per-session sequence validation, daily reward limits, anomaly detection, and manual payout controls remain necessary.

## Remaining deployment checks

The application still requires a production security review of payment-provider integrations, encryption and access controls for payout destination data, and end-to-end testing against the actual production PostgreSQL/Redis topology before handling real funds.
