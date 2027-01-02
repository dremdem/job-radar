# CLAUDE.md

Job Radar: local-first assistant for reviewing job opportunities. Plan and scope live in this repository's issues.

## Workflow (every change)

1. **Issue first.** Every change starts from a GitHub issue. If none exists, create one with goal, scope and "done" criteria.
   - **This repository is public.** Its issues, PRs and commit messages describe the product only. The owner's job search (companies and vacancies applied to, CV, rejections, interview prep, numbers of applications) goes to the private `dremdem/job-radar-private`, never here. Code changes are made only here; the private repository has no code.
2. **Branch.** Branch off fresh `main`, named `<type>/<short-slug>` (`feat/`, `fix/`, `docs/`, `chore/`, `refactor/`, `test/`). Never commit directly to `main`.
3. **PR.** Open a PR that references the issue (`Closes #N`). Merge only when CI is green; squash-merge, delete the branch.
4. Keep PRs small and focused on one issue. Unrelated findings go into new issues, not into the current PR.

## Documentation first, test first

- **Docs first:** before writing code, update the docs that describe the behaviour (README, docstrings, issue description, ADR-style notes if a decision is non-obvious).
- **Test first:** write a failing test that captures the expected behaviour, then implement until it passes. Bug fixes start with a test that reproduces the bug.
- A PR is done when docs, tests and code agree, and `ruff` + `pytest` are green.

## Engineering practices

- Python 3.12+, `uv` for env and deps, `ruff` for lint/format, `pytest` for tests.
- Type hints everywhere; prefer simple functions and explicit data models over clever abstractions.
- No new infrastructure (PostgreSQL, Redis, Celery, Docker) until an issue explicitly calls for it.
- Commit messages: imperative mood, short subject, body explains *why*.

## Where code goes

