# Analytics (`/analytics`)

Numbers about your search, one report per period. Link **Analytics** in the header, next to Log.

This page is the base the analytics sections stand on ([#96](https://github.com/dremdem/job-radar/issues/96)): the period, stored reports, when they are built, and the sections.

The sections follow the search as a funnel ([#99](https://github.com/dremdem/job-radar/issues/99)), seen in two ways:

- **by the date of the event**: what happened in the period, whatever it happened to. These are **Totals** and, over many periods, **Dynamics**;
- **by cohort**: what became of the things that started in the period, followed to today. These are **Vacancies of the period**, **Sources**, **Ignore reasons** and **Applications of the period**. Each later section adds its own part to the page and to the stored report.

Two more sections look at the market the sources show, not at the search ([#104](https://github.com/dremdem/job-radar/issues/104), [#105](https://github.com/dremdem/job-radar/issues/105)): **Who is wanted** reads the titles of the vacancies that arrived in the period, **Technologies** counts what their descriptions ask for, and **What to learn** ranks what of it you lack ([#106](https://github.com/dremdem/job-radar/issues/106)).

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

Some sections are **live**: counted from the data as it is now for every period, the finished ones too, and never stored. They hold numbers that keep changing after the period is over. What became of the applications sent in a week is not known when the week ends: answers come weeks later. On a stored report such a section says "counted from the data as it is now".

A snapshot shows the data as it was **when it was built**, not as it was on the last day of the period. Built right after the period ends, the two are the same. A report built later (the first run on an old database, or `--rebuild`) counts what the database says then: a vacancy you ignored in the meantime is still a vacancy that arrived in its period, but numbers that depend on the latest state can differ.

### When a report is built

There is no scheduler. Job Radar checks for missing reports at two moments:

- when the server starts;
- at the end of every sync, as the **Analytics** step.

At the same two moments it writes down [the size of the queue](#the-size-of-the-queue) for today.

The check stores every finished period that has no report yet, from the period of your first vacancy on, at most the 23 latest: the 12 the period picker lists and the 11 before the oldest of them, which its [Dynamics](#dynamics) draws. So the first start on a database with history gives up to 23 past periods at once, and after that one new report appears when a period ends. Nothing is stored for the time before the first vacancy, and nothing on an empty database.

A section added by a later version is built for the stored periods by the same check: a report is stored per section. A section that counts something new in a later version is counted again for the same periods, from the data as it is then; a report too old for the check (beyond the 23 latest) is counted live when you open it, so the page never shows half of a section.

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
- `?sort=<column>` sorts the tables of [Sources](#sources); `?role=<key>` narrows [Technologies](#by-role) to one role.
- **A line under it** says what you are looking at: counted live, or a stored report and when it was built.
- **Previous**: every number is shown next to the same number of the period before, taken from its stored report, or counted live when there is none. For the current period the comparison is an unfinished period against a whole one, and the page says so.

With an empty database the page opens and says there is nothing to count yet.

## Totals

What happened in the period, each number dated by its own event.

| Number | What is counted | Dated by |
|---|---|---|
| New vacancies | Vacancies that arrived, auto-ignored ones included | `opportunities.created_at` |
| Decisions | Decisions you made in the queue: Interested, Ignore, Applied, an ignore with a reason. Undone decisions do not count | `user_actions.created_at` |
| Marked interested | The decisions among them that moved a vacancy to Interested | `user_actions.created_at` |
| Applications | The applications you sent: confirmed ones from mail or added by hand, and vacancies you marked applied ([what an application is](#what-an-application-is)). Suggestions waiting for you and dismissed ones do not count | the application |
| First answers | Applications that got their first answer in the period, whenever they were sent ([what an answer is](#what-an-answer-is)) | the answer |
| First interview steps | Applications that reached their first interview step in the period | the answer |
| Rejections | Rejections by a company, from mail or added by hand | `rejections.rejected_at` |

An application sent in November and answered this week is a first answer of this week here, and an answered application of its November week in [Applications of the period](#applications-of-the-period).

The report also keeps every number for each day of the period. The page draws them in [Dynamics](#dynamics).

Known limit: decisions are logged since the action log exists ([queue.md](queue.md#undo)). Decisions and Marked interested are 0 before its first day, and a period that starts before that day says so under the numbers. The two cohort sections do not have this limit: they read where a vacancy or an application stands now.

## Dynamics

The search over time: is the market getting busier, do you keep up with it, do the answers follow the applications. Five numbers of [Totals](#totals) are followed: New vacancies, Decisions, Applications, First answers, Rejections, and with them [the size of the To review queue](#the-size-of-the-queue). Each has two small charts.

- **By period**: one bar per period, the chosen one last and up to 11 before it, not earlier than the period of your first vacancy. The chosen period is in full colour, the others are quieter, and a click on one of them opens its report. For the current period the last bar is the period so far.
- **By day**: one bar per day of the chosen period.

**Table** under the charts has the same numbers.

The section counts none of the five numbers itself. A finished period shows the numbers of its stored report, so a bar here is always the number you see when you open that period; a period without a stored report (the current one, or a report stored by an older version) is counted as Totals counts it now.

A number that was not recorded is not a zero. Decisions exist since the action log does ([queue.md](queue.md#undo)): a period that ended before the log's first day has a **?** instead of a bar, and "not recorded" in the table.

Each chart has its own scale: the numbers differ by orders of magnitude (hundreds of vacancies, a handful of answers), and on one axis the small ones would be flat. So compare the shape of two charts, not the height of their bars.

With one period of data there is one bar per chart; with nothing in these periods the section says so and draws no chart.

### The size of the queue

**To review at the end**: how many vacancies were waiting in To review when the period, or the day, ended. Growing bars mean the queue fills faster than you clear it.

This number cannot be counted for a past day: nothing in the database says when a vacancy was auto-ignored, so the queue of last Tuesday cannot be put together again. Job Radar writes it down instead, into `queue_snapshots` ([data-model.md](data-model.md#queuesnapshot)): the number of vacancies in each state, once per day, at the same two moments the reports are built (the server start and the end of every sync). A later moment of the same day replaces the day's numbers.

- **A day** shows what was written down last on that day. Today is counted at the moment you open the page.
- **A period** shows its last recorded day. When that is not the last day of the period, the tooltip says which day it is.
- **A day or a period nobody recorded** has a **?**: the server was off and no sync ran, or it lies before the first recorded day. The line under the charts says since when the queue is recorded. Days to come are left empty.

So the chart starts on the day this version is first run and fills as the days go; there is no history to backfill it from.

## Vacancies of the period

How far the vacancies that arrived in the period went. The section takes the vacancies created inside the period and counts them by where they stand **now**, so it is live: the numbers of a past week move while you work through the queue.

The funnel, each stage a part of the one above it:

| Stage | Vacancies that are now |
|---|---|
| Arrived | in any state |
| Passed auto-ignore | To review, Interested, Ignore or Applied: the rules of [settings.md](settings.md) did not remove them |
| Reviewed by hand | Interested, Ignore or Applied: you decided |
| Interested | Interested or Applied |
| Applied | Applied |

Next to each stage: its share of the stage above, and the same two numbers of the period before.

Under the funnel, where the others are: **Auto-ignored**, **Still to review**, **Ignored by hand**. Nothing is lost between the stages: Arrived = Auto-ignored + Passed, Passed = Still to review + Reviewed, Reviewed = Ignored by hand + Interested.

**Every number is a link** to the vacancies behind it: `/analytics/vacancies?period=2026-12-14&group=interested` lists them newest first, with the company, the score and the state, each a link to the vacancy.

A vacancy is counted by its state, not by the log, so a vacancy you moved back from Interested to Ignore counts as ignored, and decisions made before the action log existed count like any other.

## Sources

Which sources are worth their noise ([#100](https://github.com/dremdem/job-radar/issues/100)): the vacancies of the period again, one row per source. Like [Vacancies of the period](#vacancies-of-the-period) the section counts each vacancy by where it stands now, so it is live, and its rows add up to that funnel.

### Which source a vacancy belongs to

A vacancy is often seen in several places. It counts for **the source that saw it first** (`source_records.first_seen_at`), so every vacancy is in exactly one row.

- The LinkedIn kinds (alert mail, public search, a captured page, a LinkedIn link found elsewhere) are one source, **LinkedIn**.
- An ATS board (Greenhouse, Lever, Ashby, Workable) is where the original posting was looked up ([ats.md](ats.md)), not what found the vacancy: it never counts as the source, whatever its date. A vacancy known only from a board is in the row **ATS board only**.
- A vacancy with no source record (made from an hh.ru notice or a confirmation mail) is in the row **No source**.

### The columns

| Column | Meaning |
|---|---|
| New | Vacancies of the period this source saw first |
| Before | The same number in the period before. A source that brought something then and nothing now stays in the table, greyed |
| Repeats | Vacancies this source showed in the period after another source had: the noise. A vacancy of an earlier period seen again counts here too |
| Auto-ign., Ignored, To review | Of New: removed by the rules, ignored by hand, still waiting |
| Interested | Of New: Interested or Applied now |
| Applied, % of new | Of New: Applied now, and its share of New |
| Answered, % of applied | Applied vacancies whose application got an answer ([what an answer is](#what-an-answer-is)), and their share of Applied |
| Interview | Applied vacancies whose application reached an interview step |
| Score | The average score of New, vacancies without a score left out |
| Claude % | The average match from Claude's latest finished analysis, over the vacancies that have one |

A dash means there is nothing to divide by or to average.

**Sorting.** Click a header: `?sort=applied` sorts both tables by that column, largest first, rows without the number last. The default is New.

**Telegram channels.** Under the table, the same columns per channel (`telegram_posts.source`) for the vacancies Telegram saw first. A vacancy posted in several channels counts for the channel that posted it first. Repeats are counted per source only.

## Ignore reasons

Why the vacancies of the period were dropped ([#101](https://github.com/dremdem/job-radar/issues/101)): which filters do the work, and what the market offers that you do not want. The section takes the vacancies that arrived in the period and are ignored now, by a rule or by hand, so its total is Auto-ignored plus Ignored by hand of [Vacancies of the period](#vacancies-of-the-period). It is live.

### One reason per vacancy

A reason comes from one of three origins, each with its own wording. `review/reasons.py` turns all of them into the same groups.

| The vacancy is | Its reason | Origin |
|---|---|---|
| Auto-ignored by a rule of [settings.md](settings.md) | What the rule wrote (`auto_ignore_reason`) | Rules |
| Auto-ignored by the rule "Claude said skip" | The main reason of Claude's verdict | Claude |
| Ignored by hand with a reason | The latest reason you gave ([applications.md](applications.md#reasons-and-notes)); a free note is not a reason | By hand |
| Ignored by hand without a reason, after Claude said skip | The main reason of Claude's verdict | Claude |
| Ignored by hand without a reason, no skip verdict | No reason given | By hand |

### The groups

| Group | What falls into it |
|---|---|
| Location | Only for some country or region: your reason "Location", the country rule, the local model's "only for ...", Claude's `location` |
| Work format | Hybrid or on-site |
| Language | The vacancy, or the work, is not in your languages |
| Stack | Another stack in the title, no Python in the description, your reason "Stack", Claude's `stack` |
| Seniority, Salary, Contract | Your reasons and Claude's kinds of the same names |
| Company history | The rules about the company: it rejected you, you already applied, you ignored another of its vacancies |
| Vacancy closed | The site says the vacancy is not available or takes no applications |
| Other | Your reason "Other", Claude's `other`, and the text of a rule this page does not know yet |
| No reason given | Ignored with no reason from anyone |

The table lists the groups largest first: the number of vacancies, the share among everything ignored in the period, the share in the period before, how many came from each origin, and the most frequent details: the top five countries or regions for Location, technologies for Stack, languages for Language. Details are counted as written, ignoring case; Claude's are short free text, so "EU only" and "Europe only" are two lines.

### Your decisions against Claude's verdict

Under the table, for the vacancies of the period that Claude analysed (the latest finished analysis counts):

- **Claude said skip, you went on**: the vacancy is Interested or Applied now.
- **Claude said apply, you ignored**: you ignored it by hand. A vacancy removed by a rule is not a disagreement.

Each number opens the list of these vacancies. A few are normal; many of one kind is a hint that the profile or the prompt needs a correction ([claude.md](claude.md)).

## Applications of the period

What became of the applications you sent in the period. The section takes the applications dated inside the period and follows each one to today, so an answer that came after the period still counts for its application. This is why the section is live and its numbers for a past period grow as answers arrive.

### What an application is

Job Radar learns about an application in two ways, and many applications leave only one of the two records:

- **A confirmed application** ([applications.md](applications.md)): from a confirmation mail, from an hh.ru notice, or added by hand. Most of the mail is not linked to a vacancy.
- **A vacancy you marked applied** in the queue. hh.ru, most company sites and a contact in Telegram confirm nothing, so for them this is the only record. It is dated by your logged decision, or by the day the state changed for decisions older than the log. A vacancy that became applied on its own (an hh.ru notice or a confirmation mail did it) has no day of yours.

Every analytics number counts both, and an application known from both is counted **once**. The two records are one application when:

1. the confirmed application is linked to the marked vacancy; or
2. it is linked to no vacancy, the company is the same, and the two dates are at most 7 days apart. With several marked vacancies of the company, the one with the same title comes first, then the nearest. A mark joins one confirmation only.

Farther apart, or with the confirmation linked to another vacancy, they are two applications.

A joined application is dated by its confirmation, which arrives when you apply. An **hh.ru notice** is the exception: it is a rejection or "position closed" that comes days or weeks later ([hh.md](hh.md)). It joins the latest marked vacancy of the company from the 90 days before it, and the application then takes the date of the mark, so its time to the first answer is known.

The table of the section says where each application is known from: `mail`, `queue` or `both`.

### What an answer is

An answer is a dated sign from the company after you applied. There are three kinds:

| Kind | Where it comes from |
|---|---|
| `rejection` | A rejection, from mail or added by hand |
| `interview` | Mail labelled `interview` ([applications.md](applications.md#what-an-email-is)); a call, interview, test task or offer you added as an event |
| `reply` | Mail labelled `recruiter_outreach`, or that event: the company wrote to you, with no interview step yet |

Not an answer: the confirmation that the application was received, LinkedIn's "your application was viewed", mail labelled `other`, mail you sent, mail linked to the company only by its name in the subject (`probable`), hidden mail.

Answers are stored per company, not per application. An answer belongs to **the company's latest application sent on or before it**: with two applications to one company, an answer between them belongs to the first, an answer after the second to the second. Anything dated before the application is not its answer.

### The numbers

| Number | Meaning |
|---|---|
| Sent | Applications dated in the period |
| Answered | Applications with at least one answer of any kind |
| Interview | Applications that reached an interview step |
| Rejected | Applications with a rejection. An application can be in Interview and in Rejected at once |
| No answer yet | Sent minus Answered; under it, how many of them wait for more than 10 days |
| Median days to the first answer | Whole days from the application to its first answer, the middle value |

The **funnel** at the top draws Sent, Answered and Interview as bars from one baseline, each with its share of the stage before and the same two numbers of the period before. The tiles show the period before next to Sent, Rejected and the median.

**Days to the first answer** is a histogram: same day, 1-3, 4-7, 8-14, 15-30, over 30 days.

An hh.ru application known only from its notice has no known date: hh.ru sends nothing when you apply, so it is dated by the notice, which is usually the rejection itself ([applications.md](applications.md#sources)). It is counted in every number except the time to the first answer, and the table shows `?` for its days. Marking the vacancy applied when you apply gives it a date.

Under the chart, **the applications themselves**: date, company (a link to its applications), role (a link to the vacancy when there is one), where it is known from, the first answer, the days it took and where it stands now: rejected, interview, replied, or waiting N days (highlighted after 10).

The 10 days are the limit [#110](https://github.com/dremdem/job-radar/issues/110) will turn into a setting.

### By the CV sent

When an application of the period has its CV on record ([cv.md](cv.md#what-went-out-with-an-application)), the table gets a **CV** column and a small table above it counts the period by the CV sent: sent, answered, interview. Applications without a record stand in the row **unknown**. These are counts only: one period has too few applications for a share. The shares are in [Which CV gets answers](#which-cv-gets-answers).

## Do the scores predict the answer

The queue is sorted by the rule score, and Claude gives a match in % and a verdict. This section checks them against what happened: are the applications with a higher number answered more often? It is **advisory**: nothing changes the scoring or a prompt by itself.

### What is counted

- **Every application sent up to the end of the period**, not only the ones of the period: one period has too few answers to say anything. So the section grows from period to period, and the current one has everything.
- **Without the applications younger than 10 days**: they have not had their time yet (the same limit as "waiting too long" in [Applications](#applications-of-the-period)). An application is what [Applications](#what-an-application-is) calls one, and an answer [what it calls an answer](#what-an-answer-is).
- An application counts in a table when its number is known: it is tied to a vacancy, and the vacancy has a score, or an analysis by Claude. The line above each table says how many are covered.
- **A match is about one CV.** When the CV that went out is on record, Claude's match and verdict are taken from the latest analysis that read **that** CV. An application whose analyses all read another CV is left out of the two Claude tables, and the section says how many were. Without a record the latest analysis counts, as before. An analysis made before there were several CVs read the default one ([cv.md](cv.md#the-cv-of-a-vacancy)).

### The tables

| Table | Bands |
|---|---|
| Rule score | under 5, 5 to 6.5, 6.5 to 8, 8 and up |
| Claude's match | under 40%, 40 to 60%, 60 to 80%, 80% and up |
| Claude's verdict | skip (you applied against it), maybe, apply |

For each band: the applications, how many got **any answer** and how many reached an **interview step**, with the shares. A band with fewer than **10 applications** says "not enough data" instead of a percentage: a share of three applications is not a number to act on.

### How to read it

Under each table one sentence compares the highest band that has enough data with the lowest one:

- "8 and up is answered more often than 5 to 6.5: 12.0% against 4.0%": the number points the right way.
- "80% and up is answered no more often than 40 to 60%": the number does not separate what gets answered. Look at what it rewards: the weights of the rules, or what the prompt calls a match.

The sentence compares two shares and makes no claim of significance: with a few dozen applications per band a difference of a few points is noise. Applying against a `skip` that gets answered as often as an `apply` says the verdict is too strict.

## Which CV gets answers

With several CVs ([cv.md](cv.md#several-cvs)) the question is which of them brings answers. The section counts the applications by the CV that went out with each ([cv.md](cv.md#what-went-out-with-an-application)).

- Like the section above it counts **every application sent up to the end of the period**, without the ones younger than 10 days.
- One row per CV on record, most applications first: the applications, how many got any answer, how many reached an interview step.
- **unknown** is a row of its own under them: the applications with no CV on record (found in the mail, or sent before Job Radar kept the record). It is never part of a comparison.
- A CV with fewer than **25 applications** shows "not enough data" instead of a share.

The sentence under the table compares the CVs that have enough data, the most answered with the least answered:

- "data is answered 2.4 times as often as backend: 19.4% against 8.1%": a difference worth a look.
- "No difference of two times or more between the CVs": under two times is **not called a difference**. With 25 applications one answer more or less moves the share by four points.
- "Not enough data to compare": fewer than two CVs have 25 applications.

It is a count and not an experiment: the CVs go to different roles, so a difference can come from the role as much as from the text. Nothing here changes a suggestion.

## Who is wanted

The market by what the titles say: which roles, which seniority and which languages the vacancies of the period name. The section is **live**, like the other sections about the vacancies of a period.

It counts **every vacancy that arrived in the period, auto-ignored ones included**. The queue shows what is left after the rules; this section shows what was offered. The numbers describe the sources and searches you configured, not the whole market: with a search for Python the share of Python says more about the search than about the market, so read the shares against each other and against the periods before.

### Roles

| Column | Meaning |
|---|---|
| Vacancies, Share | How many titles of the period name the role, and the share of all that arrived |
| Before | The share in the period before |
| Passed the rules | How many of them were not auto-ignored for the location or the work format. A vacancy dropped by another rule (company history, language) passed these two |
| Avg score | The average score of the vacancies that have one |
| Went on | How many are Interested or Applied now |

Roles are sorted by the number of vacancies. How a title becomes a role: [Titles](#titles).

### Seniority and main language

Two small tables with the same Vacancies, Share and Before columns. Seniority goes from the lowest to the highest, with "Not stated" last; the eight most frequent languages are listed, with "Not named" last.

### New and rising

A role, a seniority, a language or a **title word** is rising (▲) when its share of the vacancies is at least 1.5 times its average share over the four periods before, on at least 3 vacancies of this period. Shares are compared, not counts, so an unfinished current period can be read against whole ones. A period without vacancies is left out of the average; with nothing before, nothing is called rising.

Title words are the words of the titles in lower case, each once per title, without the words every title has (senior, engineer, developer, remote and the like). They catch what the roles cannot: a new kind of title appears as a word ("agentic", "fde") before it has a rule.

### Titles no rule matches

Counted as Other and listed under the tables (the first 50), each with a link to the vacancy. A kind that keeps coming back is worth a [rule](#how-to-add-a-rule).

## Technologies

Which technologies the vacancies of the period ask for, and what is moving. The section is **live**. It counts the [mentions](skills.md#mentions) stored for every description: no description is read again and no model is asked.

### What is counted

- **The vacancies that arrived in the period and have a description that was read**, auto-ignored ones included. A vacancy without a description (an alert mail that only has a title) cannot say what it asks for, so it is left out: the first line of the section says how many of those that arrived are counted. Every share is a share of the counted ones.
- **A vacancy counts once**, however many sources showed it and however many times its text changed: the latest description that was read speaks for it. A vacancy posted again in a later period is the same vacancy and stays in the period it first arrived in.
- **One answer per technology and vacancy**: Claude's where it named the technology, the local model's where it was asked, what the text says otherwise ([Mentions](skills.md#mentions)). A technology the local model found to be another team's stack (`not_needed`) is not counted.
- **Technologies** are the entries of the [dictionary](skills.md#the-dictionary) outside the categories Practices, Soft skills and Domains. Those three are listed apart, at the end of the section, and never stand in the top, the trends or the pairs.

As in [Who is wanted](#who-is-wanted), the numbers describe your sources and searches: with a search for Python nearly every description names Python. Read the shares against each other and against the periods before.

### By role

The row of roles above the tables narrows everything in the section to the vacancies whose title has this role ([Titles](#titles)): `?role=backend`. The demand for Backend differs from the demand for Data; the roles are listed with the number of counted vacancies, the largest first. The periods before are narrowed the same way, so the trend of a role is compared with the same role.

### The columns

| Column | Meaning |
|---|---|
| # | The place among the technologies of the period by the number of vacancies; technologies with the same number share a place |
| Vacancies, Share | How many counted vacancies name the technology, and the share of the counted ones. The share is the main number: periods differ in size |
| Required, Nice | In how many of them it is a requirement, and in how many a nice-to-have. The rest name it without saying which |
| Before | The share in the period before |
| In profile | known / learnable / blocker from your [profile](skills.md), "not listed" otherwise |

Every count is a link to the vacancies behind it (`/analytics/technologies?period=…&technology=…`), newest first.

The first table has the twenty most asked technologies. **By category** has every technology that was named, one table per category of the dictionary (Languages, Frameworks and libraries, Databases, …), so that a family is read together: the frameworks against each other, the clouds against each other.

### Trend

The share of a technology is compared with its **average share over the four periods before** (periods without counted vacancies are left out; with nothing before, there is no trend):

- **Rising** (▲): the share is at least 1.5 times the average, on at least 3 vacancies of this period.
- **Falling** (▼): the share is at most the average divided by 1.5, and at its average share the technology would stand on at least 3 vacancies of this period. A technology nobody named this time is falling too, and is listed with 0.

The minimum keeps two vacancies from making a trend in either direction, and a small current period from calling everything falling. Shares are compared, not counts, so an unfinished period can be read against whole ones. The same rule marks the roles and title words of Who is wanted (`analytics/trends.py`).

**New in the top 10** is the headline of a period: the technologies that are among the ten most asked now, on at least 3 vacancies, and were not in the period before.

### Pairs

The ten pairs of technologies most often named in the same description, with the number of vacancies (a link to them) and the share. Two rules keep the list from saying the obvious:

- a technology that more than half of the counted vacancies name is left out: it goes with everything;
- a technology and its parent in the dictionary (FastAPI and Python) are not a pair.

A pair needs at least 3 vacancies.

## What to learn

One short answer per period: which technologies are worth learning now. The section is a **live** ranking, where every place comes from numbers shown next to it, and under it, for a finished period, a [conclusion written by Claude](#the-conclusion-by-claude) from the same numbers.

### The ranking

Every technology the descriptions of the period name and your [profile](skills.md) does not list as known gets points:

```
points = (share + 2 x would unlock) x trend x level
```

| Part | Meaning |
|---|---|
| share | The share of the counted vacancies that name it, in %: the demand of [Technologies](#technologies) |
| would unlock | The share of the counted vacancies it would unlock, in %. It counts twice: these are vacancies you are one step from |
| trend | 1.25 when the technology is rising, 0.75 when it is falling, 1 otherwise ([Trend](#trend)) |
| level | 1 for learnable, 0.8 for not listed, 0.4 for a blocker: something you chose not to learn stays visible and ranks low |

The ten technologies with the most points are listed, each with its parts. The numbers of the formula are constants in `analytics/learning.py`.

### Would unlock

A vacancy is **one step away** when it passed the location and format rules (as in [Who is wanted](#roles)) and exactly one technology that its description requires is not known in your profile. That technology would unlock it. A nice-to-have never stands in the way, and neither does a practice, a soft skill or a domain.

**The best three**: the three technologies that together would unlock the most vacancies of the period, vacancies that lack two or three of them included (chosen greedily, as on `/skills`).

This is the idea of "Would unlock" on [`/skills`](skills.md), counted another way. `/skills` reads the answers of the models for the vacancies still open; this section reads the stored [mentions](skills.md#mentions) of every vacancy of the period, so it covers the descriptions no model has seen and its numbers do not change when you decide on a vacancy. What the text of a description calls required is less exact than Claude's reading of it against your CV; where Claude or the local model answered, their answer is used.

### The conclusion by Claude

Once a period is over, Claude reads its numbers and writes a short conclusion: **3 to 5 recommendations**, each with the reason, the size of the step (days, weeks or months) and what in your CV it would back up. It is written **once per finished period** and stored with the period, so it stays as it was; the ranking above it is live and may have moved since.

- **When**: at the Analytics step of the first sync after the period ended, for the period that just ended. Earlier periods get none. A sync from the command line does the same.
- **What Claude gets**: the numbers of the period only (the ranking with its parts, the rising and falling technologies, the roles of Who is wanted with their shares, the best three), the lists of your profile, your CV when one is configured, and the names it recommended in the period before. **No vacancy text, title or company is sent.** Your CV goes to Anthropic, as in the [analysis of a vacancy](claude.md#what-claude-gets).
- **What is kept**: Claude may only recommend technologies of the ranking; a recommendation that names anything else is dropped, and a conclusion without a single valid one is a failure. The numbers in the text are Claude's wording of the numbers above: check them against the table.
- **Settings**: the model and the language of the [Claude settings](claude.md). The run is not counted in the daily cap, and it is not started while the cap is reached: it waits for the next sync.
- **Stored with it**: the model, the version of the prompt and the cost Claude Code reports (notional on a subscription), as for the analyses.
- **Against the period before**: a recommendation that was not in the conclusion of the period before is marked **new**.

Without Claude the section is the ranking alone: nothing is run when Claude Code is not installed or `JOB_RADAR_CLAUDE_WORKER` is off. A run that hits the usage limit of the subscription is tried again at the next sync; another failure is tried three times in all, and the page then shows the reason.

### Against the period before

The first five places are the advice of the period. A technology that was not among the five of the period before is marked **new**; the ones that left are named under the table. With nothing counted in the period before, nothing is marked.

Without a profile nothing is known, so everything is ranked, Python included: the section says so and links to `/profile`.

## Your CV against the market

The words the vacancies of the period ask for, looked up in the text of your CV ([cv.md](cv.md)). Counted when the page is opened, against the CV as it is now: fix a line, reload, and it is gone from the list. No model is asked here; Claude's keywords are the ones its analyses of the period's vacancies already stored. Without `JOB_RADAR_CV_PATH` the section only says so.

A name is looked for as the [skills dictionary](skills.md#the-dictionary) looks for it in a vacancy, so `Postgres` in the CV counts as PostgreSQL.

With **several CVs** ([cv.md](cv.md#several-cvs)) the section is about one of them: the default one, until you pick another in the row of names at its top (`/analytics?cv=<name>`). The lists and the advice by Claude under them then speak about the CV picked. The link keeps the period; the period links go back to the default CV.

### Coverage

One line: how many of the **20 technologies asked most** in the period the CV names. It is the quickest reading of the section: 17 of 20 needs no work, 8 of 20 does.

### Asked, and not in the CV

What the [Technologies](#technologies) section counts for the period (the stored mentions of the vacancies with a description that was read), without what the CV names. An entry needs **3 vacancies** to be listed, and each list has at most 10 rows, the most asked first.

| List | What is in it | What to do with it |
|---|---|---|
| **Known, but not in the CV** | Anything your [profile](ai.md#stack-vs-your-cv) calls known | The easy fix: the skill is there, the word is not. Add it where it is true |
| **Not known, and not in the CV** | Technologies the profile lists as learnable or not at all | Nothing to add honestly yet: it is the [What to learn](#what-to-learn) list seen from the CV. The column says how the profile lists each |
| **Practices, soft skills and domains** | The other categories of the dictionary, in one line | Words like "CI/CD" or "mentoring": worth a look when one of them is true of you and missing |

A **blocker** of the profile is never listed as missing: you chose not to go there. The section says how many were left out.

Every row has the share of the vacancies with a description that name it, how many of them require it, and ▲ when it is [rising](#trend). The name leads to the vacancies behind the number.

### Claude's keywords

Every analysis by Claude ends with `cv_keywords`: the words of that vacancy worth having in the CV ([claude.md](claude.md)). Here they are counted over the vacancies that arrived in the period (the latest finished analysis speaks for a vacancy), spelled as the dictionary spells them when it has them, and looked up in the CV. Listed: the keywords **not in the CV** that at least **2 vacancies** gave, at most 15, the most frequent first. The line under the list says how many analyses were counted and how many frequent keywords the CV already has.

These are Claude's words about single vacancies, read against the CV it had then: a keyword stays on the list until the CV text names it.

### In the CV, hardly asked

The technologies the CV names that under **2%** of the period's described vacancies ask for, the least asked first, at most 10. It is not advice to delete: a rare skill can be the reason somebody writes to you. It says where the CV spends words the market of this period did not look for.

### The advice by Claude

Under the lists Claude says what to change in the CV: a short summary and **up to 8 changes**, each of one kind:

| Kind | What it is |
|---|---|
| `reword` | A line of the CV said in the words the vacancies use, with the new wording |
| `add` | Something true that the CV does not say: a skill the profile calls known, a fact another line already has |
| `reorder` | What to move up, because the period asks for it more than for what stands above it |
| `shorten` | What takes more room than the period gives it |

Every change says **where** in the CV it belongs, **quotes** the text it is about, gives the **advice** and the **reason** with the numbers it rests on.

- **Nothing invented.** Claude is told to use only what the CV and the profile already say, and code checks it: the quote of a change must stand in the CV as it was sent (for an `add`, in the CV or in the known list of the profile). A change that quotes anything else is **dropped**, the block says how many were, and an answer without a single valid change is a failure. The check proves where a change starts from, not that its new wording is right: read it before you use it. Nothing edits the file.
- **When**: once per finished period, at the Analytics step of the first sync after it, next to the [conclusion on what to learn](#the-conclusion-by-claude). And **on demand**: the button under the block asks now, for the period on the page and the CV as it is. An advice asked for while the period is still running is marked as written from the numbers so far, and is written again once the period is over.
- **What Claude gets**: the CV; the numbers of this section and of the period (the roles of Who is wanted, the technologies asked most with whether the CV names them, the lists above, how many of Claude's analyses of the period said apply, maybe and skip, their average match and the gaps they named most often); what the [check on the Profile page](cv.md#the-check-on-the-profile-page) found; the lists of the profile. **No vacancy text, title or company is sent.** The CV goes to Anthropic, as in the [analysis of a vacancy](claude.md#what-claude-gets).
- **The version of the CV** is stored with the advice. When the file has changed since, the block says the advice is for an older version; the button asks again.
- **Settings**: the model and the language of the [Claude settings](claude.md). The run at a sync is not counted in the daily cap and waits while the cap is reached; the button does not wait for it. Nothing is run when Claude Code is not installed or `JOB_RADAR_CLAUDE_WORKER` is off, and the block says so.
- **Stored with it**: the model, the version of the prompt and the cost Claude Code reports, in the local database only. A run that hits the usage limit is tried again at the next sync; another failure three times in all.

- **Several CVs**: the advice written by itself at the end of a period is for the **default** CV only, so a period never costs more than one run. For another CV pick it at the top of the section and press the button; its advice is stored next to the default one's and stays until you ask again. The advice says which CV it was written for, and when the default CV has been changed to another one since.

The Profile page links to the latest advice from its block about the CV.

## Titles

Who is wanted is read from the vacancy title: its **role**, its **seniority** and its **main language**. The rules are data, in `job_radar/profile/titles.yaml`, next to the [skills dictionary](skills.md#the-dictionary).

### Role

One role per title, from this list: Backend, Full-stack, Frontend, Mobile, ML / AI Engineer, Data Engineer, Data science / research, Forward Deployed, DevOps / Platform, Security, QA / Test, Automation / Integration, Architect, Solutions / sales engineering, Engineering management, Analyst, Product / project management, AI trainer / teaching, Software Engineer (general). A title no rule matches is **Other**; those titles are listed, so a rule can be added.

A title is a role phrase with a tail: `Senior Software Engineer, AI Platform (Remote)`. The tail (after a bracket, a comma, a colon, or a dash or a bar with spaces around it) names the team, the stack and the format, and must not outvote the phrase. So the rules are asked in this order, and the first answer is taken:

| Step | Rules | Asked about | Example |
|---|---|---|---|
| 1 | `strong` | the whole title | `AI Forward Deployed Engineer` is Forward Deployed, `Engineering Manager, Backend` is management |
| 2 | `normal`: the one that stands first wins | the role phrase | `AI Backend Engineer` is ML / AI, `Backend AI Engineer` is Backend |
| 3 | `weak` | the role phrase | `Python Developer (AI agents)` is Backend: a title that names only a language |
| 4 | `normal` | the whole title | `Software Engineer, AI` is ML / AI: the phrase said only "engineer" |
| 5 | `weak` | the whole title | `Software Engineer - Python` is Backend |
| 6 | `generic` | the whole title | `Staff Software Engineer` is Software Engineer (general) |

"Python Developer" is counted as Backend: that is what such a vacancy is in most cases, and the language is kept apart.

### Seniority

Intern, Junior, Middle, Senior, Lead / manager, Staff, Principal, in English and Russian wording (`Sr.`, `Middle+`, `II`, "ведущий"). A title that names several gets the highest: `Senior/Lead` is Lead. A title that names none has no seniority; it is not guessed.

### Main language

The first programming language the title names, found with the skills dictionary, also through a framework: `Django Developer` is Python, `React Developer` is JavaScript. SQL, Bash, HTML, CSS and PowerShell are never a main language.

### How to add a rule

1. Add a line to `rules:` in `job_radar/profile/titles.yaml` with the `role` (a key of `roles:`; add the role and its label there when it is new) and a `pattern`. Patterns are regular expressions matched in any case; use `\b` so a short word is not found inside a longer one.
2. Leave `strength` out unless the rule has to win wherever it stands (`strong`) or only when nothing better matched (`weak`, `generic`).
3. Add the title to `tests/profile/test_titles.py` and run `uv run pytest tests/profile`. The file is checked when it is loaded: an unknown role, strength or field, a role without a rule and a pattern that does not compile are refused.

Code: `profile/titles.py` (`parse`, `role`, `seniority`, `language`, `ROLES`, `LEVELS`).

## Charts

Charts are drawn on the server as inline SVG, by `web/charts.py` and the macros in `_charts.html`. No chart library and no script: the page works offline and without a build step, the geometry is plain Python covered by tests, and the SVG takes its colours from the same CSS as the rest of the UI.

Rules every chart follows:

- one axis, bars from one baseline, at most 24 px wide, rounded at the data end;
- one accent colour for a single series; text is never in the series colour;
- every mark has a native tooltip (`<title>`) with its label and value, and every chart has the same numbers in a table under it (the small charts of Dynamics share one table);
- a value nobody recorded is drawn as a **?**, never as an empty slot that reads as zero; a value that does not exist yet (a day to come) is left empty and its tooltip says "not yet";
- when one mark is the subject (the chosen period among its neighbours), the others are drawn quieter in the same colour; a mark that leads somewhere is a link;
- values are printed on the bars when there are 14 or fewer, otherwise only on the highest.

## Demo data

`job-radar demo` spreads its vacancies over the last three weeks and logs a decision for the ones that are not in To review, so the page has something to show in a fresh clone: start the server after `demo` and the past weeks are stored.

## Code

| Module | What it holds |
|---|---|
| `analytics/periods.py` | `Period`, the calendar arithmetic, the period setting |
| `analytics/reports.py` | The registry of sections (`SECTIONS`), `build`, `build_due`, `load` |
| `analytics/totals.py` | The Totals section: when each thing happened, the counts per period and per day |
| `analytics/dynamics.py` | The Dynamics section: the numbers of Totals over the last periods, from the stored reports; `record` writes down the size of the queue once a day |
| `analytics/vacancies.py` | The Vacancies section (live) and the list behind each of its numbers |
| `analytics/sources.py` | The Sources section (live): the first-seen rule, the rows per source and per Telegram channel |
| `analytics/ignore_reasons.py` | The Ignore reasons section (live) |
| `review/reasons.py` | One set of groups for the reasons given by hand, written by the rules and named by Claude |
| `analytics/applications.py` | The Applications section (live) |
| `analytics/calibration.py` | The Do the scores predict the answer section (live): applications by bands of the rule score, Claude's match and verdict, with the share answered |
| `analytics/cv_variants.py` | The Which CV gets answers section (live): applications by the CV that went out with each, with the share answered and the reading |
| `analytics/titles.py` | The Who is wanted section (live): the titles of a period by role, seniority and language, compared with the periods before |
| `profile/titles.py`, `profile/titles.yaml` | The rules that read a title |
| `analytics/technologies.py` | The Technologies section (live): the stored skill mentions of a period per technology, by role, with trends and pairs; the list behind each number |
| `analytics/learning.py` | The What to learn section (live): the technologies the profile lacks, ranked by demand, trend, what they would unlock and the profile level |
| `analytics/advice.py` | The conclusion by Claude for a finished period: the numbers it gets, the prompt, the stored answer |
| `analytics/cv_advice.py` | The advice by Claude on the CV: the numbers it gets, the prompt, the check of the quotes, the stored answer |
| `jobs/advice_job.py` | The one run the button of the advice starts in the background |
| `analytics/cv.py` | The Your CV against the market section (live): what the period asks for and the CV text lacks, Claude's keywords, what the CV names and the period hardly asks |
| `profile/cv.py` | The CV file read by code, and how a name is looked for in it ([cv.md](cv.md)) |
| `analytics/trends.py` | The rule of rising and falling shares, used by Who is wanted and Technologies |
| `history/sent.py` | What an application is: confirmed applications and vacancies marked applied, joined |
| `history/answers.py` | What an answer is, and which application it belongs to |
| `web/routes/analytics.py`, `web/charts.py` | The page and the chart geometry |

A section is a function `(session, period, tz) -> dict` that returns JSON-ready data, registered in `SECTIONS` with a key and a title, plus a template `_analytics_<key>.html` that draws it. `live=True` keeps it out of the stored reports; `composed=True` says a live section only reads the stored reports of the others, so the page does not mark it as counted now. Raise its `version` when a stored section counts something new. `self_contained=True` says the section needs no period before next to it (it compares itself with the periods before, or counts over all of them), so the page does not count it a second time for the period before.
