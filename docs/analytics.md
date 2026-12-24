# Analytics (`/analytics`)

Numbers about your search, one report per period. Link **Analytics** in the header, next to Log.

This page is the base the analytics sections stand on ([#96](https://github.com/dremdem/job-radar/issues/96)): the period, stored reports, when they are built, and the first section, **Totals**. Each later section adds its own part to the page and to the stored report.

## Period

**Settings → Analytics → Period**: week (the default), two weeks or month.

Periods are aligned to the calendar, so two reports can be compared:

| Period | Starts | Ends |
|---|---|---|
| Week | Monday | Sunday |
| Two weeks | every second Monday, counted from Monday 1 January 2024 | the Sunday 13 days later |
| Month | the 1st | the last day of the month |

Days are days of the machine's local time zone, like every time the UI shows. A period is **finished** once its last day is over.

## Reports

A report is what the sections counted for one period. There are two kinds:

- **The current period is counted live.** Open the page and the numbers are as of now. Nothing is stored, because the period is not over.
- **A finished period is stored once**, as a snapshot in `analytics_reports` ([data-model.md](data-model.md#analyticsreport)). Later changes to the data do not change it, so a past period stays as it was and periods can be compared. The page says when the report was built.

A snapshot shows the data as it was **when it was built**, not as it was on the last day of the period. Built right after the period ends, the two are the same. A report built later (the first run on an old database, or `--rebuild`) counts what the database says then: a vacancy you ignored in the meantime is still a vacancy that arrived in its period, but numbers that depend on the latest state can differ.

### When a report is built

There is no scheduler. Job Radar checks for missing reports at two moments:

- when the server starts;
- at the end of every sync, as the **Analytics** step.

The check stores every finished period that has no report yet, from the period of your first vacancy on, at most the 12 latest. So the first start on a database with history gives up to 12 past periods at once, and after that one new report appears when a period ends. Nothing is stored for the time before the first vacancy, and nothing on an empty database.

A section added by a later version is built for the stored periods by the same check: a report is stored per section.

A failure in this check never stops the server or the other sync steps; the sync shows it on the Analytics line.

### By hand

```
uv run job-radar analytics build                      # the missing reports, as the check does
uv run job-radar analytics build --period 2026-12-01  # the period that contains this day
uv run job-radar analytics build --period 2026-12-01 --rebuild
```

`--period` takes any day of a finished period. Without `--rebuild` a stored report is left alone; with it the report is counted again and replaced. The current period cannot be stored.

Changing the period in Settings keeps the reports already stored. The page shows the ones of the chosen length, and the next check builds the missing ones of the new length.

## The page

- **Period picker**: the current period first, then the stored periods of the chosen length, newest first. `?period=2026-12-01` opens the period that contains this day.
- **A line under it** says what you are looking at: counted live, or a stored report and when it was built.
- **Previous**: every number is shown next to the same number of the period before, taken from its stored report, or counted live when there is none. For the current period the comparison is an unfinished period against a whole one, and the page says so.

With an empty database the page opens and says there is nothing to count yet.

## Totals

The first section: four counts for the period.

| Number | What is counted | Dated by |
|---|---|---|
| New vacancies | Vacancies that arrived, auto-ignored ones included | `opportunities.created_at` |
| Decisions | Decisions you made in the queue: Interested, Ignore, Applied, an ignore with a reason. Undone decisions do not count | `user_actions.created_at` |
| Applications | Confirmed applications, from mail or added by hand. Suggestions waiting for you and dismissed ones do not count | `applications.applied_at` |
| Rejections | Rejections by a company, from mail or added by hand | `rejections.rejected_at` |

Under them, **New vacancies by day**: one bar per day of the period, with the same numbers in a table under **Table**.

Known limit: decisions are logged since the action log exists ([queue.md](queue.md#undo)); for earlier periods the count is 0 and the page shows it as it is.

## Charts

Charts are drawn on the server as inline SVG, by `web/charts.py` and the macros in `_charts.html`. No chart library and no script: the page works offline and without a build step, the geometry is plain Python covered by tests, and the SVG takes its colours from the same CSS as the rest of the UI.

Rules every chart follows:

- one axis, bars from one baseline, at most 24 px wide, rounded at the data end;
- one accent colour for a single series; text is never in the series colour;
- every mark has a native tooltip (`<title>`) with its label and value, and every chart has the same numbers in a table under it;
- values are printed on the bars when there are 14 or fewer, otherwise only on the highest.

## Demo data

`job-radar demo` spreads its vacancies over the last three weeks and logs a decision for the ones that are not in To review, so the page has something to show in a fresh clone: start the server after `demo` and the past weeks are stored.

## Code

| Module | What it holds |
|---|---|
| `analytics/periods.py` | `Period`, the calendar arithmetic, the period setting |
| `analytics/reports.py` | The registry of sections (`SECTIONS`), `build`, `build_due`, `load` |
| `analytics/totals.py` | The Totals section |
| `web/routes/analytics.py`, `web/charts.py` | The page and the chart geometry |

A section is a function `(session, period, tz) -> dict` that returns JSON-ready data, registered in `SECTIONS` with a key and a title, plus a template `_analytics_<key>.html` that draws it.
