# Changelog

## 0.1.0 — unreleased
- Publishing code moved from eggd_publish_html (DI-4174) into a shared package.
- New `sso_profile` login for publishing from Claude Code, with a GetCallerIdentity guard.
- Config schema v2: `auth` block, `max_bytes`.
- Intentional changes from eggd_publish_html: STS session-name fallback is `publish-html`;
  the `.html` name check runs even when the filename is not in the URL.