The packages of `job_radar` are ordered; a module imports only from lines below its own (names on one line do not import each other, imports inside functions count). `tests/test_layers.py` checks it in CI. Details: [docs/architecture.md](docs/architecture.md#layers).

```
web  cli
jobs  demo
analytics
sources
ai  history
review
scoring
profile
dedup
models  db  config  mail
```

- `web/`: the UI. `app.py` wires, `routes/` has one router per feature, `context.py` builds what templates show, `templating.py` the Jinja environment, `deps.py` the route dependencies, `charts.py` the geometry of the SVG charts. `cli.py` is the other entry point.
- `jobs/`: background work: `pipeline.py` (every sync step), `sync_job.py`, `description_job.py`. `demo.py` fills a demo database.
- `analytics/`: reports per period: `periods.py`, `reports.py` (the sections and the stored reports), one module per section. It only reads what the layers below stored.
- `sources/`: everything that brings vacancies and mail in: `gmail/`, `linkedin/`, `hh/`, `telegram/`, `boards/`, `manual.py`; shared `titles.py` and `http.py`. A new source goes here.
- `ai/`: `local/` (Ollama), `claude/` (Claude Code), `skills.py`, `dictation.py` (the client of the speech-to-text service).
- `history/`: what happened with a company: applications, rejections, contacts.
- `review/`: the queue: auto-ignore, applied duplicates, notes, suggestions.
- `scoring/`: checks that need no model and no decision: `rules.py`, `description.py`, `language.py`, `findings.py` (reads stored model answers).
- `profile/`: who the user is: `home.py`, `stack.py`.
- Root: `dedup.py`, `models.py`, `db.py`, `config.py`, `mail.py` (the port Gmail implements), `migrations/`.

## Code style

- **Import modules, not names.** No `from x import y`: write `import x` or `import a.b as alias` and reach members through the module (`models.Opportunity`, `dt.datetime.now(dt.UTC)`). This holds for project, stdlib and third-party code. Relative imports become absolute (`import job_radar.models as models`). Use the same alias for a module everywhere: `datetime as dt`, `typing as t`, `collections.abc as cabc`, `sqlalchemy as sa`, `sqlalchemy.orm as sa_orm`, top-level project modules by their name (`import job_radar.models as models`), modules of subpackages as `<nearest package>_<module>` (`import job_radar.sources.gmail.client as gmail_client`, `import job_radar.scoring.rules as scoring_rules`). Other dotted third-party modules: `<parent>_<module>` (`sqlalchemy.exc as sa_exc`, `email.utils as email_utils`); Alembic's `alembic.op as op` and `alembic.context as context`. When a project alias clashes with a local name, prefix it with `jr_` (`import job_radar.sources.gmail.auth as jr_gmail_auth` where a command function is called `gmail_auth`, `import job_radar.ai.claude.runner as jr_claude_runner`); rename a one-letter local (`t`) rather than the module alias. `from __future__ import ...` is the only exception.
- **Detailed module docstrings.** Every module starts with a docstring that says what the module is for, its main classes/functions and how it fits into the app, and only then links to `docs/`. It ends with a ready-to-copy import line:

  ```python
  """...

  Usage:
      import job_radar.models as models
  """
  ```

  The `Usage:` line is for modules of the `job_radar` package. Test modules say what they test; migrations keep Alembic's header.
- **Every class has a docstring** that says what it represents and when it is used.
- **Comments go on their own line** above the code they explain, never at the end of a code line. Tool directives (`# noqa`, `# type: ignore`, `# fmt: skip`, `# nosec`) stay at the end of the line, because the tools read them there.
- **Checked in CI:** ruff `D100`/`D101`/`D104`/`D106` for docstrings, `tests/test_code_style.py` for imports, trailing comments and the `Usage:` line.

## Project rules

- **Human in the loop.** No auto-apply, no automatic messages to recruiters or companies.
- **LinkedIn access.** Never automate LinkedIn with the user's account: no login, no cookies, no Easy Apply, no browser automation beyond the one case below. LinkedIn data comes from alert emails. Original postings are looked up via official public ATS APIs (#2). Reading LinkedIn's public (guest) job search without login — plain HTTP, no cookies, no browser profile, first 25 results per search taken from the user's alert emails, and the public page of vacancies already in To review to read their description — is allowed only behind an opt-in flag, off by default, rate-limited, stopping on any authwall/429/999. A bookmarklet may read a LinkedIn or hh.ru page the user opened and scrolled themselves, only when the user clicks it, and hand it to the local app; it never navigates, clicks, scrolls or sends requests to LinkedIn or hh.ru. The one browser exception ([ADR 0001](docs/adr/0001-chrome-description-fill.md); hh.ru: [ADR 0002](docs/adr/0002-chrome-fill-hh.md)): the **Chrome fill** may drive the user's own Chrome through Playwright MCP `--extension`, in a tab of its own, only to open the pages of LinkedIn and hh.ru vacancies already in To review without a description, expand "show more" in a LinkedIn description and read the page with the bookmarklet's own reader — opt-in flag, off by default, started by the user's button, human pace with random pauses, stopping at once on authwall/login/checkpoint/captcha/any verification page, on 403/429/999, and when the tab is not the expected vacancy. A page saying that this one vacancy is not available (hh.ru's "Вам недоступна эта вакансия", a 404/410 on a vacancy page) is not a block: the vacancy is marked and the run goes on. It never logs in, reads or sets cookies, sends requests to LinkedIn or hh.ru outside the browser, uses Easy Apply, or acts for the user (apply, respond, message, like, follow, save, connect). Apart from the Chrome fill, hh.ru is never fetched automatically (its API is closed to job seekers).
- **Gmail is read-only.** Never send, delete or modify mail.
- **Telegram is read-only.** Read only through the existing telegram-mcp server (no own client or login), only its `read_messages` tool; never send, mark read, join or change anything.
- **Don't invent facts.** Scores, summaries and company history must be based on stored data; say "unknown" instead of guessing.
- **Secrets** live only in `.env` or `secrets/` (both git-ignored). Never commit tokens, credentials or personal data (`*.db`, exported mail), and never put them in issues, PRs or commit messages. Test fixtures from real mail go through `tests/fixtures/sanitize.py`.
