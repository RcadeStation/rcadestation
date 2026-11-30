# Security

RcadeStation is often reachable from the internet, so security reports are
very welcome.

## Reporting a vulnerability

Please **don't open a public issue**. Use GitHub's private
[security advisory](../../security/advisories/new) form for this repository
instead. Include what you found, how to reproduce it and the version
(Settings → Site shows it). You'll get a reply as soon as possible, and credit
in the release notes if you'd like.

## What's in scope

The server (`backend/`), the web app (`frontend/`), the Docker image and the
default configuration. Problems in EmulatorJS or a libretro core belong
upstream, but tell us if RcadeStation exposes them.

## Running it safely

- Keep sign-ups closed unless you mean to open them; create accounts for the
  people you know.
- Put it behind HTTPS (a reverse proxy or a tunnel) when it's on the internet.
- Give RcadeStation a read-only account for your SMB share: it stores that
  password so it can read your games.
- Keep the image up to date.
