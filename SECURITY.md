# Security

## Reporting a problem

Please report security problems privately, not in a public issue:

- Email: contact@leosforge.xyz (English or German)
- Or use GitHub's private vulnerability reporting for this repository, if it is enabled (Security tab > Report a vulnerability).

Say what you found, where, and how to reproduce it. I read every report and reply as soon as I can; this is a one-person portfolio project, so there is no guaranteed response time and no bug bounty.

## Scope

In scope: the website at sealanelog.leosforge.xyz (including its API paths and contact form) and the code in this repository.
Out of scope: attacks on Cloudflare or other third-party services, denial-of-service testing, social engineering, and findings that need physical access.

Please do not access, change or delete data that is not yours, and do not run automated scans that generate heavy traffic.

## What the repository does for security

- Secret scanning (GitHub push protection and a gitleaks workflow on every push and pull request).
- No credentials in the repository; configuration comes from environment variables (`.env.example` lists the names).
- Unit tests for the proxy worker, including that Cloudflare Access tokens and cookies never reach the browser.

Machine-readable contact: https://sealanelog.leosforge.xyz/.well-known/security.txt
