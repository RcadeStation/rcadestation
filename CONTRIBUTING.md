# Contributing to RcadeStation

Thanks for helping! Bug reports, game compatibility notes, translations of
system info, themes and code are all welcome.

## Ground rules

- **No ROMs, BIOS files or copyrighted artwork** in issues, pull requests or the
  repository. Never link to where they can be downloaded.
- **Hardcore-safe by design.** RcadeStation must not be able to change game
  memory: no cheats, memory editors, code patching or save-state loading in
  RetroAchievements hardcore mode. Pull requests that add such a path won't be
  merged.
- Keep it self-hosted and private: no telemetry, no third-party trackers, no
  accounts with outside services required.

## Reporting a bug

Use the issue templates. For a game that doesn't work, include the system, the
game's file name (not the file), your browser and whether the system has the
★ Certified badge.

Reports and ideas (here or in the Discord's #bug-reports and #feature-ideas)
are reviewed once a week. Fixes and accepted ideas ship in the Saturday release;
see *Release schedule* in the README.

## Development setup

See *Development* in the README. In short: the backend is FastAPI
(`backend/app`), the frontend is Svelte 5 (`frontend/src`), games run in
EmulatorJS. `docker compose up -d --build` runs everything.

## Rollback-ready cores

Multiplayer on ★ systems needs cores whose save states capture *everything*
and whose runs are deterministic. `cores/build.sh` builds a core for
EmulatorJS with RcadeStation's netplay patch (`cores/apply_patch.py`) and any
core-specific fixes (`cores/patches/<core>.py`). A core is certified only
after a two-player test shows both machines identical, frame by frame, across
rollbacks. If you take on a core, describe how you tested it.

## Pull requests

- One topic per pull request, with a short description of what and why.
- Match the existing style; write user-facing text in plain language.
- `npm run build` (frontend) and importing `app.main` (backend) must work; CI
  checks both.

By contributing you agree your work is licensed under the GPL-3.0.
