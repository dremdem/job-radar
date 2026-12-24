# Your CV

Job Radar reads your CV from Markdown files you write and keep yourself: the one file named by `JOB_RADAR_CV_PATH` in `.env`, or [several of them](#several-cvs) in the folder named by `JOB_RADAR_CV_DIR`. A CV is never copied into the database or the repository; code reads the file where it lies, every time it is needed, so an edit shows at the next page load.

| Who reads it | What for |
|---|---|
| Claude's analysis of a vacancy | The match, the gaps and the keywords ([claude.md](claude.md#what-claude-gets)) |
| Claude's conclusion on what to learn | What in the CV backs a recommendation up ([analytics.md](analytics.md#the-conclusion-by-claude)) |
| Claude's advice on the CV | What to reword, add, move or shorten, once per analytics period and on demand ([analytics.md](analytics.md#the-advice-by-claude)) |
| The check on the Profile page | This page: no model, only code |
| The analytics section **Your CV against the market** | What the vacancies of a period ask for and the CV does not name ([analytics.md](analytics.md#your-cv-against-the-market)) |

With several CVs, Claude's analysis of a vacancy reads [the CV of that vacancy](#the-cv-of-a-vacancy) and every other reader of this table the **default** one. Without either setting every reader says that no CV is configured, and nothing else changes.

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

## Several CVs

A search that covers several kinds of roles is usually run with several CVs: the same facts, another order and other words. Each one is a **variant**: a Markdown file in the folder named by `JOB_RADAR_CV_DIR`, called by its file name without `.md` (`backend.md` is the variant `backend`). You write and edit the files with your own editor, and turn them into a PDF with your own tools; Job Radar reads them where they lie, writes none of them and generates none. The database keeps only the names you mark below, never a text. Why it is built this way: [ADR 0003](adr/0003-several-cvs.md).

What is read:

- Every `*.md` file directly in the folder, except `README.md` and hidden files. Subfolders are not read.
- `JOB_RADAR_CV_PATH` keeps working. Alone, it is the only variant. With a folder, its file is a variant too, wherever it lies; a file of the folder with the same name is then left out.
- With one variant nothing changes: the block is **Your CV**, as above.

With two or more the block is **Your CVs**: a table of the variants (words, when changed, version, how many rules of the check are fine), and under it each variant with its own check and its own comparison with the profile. Three marks are chosen there and saved with one **Save** (stored in `app_settings` under `cv_variants`):

| Mark | What it means |
|---|---|
| **Default** | The variant used when nothing says otherwise: the conclusion on what to learn, the advice on the CV, **Your CV against the market**, and a vacancy no CV is marked for. Until you choose: the file of `JOB_RADAR_CV_PATH`, without one the first by name |
| **Base** | Optional: the full record of the facts, everything in one file. Nobody is sent it; it is kept so the others can be compared with it. It may be the default too, but does not have to be |
| **Roles** | Under each CV: the roles it is written for, ticked from the roles a vacancy title is [read into](analytics.md#titles) (Backend, Data Engineer, ML / AI Engineer, Forward Deployed and so on). They decide which CV a vacancy is [suggested](#the-cv-of-a-vacancy) |

A mark that names a file that is gone (renamed, deleted) is shown as such, and the rule of the table applies until you choose again.

### Against the base

A variant is expected to select from the base and reword it, never to say more. With a base marked, every other variant lists what it has and the base does not:

- **Technologies** of the [skills dictionary](skills.md) the variant names and the base never does, looked for as in [Against the profile](#against-the-profile).
- **Date ranges** of its experience that the base has nowhere. A date with a year only agrees with any month of that year: `2021 - 2024` in a variant is the base's `Mar 2021 - Jan 2024`.

It is a list to look at, not a gate: nothing is blocked and nothing is changed. A fact enters through the base, by your hand, and a variant that drifts from it is shown. Without a base there is no such check.

## The CV of a vacancy

With two or more CVs every vacancy goes with one of them. Job Radar **suggests** it and you can choose another; it never sends a CV anywhere.

The suggestion, in this order:

1. The CV marked for the **role** of the title. "Senior Data Engineer (Remote)" is read into Data Engineer, so it gets the CV ticked for Data Engineer.
2. When several are marked for that role: the one written in the **language** of the vacancy (a CV mostly in Cyrillic for a vacancy mostly in Cyrillic, title and description together); then the default one if it is among them; then the first by name.
3. When none is marked for the role: the **default** one.

On the card of a vacancy, the block **Claude** shows **CV for this vacancy** with the suggested one and the reason. Choosing another one there is remembered on the vacancy (`opportunities.cv_variant`); choosing the suggested one again forgets it, so a later change of the marks reaches the vacancy. A choice whose file is gone is shown as such, and the suggestion is used.

What it changes:

- **Claude's analysis** of the vacancy, and the chat about it, read the CV in effect at that moment. Analyses queued automatically use the suggestion. The run stores the name of the variant and the version of the file (`claude_analyses.cv_variant`, `cv_version`), so a match can always say which text it is about.
- **A match belongs to a vacancy and a CV.** When the latest analysis read another CV than the one the vacancy goes with now, the card says so, and the queue adds it to the line of the verdict (`Claude: maybe · 70% · CV: data, now backend`). Changing the CV never starts a run by itself: a run costs, so **Analyze again** is yours to press.
- An analysis made before there were variants has no name stored; it read the default CV and counts as such.

## What went out with an application

Job Radar never sends a CV: you do, outside it. What it does is remember which one it was.

- Marking a vacancy **Applied** (the button, the key, or an *applied* event added by hand) records the CV in effect for the vacancy at that moment: its name and the version of its file (`opportunities.cv_sent`, `cv_sent_version`). It asks nothing and adds no step. This holds with a single CV too: the version says which edition of the file went out.
- An *applied* event dated more than a day back records the name only: the file may have changed since, so no version is claimed.
- An application Job Radar learned about by itself (a confirmation mail, an hh.ru notice) has no CV recorded. It is shown and counted as **unknown**, never guessed.
- **Undo** of the mark forgets the record. Marking an applied vacancy again does not overwrite it.
- When two vacancies are merged as duplicates, the one that stays keeps its own record, or takes the other's when it has none. The same goes for the CV chosen on the card.

With two or more CVs the card of an applied vacancy shows **CV sent** at the top of its history, with the version recorded, and lets you correct it: pick another CV or *unknown*. A correction keeps no version, because nothing says which edition it was. The other applied vacancies of the company, and the *applied* lines of the company history that belong to a vacancy, show their CV the same way (`CV: backend`). A recorded CV whose file is gone stays in the record under its name.

With several CVs, [Your CV against the market](analytics.md#your-cv-against-the-market) and Claude's advice under it are shown for the default one, and for any other you pick there.

What the record is for:

- [Which CV gets answers](analytics.md#which-cv-gets-answers) on the Analytics page counts the applications by the CV sent, with what came back.
- [Applications of the period](analytics.md#by-the-cv-sent) shows the CV of each application.
- [Do the scores predict the answer](analytics.md#what-is-counted) takes Claude's match from the analysis that read the CV sent.

## Code

| Module | What it holds |
|---|---|
| `profile/cv.py` | `Cv` (the file, its text and version), `load`, the rules of the check (`check`), the comparison with the profile (`against_profile`) |
| `profile/variants.py` | The variants (`found`), the marks of the Profile page (`Marks`, `load_marks`, `save_marks`), the default one (`default`, `in_effect`), the ones marked for a role (`tagged`) and the check against the base (`beyond`) |
| `review/cv.py` | The CV of one vacancy: `suggest`, the `Choice` in effect (`of`), `choose`, and which CV a stored analysis read (`made_with`) |
| `web/routes/claude.py`, `_claude_section.html` | The choice on the card (`POST /opportunities/{id}/cv`) |
| `web/routes/settings.py`, `profile.html` | The Profile page with the block |
