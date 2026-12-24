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

Code: `profile/skills.py` (`DICTIONARY`, `by_name`, `mentioned`).
