# Security Policy

R.U.B.A.I is a personal assistant that can access sensitive data (emails, notes, microphone, webcam, API keys). Security is taken seriously.

## Supported versions

Only the latest published version (see [Releases](https://github.com/RubanTome/R.U.B.A.I/releases)) receives security fixes.

| Version           | Supported |
|-------------------|-----------|
| Latest release    | ✅        |
| Older versions    | ❌        |

## Reporting a vulnerability

**Do not open a public issue for a security vulnerability.**

Use GitHub's private vulnerability reporting:

1. Go to the repository's **Security** tab.
2. Click **Report a vulnerability**.
3. Describe the problem: affected component, steps to reproduce, potential impact and, if you have one, a suggested fix.

Direct link: https://github.com/RubanTome/R.U.B.A.I/security/advisories/new

You will get an acknowledgement within 7 days. Once the vulnerability is confirmed, a fix will be prepared and shipped in a new release, and you will be credited in the security advisory if you wish.

## Good practices for contributors

- Never commit secrets (API keys, OAuth tokens, `.env` files). If it happens, **revoke the key immediately**: deleting it in a later commit is not enough, it stays in the Git history.
- Audio recordings, webcam captures and personal data must never be added to the repository.
- Any new dependency must come from a trusted source and be actively maintained.
