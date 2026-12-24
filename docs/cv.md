# Your CV

Job Radar reads one CV: the Markdown file named by `JOB_RADAR_CV_PATH` in `.env`. It is never copied into the database or the repository; code reads the file where it lies, every time it is needed, so an edit shows at the next page load.

| Who reads it | What for |
|---|---|
| Claude's analysis of a vacancy | The match, the gaps and the keywords ([claude.md](claude.md#what-claude-gets)) |
| Claude's conclusion on what to learn | What in the CV backs a recommendation up ([analytics.md](analytics.md#the-conclusion-by-claude)) |
| Claude's advice on the CV | What to reword, add, move or shorten, once per analytics period and on demand ([analytics.md](analytics.md#the-advice-by-claude)) |
| The check on the Profile page | This page: no model, only code |
| The analytics section **Your CV against the market** | What the vacancies of a period ask for and the CV does not name ([analytics.md](analytics.md#your-cv-against-the-market)) |

Without the setting every reader says that no CV is configured, and nothing else changes.

## The check on the Profile page

`/profile` has a block **Your CV** under the form. It shows the file, its size in words, when it was changed and its **version**: the first 12 characters of the SHA-256 of the file, so two readings of the same text can be told from two versions.

The check is a list of rules. Each one is either fine or has something to look at; none of them changes anything, and none of them knows your trade: they are the mechanical part of a CV review, the part that needs no judgement.

| Rule | Fine when | Why |
|---|---|---|
| **Length** | 250 to 900 words | Under 250 a CV says too little to match a vacancy; over 900 it runs past two pages in most layouts. Links and Markdown marks are not counted |
| **Sections** | There are headings for experience, skills and education | Recruiters and their software look for these three by name. A summary is noted when it is missing but does not fail the rule |
| **Dates** | The experience has date ranges, all written one way, none ending before it starts | `2021 - 2024` next to `Mar 2019 - Jan 2021` reads as carelessness, and a parser may take only one of the two forms |
| **Numbers in bullets** | At least half of the bullets of the experience have a number | A bullet with a number says what changed ("cut the build from 40 to 6 minutes"); one without usually says only what was done. The bullets without a number are listed |
| **Repetition** | No word starts three bullets or more | Five bullets that start with "Developed" read as one |

How each rule reads the file:

- A **heading** is a Markdown heading (`#` to `######`) or a line that is nothing but bold text. Its kind comes from its words: *experience*, *employment*, *work history*, *career*; *skills*, *technologies*, *stack*, *tools*; *education*, *courses*, *certifications*; *summary*, *about*, *profile*, *objective*. The Russian words are read too.
- The **experience** is everything from an experience heading to the next heading of another kind, or to a Markdown heading of its own level or above: `## Projects` after `## Experience` ends it, a job under `###` does not. In a CV without an experience heading the whole file is read as one. Its **bullets** are the list items (`-`, `*`, `+`, `•`), a wrapped item taken as one line.
- A **date range** of the experience is two dates with a dash or "to" between them: a year, or a month and a year, or a month as a number and a year (`03/2021`); the second one may be "present", "now", "current" or "н.в.". The education is left out: it usually has years only, and that is no second way of writing dates.
- A **number** is a digit that does not belong to a name: `40%`, `6 minutes`, `$2M`, `3x`, but not `S3`, `EC2` or `k8s`. `Python 3` does count; the rule is a rough reading, which is why it lists the bullets instead of scoring them.

When Claude has written advice on the CV, the block links to the latest one and says whether the file has changed since.

## Against the profile

The same block compares the CV with the lists of the [profile](ai.md#stack-vs-your-cv):

- **Known, but not in the CV**: what the profile calls known and the text of the CV never names. These are the cheapest lines to add: the skill is there, the word is not.
- **In the CV, but not known in the profile**: technologies the CV names that the stack check would count as a gap: the ones of the [stack catalogue](ai.md#stack-vs-your-cv) that are in none of the profile's lists (−1 when a vacancy requires one), and anything the profile lists as learnable (−0.5) or as a blocker (−3). The CV has them and the score does not know it, so either the profile or the CV is behind.

A name is looked for as the dictionary looks for it in a vacancy: by the pattern of its entry, so `Postgres` in the CV counts as PostgreSQL. A name the dictionary does not have is looked for as a whole word, in any case.

## Code

| Module | What it holds |
|---|---|
| `profile/cv.py` | `Cv` (the file, its text and version), `load`, the rules of the check (`check`), the comparison with the profile (`against_profile`) |
| `web/routes/settings.py`, `profile.html` | The Profile page with the block |
