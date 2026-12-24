# Skills gap report (`/skills`)

Which technologies you lack are asked for most, and which ones, once learned, would open the most vacancies. Link **Skills** in the header.

## Where the gaps come from

For every vacancy in the chosen states and period, Job Radar collects the technologies it **requires** that are not `known` in your [profile](ai.md#stack-vs-your-cv):

- **Claude's analysis** ([claude.md](claude.md)): each gap with `must_have` or `nice_to_have`;
- **the local stack check** ([ai.md](ai.md#stack-vs-your-cv)): technologies the local model found *required*.

**Names are normalised** through the stack catalogue: "PySpark" and "Apache Spark" become *Spark*, "K8s" becomes *Kubernetes*. Gaps that are not technologies go to a separate list:
- degree;
- years of experience;
- leadership / management;
- language;
- domain.

## The table

| Column | Meaning |
|---|---|
| Must-have | Vacancies that require it |
| Nice-to-have | Vacancies that list it as a plus |
| **Would unlock** | Vacancies where it is the **only** missing must-have and nothing else blocks: no language requirement, no residence restriction or hybrid / on-site found by the checks, Claude's location verdict is not a blocker, and no non-tech blocker |
| Avg score | Average score of the vacancies that require it |
| In profile | known / learnable / blocker / not listed |

Rows are sorted by *Would unlock*, then by *Must-have*. Click a column header to sort by it, and click again to flip the order. Open a row for the vacancies with their quotes.

**Best set.** Above the table, Job Radar picks the 1, 2 and 3 technologies that together unlock the most vacancies, using a greedy pick. A vacancy is unlocked when all of its missing must-haves are in the set and nothing else blocks it.

**Filters:**
- period: 30 days, 90 days or all;
- **Count:** *vacancies still open* (the default, explained below) or *all analysed*, which shows market demand across every vacancy, including ones you ignored for location or language;
- vacancies still open means To review, Interested and vacancies you ignored for a *stack* reason. Vacancies ignored for location, language or anything else are left out: learning won't open them.

**Actions** in each row set the technology's level in your profile: **known**, **learnable** or **blocker**. Moving one to *known* removes it from the gaps everywhere at once.

## The dictionary

`job_radar/profile/skills.yaml` lists everything a vacancy can ask for: technologies, practices, soft skills and domains. It describes the **market**. What **you** know is your [profile](ai.md#stack-vs-your-cv); the two are kept apart, so the dictionary can name Python and Git without making them gaps.

It is the base of the analytics of demand ([#96](https://github.com/dremdem/job-radar/issues/96)): which technologies are asked for most, what is trending, what to learn.

### Categories

| Key in the file | What goes there | A technology |
|---|---|---|
| `language` | Programming, query and markup languages | yes |
| `framework` | Frameworks and libraries | yes |
| `database` | Databases, warehouses, vector stores | yes |
| `messaging` | Queues and streams | yes |
| `api` | API styles and protocols | yes |
| `cloud` | Clouds and their services | yes |
| `devops` | Containers, CI/CD, infrastructure, monitoring tools, Git, Linux | yes |
| `data` | Data engineering and analytics tools and methods | yes |
| `ai_ml` | Machine learning, LLMs and their tools | yes |
| `testing` | Test tools and kinds of testing | yes |
| `practice` | How software is built: microservices, system design, code review | no |
| `soft_skill` | Communication, ownership, mentoring | no |
| `domain` | The business the company is in: fintech, healthcare, gaming | no |

The last three are counted apart from the technologies, so "communication" never stands next to "Kafka" in a ranking of what to learn.

### An entry

```yaml
framework:
  - Flask
  - {name: FastAPI, aliases: [Fast API], parent: Python}
  - {name: React, pattern: '\bReact(?:\.js|JS)?\b', case: true, parent: JavaScript}
```

| Field | Meaning |
|---|---|
| `name` | The canonical name: what the pages show and what the counts are kept under. An entry that is only a name can be a plain string |
| `aliases` | Other spellings. The name and the aliases are matched as whole words, in any case: `Postgres` finds PostgreSQL, `PostgreSQLish` does not |
| `pattern` | A regular expression used **instead of** the name and the aliases. For names that are also words (Go, React, Spring, Express, REST) or need context (C, R) |
| `case` | `true` when the pattern is case-sensitive. A part wrapped in `(?i:...)` stays case-insensitive |
| `what` | How a model is told what is meant, when the name alone is ambiguous. The name by default |
| `parent` | The entry it belongs to: FastAPI → Python, S3 → AWS. Has to be a name in the file |
| `gap` | `true` for the technologies the [stack check](ai.md#stack-vs-your-cv) asks the local model about when your profile lacks them, and whose names the gap report normalises to |

### The stack catalogue is a part of it

The technologies the stack check knows (Go, Kafka, Kubernetes and 40 more) are the entries marked `gap: true`. They are the same ones, with the same patterns, as before the dictionary existed: a test pins the list, so the gap checks and this report give the same answers. Basics such as Git, SQL, REST and Linux are in the dictionary and not marked, as before: nobody is asked whether a vacancy "requires Git".

### How to add an entry

1. Find the category and add a line to `job_radar/profile/skills.yaml`. Start with the name; add `aliases` for other spellings.
2. If the name is also an ordinary word, write a `pattern` that needs the capital letter or the context, and set `case: true`. Add a sentence with the false meaning to the look-alikes in `tests/profile/test_skills_dictionary.py`.
3. Run `uv run pytest tests/profile`. The file is checked when it is loaded: a name or an alias used twice, an unknown category, field or parent, and a pattern that does not compile are refused with the name of the entry.
4. Mark an entry `gap: true` only when the local model should be asked about it. This changes the gap checks, so the pinned list in the test has to change with it.

Editing the file makes every stored description due for another reading (see [Mentions](#mentions)).

Code: `profile/skills.py` (`DICTIONARY`, `by_name`, `mentioned`, `VERSION`).

## Mentions

For every stored description the app writes down which entries of the dictionary it names: one row of `opportunity_skills` per description, skill and source ([data model](data-model.md#opportunityskill)). The demand analytics count these rows; nothing is read from a description at the moment a page is opened.

### What is read

A description is cut into sections by its headings, and the section decides what a name in it means:

| Section | Headings like | What is taken |
|---|---|---|
| Requirements | Requirements, Qualifications, What you'll bring, What we expect, About you, Must have; Требования, Мы ожидаем | Every entry, as `required` |
| Nice to have | Nice to have, Bonus points, Preferred qualifications; Будет плюсом, Желательно | Every entry, as `nice_to_have` |
| About the company | About Acme, Who we are, Our mission; О компании | Only the **domain** (fintech, healthcare). The company's own stack is not what it asks of you |
| What is offered | Benefits, Perks, What we offer, Hiring process; Мы предлагаем, Условия | Nothing: "a budget for AWS certification" is not a requirement |
| Anything else | The text before the first heading, responsibilities, unknown headings | Every entry, with no statement about the need |

A sentence can say more than its section: "Go is a plus" under Requirements is `nice_to_have`, "you must know Python" in a text without headings is `required`. A sentence that says both ("Python is required, Redis is a plus") is not taken apart: neither gets a statement. When a skill is named several times the strongest statement is kept: `required`, then `nice_to_have`, then none.

A heading is a short line that is not a list item: one of the known phrases, a line that ends with a colon, or a line in Title Case. `Nice to have: Kafka, Terraform` on one line is a heading too; it covers its own line and the list right under it. A short line above a list or a paragraph that is none of these only ends an "About" section: the role usually comes next, and a wrong guess there lets more text be read, never less. It does not end "What is offered", where short lines are the benefits themselves.

No model is asked, so this is a reading of words, not of meaning: "we are moving away from PHP" counts as a mention of PHP. An empty `requirement` therefore means "named, and no more is known", never "not needed".

### Sources

| `source` | Where it comes from | `requirement` |
|---|---|---|
| `regex` | The reading above, for every entry of the dictionary | `required`, `nice_to_have` or empty |
| `local` | The local model's [stack check](ai.md#stack-vs-your-cv), for the `gap` entries your profile lacks, when the vacancy had it | `required`, `nice_to_have`, `alternative` (one of several, and you have another), `not_needed` (named, not asked of you) |
| `claude` | The gaps of Claude's [analysis](claude.md) of the vacancy: what it asks for and your CV lacks. Only the gaps that name an entry of the dictionary; the rest goes to [Unknown terms](#unknown-terms) | `required` (a must-have), `nice_to_have` |

All are kept, each in its own row. Where a count needs one answer per skill, the later source in this table wins: Claude's answer where Claude named the skill, the local model's where it was asked, the text's otherwise (`scoring_skills.resolved`).

Claude analyses a vacancy, not one text of it, so its rows are stored with the latest description of the vacancy. Claude lists only what you lack: a skill without a `claude` row is not "not required", it is simply not a gap.

### When it is stored

- **The Skills step of a sync**, after the AI analysis: every description that has no rows yet, and every one whose rows are out of date. At most 2000 descriptions per sync, the newest first, so a sync stays short; the step says how many are left.
- **`uv run job-radar skills backfill`** reads all that is due, in batches, and prints its progress. Run it once after an upgrade that brings this table, and after editing the dictionary if you do not want to wait for a few syncs. It can be stopped: the next run goes on. `--all` reads every description again.

A description is out of date when the dictionary file changed since it was read, when the local model answered about its stack after it was read, or when Claude finished an analysis of its vacancy after that. `job_snapshots.skills_version` keeps what it was read with. Reading again replaces the rows of that description; rows of other descriptions are not touched.

A new description of the same vacancy is a new snapshot with rows of its own; the rows of the older text stay with the older snapshot.

Code: `scoring/skills.py` (`sections`, `extract`, `store_pending`, `resolved`), `jobs/pipeline.py::store_skills`.

## Unknown terms

Under the gap table the Skills page lists **Not in the dictionary**: what Claude named as a gap and no entry of the dictionary matches, with the number of vacancies that ask for it and the vacancies themselves. It follows the page's period and "Count" choice, like the table above it.

This is how the dictionary grows: a term that keeps coming back gets an [entry](#how-to-add-an-entry), and from then on it is found in every description, not only where Claude saw a gap. After the edit the stored descriptions are read again (the next syncs, or `job-radar skills backfill`), and the term leaves the list.

- A gap is cut to its head, as in the table: `Temporal (workflow engine)` and `temporal: durable workflows` are one term, Temporal. A slash inside a word is a part of the name (`PL/SQL`, `CAN/LIN`), a slash with spaces around it is not.
- A gap that lists several tools (`GDAL, Rasterio, Kafka`) gives one term per tool, and only for the tools the dictionary does not know: here GDAL and Rasterio. Commas, semicolons and a slash with spaces around it part the tools.
- A gap that names one thing is known when any entry matches it, also inside its brackets: `Message brokers (Kafka)` is not a term.
- A vacancy counts once per term.
- Gaps that are not technologies (a degree, years, a language) are not listed here; they stay under "Not technologies".
- The local model is asked only about entries of the dictionary, so it never names an unknown term.

Code: `ai/skills.py` (`UnknownTerm`, `build_report`).
