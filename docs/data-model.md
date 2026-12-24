# Data model

Minimal schema for step 1. Tables grow only when a source or feature needs them.

```mermaid
erDiagram
    Company ||--o{ Opportunity : has
    Opportunity ||--o{ SourceRecord : "seen in"
    SourceRecord ||--o{ JobSnapshot : "text at a time"
    Company ||--o{ Application : "applied to"
    Opportunity |o--o{ Application : "optional"
    Company ||--o{ Rejection : "said no"
    Opportunity |o--o{ Rejection : "optional"
    EmailMessage |o--o| Application : "came from (optional)"
    EmailMessage |o--o| Rejection : "came from (optional)"
    Company |o--o{ EmailMessage : "linked (optional)"
```

## Company

One real employer. `normalized_name` is unique and used for dedup.

| Column | Notes |
|---|---|
| `name` | Display name as first seen |
| `normalized_name` | Lowercase, punctuation and legal suffixes (`Inc`, `Ltd`, `LLC`, `GmbH`, …) removed. Unique |
| `aliases` | JSON list of other normalized names that resolve to this company |
| `domains` | JSON list of email / web domains |

## Opportunity

One vacancy, independent of where it was seen.

| Column | Notes |
|---|---|
| `title`, `company_id` | |
| `state` | `new` → `interested` / `ignore` / `applied`, changed by the user; `auto_ignore` set only by the rules in [settings.md](settings.md) |
| `auto_ignore_reason` | Why a rule auto-ignored it; cleared when you change the state |
| `unavailable_at` | When the Chrome fill found the site says this vacancy is not available; null otherwise |
| `not_accepting_at` | When a LinkedIn page said this vacancy is not accepting applications; null otherwise |
| `score` | Nullable float, 0–10; rule-based for now. Intrinsic (title/location) score; the rejection penalty is applied at display time, see [Rejection](#rejection) |
| `score_reasons` | JSON list of `{"sign": "+" or "-", "text": ...}` explaining the score |
| `location`, `salary` | As shown by the source, free text |
| `easy_apply` | Nullable bool: LinkedIn Easy Apply; unknown (null) for public search |
| `cv_variant` | The CV you chose for this vacancy, by the name of the variant; null: the suggested one ([cv.md](cv.md#the-cv-of-a-vacancy)) |
| `cv_sent`, `cv_sent_version` | The CV that went out with the application: the variant in effect when you marked the vacancy applied and the version of its file; null: unknown; the version is null after a correction by hand ([cv.md](cv.md#what-went-out-with-an-application)) |
| `created_at`, `updated_at` | UTC |

## SourceRecord

One sighting of an opportunity in a source. Unique on `(source_type, external_id)`, so re-running an import never creates duplicates.

| Column | Notes |
|---|---|
| `source_type` | `linkedin_alert`, `linkedin_search` (public guest search, [linkedin-public-search.md](linkedin-public-search.md)), `linkedin_capture` (pages sent by the bookmarklet, [linkedin-capture.md](linkedin-capture.md)), `linkedin_link` (a LinkedIn job id seen as the original link of a vacancy from another source, e.g. a Telegram digest), `gmail`, `hh` (`external_id` = the hh.ru vacancy id, [hh.md](hh.md)), `himalayas` (`external_id` = the job page URL, [himalayas.md](himalayas.md)), `hackernews` (`external_id` = the "Who is hiring?" comment id, [hackernews.md](hackernews.md)), `remoteok` (`external_id` = the Remote OK job id, [remoteok.md](remoteok.md)), `jobicy` (`external_id` = the Jobicy job id, [jobicy.md](jobicy.md)), `fdetimes` (`external_id` = the FDE Times role slug, [fdetimes.md](fdetimes.md)), `remotive`, `workingnomads` (`external_id` = the board's job id), `weworkremotely` (`external_id` = the job page URL, all three in [boards.md](boards.md)), `telegram` (`external_id` = `<chat>:<message id>`, or `telegraph:<page>` for a digest vacancy), `greenhouse`, `lever`, `ashby`, `workable` (the original posting on the employer's ATS board, `external_id` = `<board slug>:<job id>`, [ats.md](ats.md)). A LinkedIn job id is one opportunity whichever LinkedIn source saw it |
| `external_id` | Stable id inside the source (e.g. LinkedIn job id) |
| `url` | Canonical URL, tracking parameters stripped |
| `opportunity_id` | |

## JobSnapshot

Raw text of a vacancy at a point in time. Unique on `(source_record_id, content_hash)`: the same text is stored once, a changed text becomes a new snapshot.

| Column | Notes |
|---|---|
| `raw_text` | |
| `content_hash` | SHA-256 of `raw_text` |
| `retrieved_at` | UTC |
| `skills_version` | What its skill mentions were stored with: the version of the dictionary, plus `+local` when the local model's stack answer is among them and `+claude<id>` with the Claude analysis whose gaps are. Empty: not read yet. See [OpportunitySkill](#opportunityskill) |

## Application

A fact that the user applied somewhere. Built from mail by [applications.md](applications.md) or entered by hand.

| Column | Notes |
|---|---|
| `company_id` | Required |
| `opportunity_id` | Optional: set when the LinkedIn job id matches a known opportunity |
| `applied_at` | Date of the confirmation email |
| `role` | Nullable: unknown when the email does not say |
| `status` | `applied` by default; shown as `rejected` when a later rejection exists |
| `source` | `linkedin`, `ats`, `manual` |
| `review` | `confirmed`, `suggested` (needs the user), `dismissed` (kept so it is not re-suggested) |
| `email_message_id` | Unique, nullable: the email it came from |
| `linkedin_job_id` | Nullable: from the "View job" link |
| `notes` | |

## Rejection

A company said no. A rejection is a fact about the **company**: one rejection flags
**all** of that company's opportunities in the review queue. Recorded manually (a
button in the queue) or auto-detected from mail.

| Column | Notes |
|---|---|
| `company_id` | Required. The rejecting company |
| `opportunity_id` | Optional: the opportunity the rejection was recorded from |
| `email_message_id` | Optional: the source email (auto-detect). Unique, so re-runs don't duplicate |
| `source` | `manual` / `gmail` |
| `role` | Optional: role the rejection was for (from the email subject) |
| `rejected_at` | When rejected (click time for manual, email date for auto) |
| `created_at` | UTC |

Queue behaviour: a company with ≥1 rejection has every opportunity marked with a
`rejected · <date>` badge (the most recent `rejected_at`), a `− Rejected by …`
reason, an effective score of `score − REJECTION_PENALTY` (clamped at 0), and is
sorted to the very bottom — still visible, so the user can decide whether an old
rejection is worth a retry. The manual toggle only removes `manual` rejections;
auto-detected ones stay.

## EmailMessage

A Gmail message relevant to the search. Unique on `gmail_message_id`.

| Column | Notes |
|---|---|
| `gmail_message_id`, `gmail_thread_id` | |
| `direction` | `in` / `out` |
| `sent_at`, `from_addr`, `to_addr`, `subject` | |
| `snippet` | Gmail snippet |
| `label_ids` | JSON list of Gmail label ids |
| `categories` | JSON list of sync query names that returned it (`linkedin_alerts`, `job_proposal`) |
| `body_html`, `body_text` | Stored only for LinkedIn alerts, see [gmail.md](gmail.md#privacy-decisions) |
| `detected_event` | Nullable: `application_confirmation`, `application_update`, `rejection`, `interview`, `recruiter_outreach`, `other` |
| `company_id` | Optional link, see [applications.md](applications.md#linking-mail-to-a-company) |
| `company_match` | Nullable: `exact` or `probable` |
| `hidden_at` | Nullable: when you deleted it from the company history; hidden mail is never imported again as an application or a rejection |

## AtsBoard

An employer's board on an ATS, see [ats.md](ats.md#finding-the-employers-board). Unique per `provider` and `slug`.

| Field | Notes |
|---|---|
| `company_id` | Required |
| `provider`, `slug` | `greenhouse` / `lever` / `ashby` / `workable` and the employer's tenant name |
| `status` | `verified` (postings attached), `guessed` (candidates only), `absent` (a guess the API did not know) |
| `found_by` | `link`, `name`, `manual`, `guess` |
| `board_name` | The company name the board gives, when the API has one |
| `checked_at`, `error` | Last read and its error, if any |

## AtsLookup

The last search for a vacancy's original posting, one row per vacancy; no foreign key, like the action log.

| Field | Notes |
|---|---|
| `opportunity_id` | Unique |
| `status` | `matched`, `ambiguous`, `no_match`, `no_board`, `taken`, `error` |
| `board_id` | The board of the match or of the candidates |
| `candidates` | JSON list of `{provider, slug, id, title, location, url}` |
| `detail` | Why, for errors and guessed boards |
| `checked_at` | UTC; an unsuccessful lookup is repeated after a week |

## SyncCursor

Per-query position of an incremental import.

| Column | Notes |
|---|---|
| `name` | Primary key, e.g. `gmail:linkedin_alerts` |
| `last_message_at` | Date of the newest message seen |
| `last_run_at` | UTC time of the last successful run |

## LinkedInFetch

Audit log of requests to LinkedIn's public guest search (`linkedin_fetches`).

| Column | Notes |
|---|---|
| `at` | UTC |
| `email_message_id` | The alert whose search was run |
| `kind` | `search` (guest search page) or `description` (a job's public page) |
| `keywords`, `geo_id`, `start` | What was requested (search) |
| `job_id` | LinkedIn job id (description) |
| `http_status` | Nullable |
| `status` | `ok`, `blocked`, `error` |
| `jobs` | Cards on the page |

## OpportunityNote

A reason to ignore a vacancy, or a free note (`opportunity_notes`). See [applications.md](applications.md#reasons-and-notes).

| Column | Notes |
|---|---|
| `opportunity_id`, `company_id` | The vacancy and its company (company kept for history and score) |
| `kind` | `only_location`, `language`, `stack`, `seniority`, `salary`, `contract`, `other`, `note` |
| `detail` | For `only_location`: the country or region; for `language`: the language |
| `comment` | Optional free text |
| `created_at` | UTC |

## UserAction

One decision you made in the queue (`user_actions`): interested, ignore, applied, or an ignore with a reason. It keeps what the vacancy looked like before, so **Z** can undo it. See [queue.md](queue.md#undo). No foreign keys, like `LinkedInFetch`: merging or deleting vacancies never trips over the log, and an action whose vacancy is gone is skipped.

| Column | Notes |
|---|---|
| `opportunity_id` | The vacancy |
| `from_state`, `to_state` | The state before and after |
| `from_state_changed_at`, `from_auto_ignore_reason` | What undo puts back |
| `note_id` | The reason an ignore with a reason added; undo deletes it |
| `created_at` | UTC |
| `undone_at` | UTC; set when undone, the action is then never offered again |

## AnalyticsReport

What one analytics section counted for one finished period (`analytics_reports`), stored once so the period stays as it was. Unique on `period_start`, `period_end`, `kind`. See [analytics.md](analytics.md#reports).

| Column | Notes |
|---|---|
| `period_start`, `period_end` | The first day of the period and the first day after it, as dates of the machine's local zone |
| `kind` | The section's key, e.g. `totals`. Claude's texts are rows too: `advice`, `cv_advice`, and `cv_advice:<hash of the name>` for the advice asked for a CV that is not the default one ([analytics.md](analytics.md#the-advice-by-claude)) |
| `data` | JSON: the section's numbers |
| `built_at` | UTC; when it was counted. Later than the period's end for a report built on an old database or with `--rebuild` |

## OpportunitySkill

A skill of the [dictionary](skills.md#the-dictionary) named in one description (`opportunity_skills`). Unique on `(snapshot_id, skill, source)`. Written by the Skills step of a sync and by `job-radar skills backfill`; see [skills.md](skills.md#mentions).

| Column | Notes |
|---|---|
| `snapshot_id` | The description it was read from |
| `opportunity_id` | The vacancy of that description; moves with it when two vacancies are merged |
| `skill` | The canonical name of the dictionary entry |
| `requirement` | `required`, `nice_to_have`, `alternative`, `not_needed`; empty: named, and no more is known |
| `source` | `regex`: read from the text. `local`: the local model's answer in the stack check. `claude`: a gap of Claude's analysis, stored with the latest description of the vacancy |

## QueueSnapshot

How many vacancies were in each state on one day (`queue_snapshots`), written down at the last sync or server start of that day. The size of the queue on a past day cannot be counted afterwards, so it is recorded as the days go. See [analytics.md](analytics.md#the-size-of-the-queue).

| Column | Notes |
|---|---|
| `day` | Primary key; a day of the machine's local zone |
| `counts` | JSON: state (`new`, `interested`, `ignore`, `applied`, `auto_ignore`) to the number of vacancies |
| `recorded_at` | UTC; the moment of the count |

## AppSetting

Key/value settings edited on the Settings page (`app_settings`): `key` (primary key), `value` (JSON). See [settings.md](settings.md). The key `analytics` holds the period of the reports ([analytics.md](analytics.md#period)); the key `cv_variants`, set on the Profile page, the names of the default CV and of the base one and the roles each CV is for ([cv.md](cv.md#several-cvs)), never a text.

## TelegramPost

Every post read from an allowlisted channel, once (`telegram_posts`). See [telegram.md](telegram.md).

| Column | Notes |
|---|---|
| `source` | Channel `name` from `data/telegram.yaml` |
| `chat`, `topic_id`, `message_id` | Unique on `chat + message_id` |
| `posted_at`, `text`, `forwarded_from` | As read |
| `status` | `vacancy`, `skipped` (ad, other profession, CV, …) or `digest` (Digital nomads table of contents) |
| `opportunity_id` | The vacancy it became |

## DescriptionAnalysis

What the local model found in one description snapshot (`description_analyses`), once per snapshot. See [ai.md](ai.md).

| Column | Notes |
|---|---|
| `snapshot_id` (unique), `opportunity_id` | The analyzed description and its vacancy |
| `model`, `analyzed_at` | e.g. `gemma3:4b` |
| `work_mode`, `work_mode_quote` | `remote` / `hybrid` / `onsite` / `unknown`; only with a quote found in the description |
| `residence`, `residence_quote` | Places the employee must live in; empty when none or not supported by the text |
| `stack` | Unknown technologies the description mentions: `[{skill, status, quote}]`, `status` = `required` / `nice_to_have` / `not_needed` / `alternative`; `null` = not checked yet ([ai.md](ai.md#stack-vs-your-cv)) |
| `raw` | The model's answers as is, to see what code dropped |

## ClaudeAnalysis, ClaudeMessage

Deep analyses with Claude and the chat about a vacancy (`claude_analyses`, `claude_messages`). See [claude.md](claude.md).

| Column | Notes |
|---|---|
| `claude_analyses.state` | `queued` / `running` / `done` / `failed`, with `error` |
| `claude_analyses.session_id` | The Claude Code session, continued by the chat |
| `claude_analyses.result` | The answer in the fixed schema; every quote has `quote_ok` |
| `claude_analyses.model`, `prompt_version`, `cost_usd` | Audit: model, prompt version, the cost Claude reports (notional on a subscription) |
| `claude_analyses.cv_variant`, `cv_version` | The CV the run read: the name of the variant and the version of its file; null for a run made before there were variants, which read the default one ([cv.md](cv.md#the-cv-of-a-vacancy)) |
| `claude_messages.role` | `user` or `assistant`; `state` as for analyses on the user's message |
| `claude_messages.analysis_id` | The analysis whose session the chat continues |
