# ADR 0003: several CVs, one chosen per vacancy

- Status: accepted, 2026-12-24
- Issue: [#108](https://github.com/dremdem/job-radar/issues/108)
- Builds on: the CV read by code and its check, the CV against the market and Claude's
  advice on it ([#107](https://github.com/dremdem/job-radar/issues/107))

## Context

Job Radar reads one CV, the Markdown file of `JOB_RADAR_CV_PATH`. Claude's analysis of a
vacancy, the conclusion on what to learn, the check of the CV and the advice on it all
read that one file. A search that covers several kinds of roles (say backend, data, AI /
forward deployed) is usually run with several CVs: the same facts, another order and other
words. Today the match % of a data vacancy is counted against the backend CV, and nothing
records which CV went out with an application, so nothing can say which one works.

Three questions had to be answered before any code: where the variants live, how they
stay in step with each other, and what a match means once there are several.

## Decision

### 1. Files are the source of truth

A **variant** is a Markdown file in the folder `JOB_RADAR_CV_DIR`; its name is the file
name without `.md`. The user writes and edits the files with their own editor, as today.
The database never holds the text of a CV: it holds only the **name** of a variant
(on a vacancy, on an analysis) and the **version** of the file (the short hash the CV
check already shows), so every stored number can say which text it was counted against.

`JOB_RADAR_CV_PATH` keeps working. Alone, it is the only variant. With a folder next to
it, it names the default variant. With one CV nothing changes anywhere.

What the files cannot say (which variant is the default, which one is the base, which
roles a variant is for) is a setting, edited on the Profile page and kept with the other
settings in `app_settings`. No new table.

Why not the database: a CV is a document the owner edits by hand and keeps under their
own version control; an editor in the app would be a worse one, and a copy in the
database would be a second truth that goes stale.

### 2. One variant may be the base; the others are checked against it

Job Radar does **not** generate variants. Each one is written by the user.

Two roles a variant can have, set apart on purpose:

- The **default** variant is the one suggested when nothing better fits a vacancy, and
  the one the sections that read "the CV" use until another is chosen.
- The **base** is the full record of the facts: everything, in one file. Nobody is sent
  it, an employer wants the relevant experience and not all of it. It is kept so the
  others can be compared with it. Marking a base is **optional**, and it is suggested for
  a vacancy only when it is also the default or carries the role of the title.

With a base marked, every other variant is expected to select from it and reword it,
never to say more. A check without a model, next to the CV check on the Profile page,
lists for each variant what the base does not have: technologies of the skills
dictionary the variant names and the base does not, and date ranges of the experience
that are not in the base. It is a list to look at, not a gate: nothing is blocked.
Without a base there is no such check and the variants are independent files.

This keeps "don't invent facts" true for CVs too: a fact enters through the base, by
the user's hand, and a variant that drifts from it is shown.

### 3. A variant is chosen per vacancy, suggested by the role

- Each variant has **role tags**, the roles the titles are already read into
  (Backend, Data Engineer, ML / AI Engineer, Forward Deployed and so on).
- The **suggested** variant of a vacancy is the one tagged with the role of its title;
  without one, the default.
- The vacancy card shows the variant and lets the user choose another. The choice is
  stored on the vacancy (`opportunities.cv_variant`; empty means "as suggested").
- Claude's analysis runs against the variant in effect and **stores its name and
  version** on the analysis. Automatic analyses use the suggestion.

### 4. A match belongs to a vacancy and a variant

The match % and the verdict are an answer about one vacancy and one text. So:

- The queue shows the latest analysis, as today. When it was made with another variant
  than the one now in effect, the badge says so and offers a new analysis. Changing the
  variant never starts a run by itself: a run costs, the user decides.
- Analyses made before this change have no variant; they count as made with the default
  one, which is what they were.
- "Do the scores predict the answer" counts an application with the match of the
  analysis made with the variant that was sent; an application whose only analysis used
  another variant is left out of the match and verdict tables and counted as such.

### 5. The application remembers what was sent

Job Radar never sends a CV. "Sent" is what the user did outside it, so:

- Marking a vacancy **Applied** records the variant in effect at that moment, with its
  version, on the vacancy (`cv_sent`, `cv_sent_version`) and in the Applied event of its
  history. It adds no step to the action; the variant can be corrected afterwards in the
  history of the vacancy.
- An application known only from mail, with no vacancy behind it, has no variant and is
  counted as "unknown".

### 6. Analytics per variant

- **Applications of the period** and the funnel can be split by the variant sent:
  applications, answered, interview. A variant with fewer than **25 applications** shows
  "not enough data" instead of shares, and a difference under two times is not called a
  difference.
- The **CV check**, **Your CV against the market** and **Claude's advice** get a
  selector of the variant. The advice written by itself at the end of a period is for
  the default variant only; any other is asked for with the button.

## Not in this decision

Each is its own issue, later:

- a variant written by a model for one vacancy (it needs the rule "only from the base"
  and a check like the one the CV advice has);
- PDF export;
- an editor for CVs in the app.

## Consequences

- One migration: `opportunities.cv_variant`, `cv_sent`, `cv_sent_version`, and
  `claude_analyses.cv_variant`, `cv_version`. All empty for what exists.
- `profile/cv.py` learns to list the variants; everything that reads "the CV" today
  reads the default one, so the existing sections keep working unchanged.
- Renaming a file renames a variant: stored names then point at nothing. The Profile
  page lists names that are stored and have no file, with the count of vacancies, so a
  rename can be seen and undone. No automatic re-linking.
- More runs of Claude only when the user asks for them (a new analysis after choosing
  another variant, advice for another variant).
- Personal data stays where it is: the files are outside the repository, the database
  is local, and nothing about the variants is written to issues or PRs.

## The order of the work

Four small PRs, each usable by itself:

1. The variants: the folder, the setting (default, base, role tags), the list on the
   Profile page with the check of each and the check against the base.
2. The choice: the suggestion, the selector on the card, the analysis that uses and
   stores the variant, the badge for a match made with another one.
3. What was sent: Applied records the variant; the history of the vacancy and of the
   company shows it.
4. Analytics: applications by variant with the minimum sample; the variant selector of
   the CV sections.

## Decided by the owner

The proposal was accepted on 2026-12-24. Three points had another answer that was as
easy to build; the first column is what was chosen.

| Point | Chosen | The other way |
|---|---|---|
| Where the default, the base and the role tags are kept | `app_settings`, edited on the Profile page | In `profile.yaml`, which can be edited by hand and survives a new database |
| Variants against the base | A check that lists what a variant has and the base does not | No check: the variants are independent files |
| Applied | Records the variant in effect, no extra step | Asks which variant was sent every time |

One change came out of the talk: the base is not the default. The full record is not
what goes out with an application, so it is an optional mark of its own (section 2).
Turning the Markdown into a PDF stays with the owner's own tools.
