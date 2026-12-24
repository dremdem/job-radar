# Usage

How to install, run and configure Job Radar day to day. The overview is in the [README](../README.md).

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```sh
uv sync                      # install deps into .venv
cp .env.example .env         # optional: override settings
uv run job-radar db upgrade  # create / migrate the SQLite database
uv run job-radar serve       # http://127.0.0.1:8000 — review queue
```

How the queue works (tabs, buttons, **Sync** button): [docs/queue.md](queue.md). Deep analysis of chosen vacancies with Claude: [docs/claude.md](claude.md). Which missing technologies would open the most vacancies: [docs/skills.md](skills.md). Auto-ignore rules (hybrid, already applied, …): [docs/settings.md](settings.md). Send LinkedIn pages you open to the queue with the bookmarklet: [docs/linkedin-capture.md](linkedin-capture.md).

The queue is empty until a source is imported. To look around first: `uv run job-radar demo`.

## Everyday commands: `./jr`

A small wrapper so you do not have to remember the commands below:

| Command | What it does |
|---|---|
| `./jr start` | Start the web UI in the background (log `data/server.log`) and open http://127.0.0.1:8000 |
| `./jr stop` / `./jr restart` | Stop / restart it |
| `./jr status` | Is it running, on which address |
| `./jr logs` | Follow the server log |
| `./jr sync` | Sync every source: Gmail, LinkedIn, Telegram, Himalayas, Hacker News, Remote OK, Jobicy, FDE Times, other boards, AI analysis (same as the **Sync** button) |
| `./jr auth` | One-time Gmail consent (read-only) |
| `./jr update` | `git pull`, install dependencies, restart the server |
| `./jr check` | `ruff` + `pytest` |
| `./jr autostart on` / `off` | Start Job Radar with the machine and restart it if it crashes (a systemd **user** service, no root) / turn that off |
| `./jr unit` | Print that service file without installing it |
| `./jr tailscale on` / `off` / `status` | One HTTPS address for home and away through `tailscale serve`, see [below](#one-address-tailscale) |
| `./jr help` | This list |

A second `./jr start` does not start a second server.

**Autostart.** `./jr autostart on` writes `~/.config/systemd/user/job-radar.service` and enables it. The service runs `uv run job-radar serve` in this folder on 127.0.0.1:8000, logs to `data/server.log` and uses the `PATH` of the shell you ran it from, so `claude` and `uv` are found. After that, `./jr start` / `stop` / `restart` / `status` go through `systemctl --user`. The service starts at boot without a login when *linger* is on for your user (`loginctl show-user $USER -p Linger`); otherwise it starts when you log in. Run `./jr autostart on` again after moving the folder or changing `PATH`.

## One address (Tailscale)

The server listens on `127.0.0.1:8000` only. To open it from a laptop or phone away from home **and** use the same address at home, put it behind [Tailscale](https://tailscale.com) on the machine that runs it:

```sh
./jr tailscale on     # tailscale serve --bg --https=443 http://127.0.0.1:8000
```

It prints the machine's HTTPS name, `https://<machine>.<tailnet>.ts.net`. Put it in `.env` and restart:

```sh
JOB_RADAR_PUBLIC_URL=https://<machine>.<tailnet>.ts.net
./jr restart
```

That address works on every device in your tailnet, the machine itself included, with a real certificate. `tailscale serve` is tailnet-only (it is not Funnel), so nothing is reachable from the internet. With `JOB_RADAR_PUBLIC_URL` set:
- the bookmarklets on **Capture** are built with it, whatever address you opened the page from, so one bookmarklet works at home and away (drag it to the bookmarks bar again once; Chrome sync carries it to your other devices);
- `./jr start` opens it, and `start` / `status` / `restart` print it.

`./jr tailscale status` shows what is served, `./jr tailscale off` stops it. If `tailscale serve` says access denied, allow your user once: `sudo tailscale set --operator=$USER`.

## CLI

| Command | What it does |
|---|---|
| `job-radar db upgrade` | Apply Alembic migrations to the configured database |
| `job-radar serve [--host] [--port] [--reload]` | Run the web UI (review queue) |
| `job-radar demo [--remove]` | Add five made-up vacancies (companies marked `(demo)`) with descriptions, score reasons and sample Claude analyses, without calling Claude; `--remove` deletes only them ([queue.md](queue.md#demo)) |
| `job-radar gmail auth` | One-time Gmail OAuth consent (read-only), see [docs/gmail.md](gmail.md) |
| `job-radar sync gmail [--query NAME] [--since DATE]` | The whole sync: read-only Gmail import, then every other source and analysis (see [docs/queue.md](queue.md#sync)) |
| `job-radar import linkedin` | Turn stored LinkedIn alert emails into opportunities, see [docs/linkedin-alerts.md](linkedin-alerts.md) |
| `job-radar import applications` | Past applications from mail, see [docs/applications.md](applications.md) |
| `job-radar import contacts` | Link mail to companies and label it, for company history in the queue |
| `job-radar import linkedin-search` | Opt-in: first 25 jobs of each new alert search from LinkedIn's public guest search, see [docs/linkedin-public-search.md](linkedin-public-search.md) |
| `job-radar import descriptions` | Descriptions for To review from public job pages: LinkedIn (opt-in, see [docs/linkedin-public-search.md](linkedin-public-search.md#descriptions-public-job-page)) and FDE Times ([docs/fdetimes.md](fdetimes.md#descriptions)) |
| `job-radar ats run` / `boards` / `candidates` / `confirm COMPANY PROVIDER SLUG` | Original postings of alert vacancies on employer ATS boards, see [docs/ats.md](ats.md#commands) |
| `job-radar sync telegram` | Vacancies from allowlisted Telegram channels via telegram-mcp, see [docs/telegram.md](telegram.md) |
| `job-radar sync himalayas` | Fresh worldwide Python vacancies from the Himalayas public API, see [docs/himalayas.md](himalayas.md) |
| `job-radar sync hackernews` | Remote Python posts from the monthly "Ask HN: Who is hiring?" thread, see [docs/hackernews.md](hackernews.md) |
| `job-radar sync remoteok` | Fresh Python vacancies from the Remote OK feed, see [docs/remoteok.md](remoteok.md) |
| `job-radar sync jobicy` | Fresh Python vacancies from the Jobicy API, see [docs/jobicy.md](jobicy.md) |
| `job-radar sync fdetimes` | Fresh Forward Deployed Engineer roles from the FDE Times job list, see [docs/fdetimes.md](fdetimes.md) |
| `job-radar sync remotive` | Remotive, Working Nomads and We Work Remotely in one step (also `workingnomads`, `weworkremotely`), see [docs/boards.md](boards.md) |
| `job-radar analytics build [--period DAY] [--rebuild]` | Store the analytics reports of finished periods: every missing one, or the period that contains `DAY`; `--rebuild` replaces a stored one ([analytics.md](analytics.md#by-hand)) |
| `job-radar skills backfill [--all]` | Store which skills of the dictionary every stored description names; `--all` reads every description again ([skills.md](skills.md#when-it-is-stored)) |
| `job-radar analyze` | Work mode and residence from descriptions with a local model (Ollama), see [docs/ai.md](ai.md) |
| `job-radar sync <other source>` | Placeholder until the source lands |

## Configuration

Settings come from environment variables with the `JOB_RADAR_` prefix, or from `.env` (see [.env.example](../.env.example)).

| Variable | Default | Meaning |
|---|---|---|
| `JOB_RADAR_DATABASE_URL` | `sqlite:///data/job_radar.db` | SQLAlchemy URL of the database |
| `JOB_RADAR_GMAIL_CLIENT_SECRET` | `secrets/gmail_client_secret.json` | OAuth Desktop client downloaded from Google Cloud |
| `JOB_RADAR_GMAIL_TOKEN` | `secrets/gmail_token.json` | Where the OAuth token is stored |
| `JOB_RADAR_TELEGRAM_MCP_COMMAND` | — | How to start the telegram-mcp server; Telegram is off without it ([docs/telegram.md](telegram.md)) |
| `JOB_RADAR_HIMALAYAS` | `true` | Read Himalayas on every sync ([docs/himalayas.md](himalayas.md)) |
| `JOB_RADAR_HACKERNEWS` | `true` | Read "Ask HN: Who is hiring?" on every sync ([docs/hackernews.md](hackernews.md)) |
| `JOB_RADAR_REMOTEOK` | `true` | Read Remote OK on every sync ([docs/remoteok.md](remoteok.md)) |
| `JOB_RADAR_JOBICY` | `true` | Read Jobicy on every sync ([docs/jobicy.md](jobicy.md)) |
| `JOB_RADAR_FDETIMES` | `true` | Read the FDE Times job list on every sync and its role pages in the Descriptions job ([docs/fdetimes.md](fdetimes.md)) |
| `JOB_RADAR_ATS` | `true` | Look up the original postings of LinkedIn alert vacancies on employer ATS boards on every sync; `JOB_RADAR_ATS_GUESS`, `JOB_RADAR_ATS_MAX_REQUESTS` ([docs/ats.md](ats.md#settings)) |
| `JOB_RADAR_FDETIMES_FIRST_RUN_DAYS` | `7` | How far back the first FDE Times run reads |
| `JOB_RADAR_FDETIMES_RELATED` | `false` | Also the related AI roles, not only FDE ones |
| `JOB_RADAR_FDETIMES_REGIONS` | — | Only these regions, e.g. `remote,apac` (`north-america`, `europe`, `apac`, `remote`, `other`); all by default |
| `JOB_RADAR_FDETIMES_MAX_DESCRIPTIONS` | `50` | FDE Times role pages per Descriptions run |
| `JOB_RADAR_BOARDS` | `true` | Read Remotive, Working Nomads and We Work Remotely on every sync, at most every 6 h ([docs/boards.md](boards.md)) |
| `JOB_RADAR_AI_ANALYSIS` | `false` | Analyze descriptions with the local model on every sync; off by default, Claude does the filtering ([docs/ai.md](ai.md)) |
| `JOB_RADAR_PROFILE` | `data/profile.yaml` | Your stack from the CV; vacancies requiring other technologies are marked ([docs/ai.md](ai.md#stack-vs-your-cv), example: `profile.example.yaml`) |
| `JOB_RADAR_HH_DIGESTS_SINCE` | — | Import hh.ru «Вакансии по подписке» digests received on or after this date ([docs/hh.md](hh.md#digests-вакансии-по-подписке-102)) |
| `JOB_RADAR_CV_PATH` | — | Your CV (Markdown): read by Claude's deep analysis ([docs/claude.md](claude.md)) and checked on the Profile page ([docs/cv.md](cv.md)) |
| `JOB_RADAR_CV_DIR` | — | A folder with several CVs, one Markdown file each; the default one is chosen on the Profile page ([docs/cv.md](cv.md#several-cvs)) |
| `JOB_RADAR_CLAUDE_COMMAND` | `claude` | Claude Code CLI used in print mode, on your subscription ([docs/claude.md](claude.md)) |
| `JOB_RADAR_LINKEDIN_PUBLIC_SEARCH` | `false` | Opt-in public LinkedIn search, with limits in [docs/linkedin-public-search.md](linkedin-public-search.md) |

## Layout

Modules and data flow: [architecture.md](architecture.md).

## Development

```sh
uv run ruff check . && uv run ruff format --check .
uv run pytest
```

The same checks run in CI ([.github/workflows/ci.yml](../.github/workflows/ci.yml)) on every PR. `main` is protected: the `checks` job must pass and the branch must be up to date with `main` before merging (`gh pr update-branch` if it is behind); there is no second run after the merge. Tests use fixtures only: no secrets, no Gmail, no real sleeps or network.

Tests run in parallel (`pytest-xdist`, `-n auto` in `pyproject.toml`); add `-n0` to debug a single test. Keep the CI job under a minute: GitHub bills every job rounded up to a whole minute.

Schema changes: edit `job_radar/models.py`, then `uv run alembic revision --autogenerate -m "..."` and review the generated file.
