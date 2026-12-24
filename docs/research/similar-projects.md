# Similar projects and the ideas worth taking

Research for the analytics epic ([#96](https://github.com/dremdem/job-radar/issues/96)), done in December 2026 ([#97](https://github.com/dremdem/job-radar/issues/97)).

**How it was done.** Public pages only: READMEs, product pages, help articles and reviews, listed in [Sources](#sources). No tool was installed or run, and no account was opened, so a feature is described the way its authors describe it. Star counts are rounded and were read from cached pages.

## Summary

- **Nobody does the market part.** Every project looked at answers "is this vacancy for me" and "how is my search going". None builds a periodic report on which titles and technologies are in demand in the user's own stream of vacancies, or says what to learn. The closest are one-off analyses of Hacker News "Who is hiring?" threads. This is where Job Radar can differ.
- **The search part is a solved problem.** The funnel, applications per week, time to hear back and the status mix look the same everywhere. Job Radar takes the common set and adds what it alone has the data for: sources, reasons for ignoring, and the comparison of periods.
- **Tailoring a CV per vacancy is the main feature of most tools.** Job Radar takes the cheap, checkable half (several variants, keyword coverage, which variant was sent and how it performed) and leaves generated CVs for later.
- **Three ideas outside analytics** were worth their own issues: a check that scores predict outcomes ([#109](https://github.com/dremdem/job-radar/issues/109)), a flag for applications waiting too long ([#110](https://github.com/dremdem/job-radar/issues/110)), and a repost signal ([#111](https://github.com/dremdem/job-radar/issues/111)).

## Projects

### Open source, self-hosted

| Project | What it is | What Job Radar does not have |
|---|---|---|
| [career-ops](https://github.com/santifer/career-ops) (~85k stars) | A set of Claude Code / Codex commands around Markdown files: evaluates a vacancy in blocks A–H with a 1–5 score, tailors the CV, tracks applications, a terminal dashboard | **Pattern analysis**: rejection patterns, advance rate per ATS channel, lifetime funnel. **`calibrate`**: do the scores predict real outcomes (advisory, never changes the scoring). **`upskill`**: a skills-gap analysis that names the gap after a run of rejections. A follow-up cadence with overdue applications. Repost detection as a ghost-job sign. Role archetypes detected from the vacancy. A bank of interview stories |
| [JobOps](https://github.com/Dakheera47/Job-Ops) (~4k stars) | A self-hosted dashboard: searches 10+ boards, scores 0–100 against the profile, rewrites the CV per vacancy, follows Gmail | Gmail sets the stage by itself (Interviewing, Rejected, Offer). A CV per vacancy exported to PDF. A visa sponsorship check |
| [findajob](https://github.com/brockamer/findajob) | A daily pipeline: pulls, scores with an LLM, shows a morning shortlist | A **30-day funnel** (ingested, scored, prepared, submitted, interviews). Reasons for rejecting a vacancy feed the next day's scoring. A push notification with the shortlist |
| [Resume-Matcher](https://github.com/srbhr/Resume-Matcher) (~29k stars) | CV tailoring with local or cloud models | A **master CV** that every tailored one is built from. A score out of 100 from keyword match, skills, title, section completeness and date consistency. Matched and missing keywords shown next to the CV. A check of how an ATS parses the PDF |
| [freehire](https://github.com/strelov1/freehire) | A search engine over postings crawled from employers' ATS boards, with a keyless public API, a CLI and an MCP server | An index far wider than any personal stream, with facets by region, work mode, seniority, skills and salary. A ghost-job signal. Reminders and Telegram digests |
| [JobSync](https://github.com/gsync/jobsync) | A self-hosted application tracker | Several stored resumes with a match of a chosen resume against a vacancy. Time tracking of search activity |
| [CareerForge](https://suraj-davariya.github.io/ai-job-search/docs/dashboard/charts/) | A tracker with a small dashboard | Six charts: applications per week, an activity calendar (heatmap by day), status mix, **fit distribution** (a histogram of scores of the vacancies applied to), top companies, a clickable pipeline strip |
| [job-radar on PyPI](https://pypi.org/project/job-radar/) | An unrelated CLI with the same name: ATS feeds and aggregators, keyword scoring, a CSV shortlist | Nothing for analytics. Worth knowing because of the name: this project cannot be published to PyPI as `job-radar` |

Mentioned in round-ups and not looked at closer: JobSpy (a scraping library), Dossier (a CV from profile facts only), OpenApply, job-sentinel, hiring-agent.

### Commercial trackers

| Product | What it is | What Job Radar does not have |
|---|---|---|
| [Huntr](https://huntr.co/product/job-search-metrics) | A tracker with a board, a CV builder and metrics | **Job Search Metrics**: a funnel with conversion between stages, totals (applied, interviews, contacts), a chart of application and interview dates that shows the time to hear back, applications per week. Resume versions stored per role. A keyword scanner of the CV against a vacancy. A resume checker without a vacancy: spelling, length, metrics in bullets, repetition |
| [Teal](https://intercom.help/tealhq-9a9274919b13/en/articles/9524864-using-job-matching) | A tracker and a CV builder | **Job matching**: the vacancy is cut down to responsibilities and requirements first, so benefits text does not add noise; keywords are split into hard skills, soft skills and emphasis words; each is Matched or Missing; a keyword can be ignored as irrelevant. One CV is duplicated per vacancy |
| Jobscan | An ATS keyword matcher | The same match score idea, with formatting advice per ATS |

### Market analytics

| Project | What it is | Idea |
|---|---|---|
| [HN Hiring Trends](https://www.freecodecamp.org/news/trending-developer-skills-based-on-my-analysis-of-ask-hn-whos-hiring-26c02a3ca1fd/) ([code](https://github.com/ryanwi/hiringtrends)) | Terms counted in every monthly "Who is hiring?" thread | The share of postings that mention a term, the **rank over time**, and "first time in the top N" as the event worth reporting. Families compared on one chart (server-side frameworks, databases) |

### Skills taxonomies

Checked for [#103](https://github.com/dremdem/job-radar/issues/103): is an open taxonomy worth importing instead of growing the dictionary by hand?

| Taxonomy | Size and terms | For Job Radar |
|---|---|---|
| Lightcast Open Skills | 30 000+ skills taken from postings, updated monthly, fine enough for tools and frameworks. Browsable; the API is on a contract basis, no downloadable list; the terms for free use are unclear | **No.** Cannot be vendored into a local-first app, and the licence is not clear enough for a public repository |
| ESCO | About 14 000 skills in 20+ languages, free to download | **No import.** Built for occupations across the EU; too coarse for "FastAPI vs Django" |
| O\*NET | Abilities per occupation and technology lists, free with attribution, US-centric and slow | No |

**Decision:** keep an own dictionary in a data file, as #103 describes, and grow it from the "unknown terms" list that the models produce. A few hundred entries cover backend, data and AI vacancies; a taxonomy of tens of thousands would add matching errors, not coverage. Three steps are worth copying from how the taxonomies are used: extraction, normalisation to one canonical entry ("React", "ReactJS", "React.js"), and only then counting.

## Ideas

Decision: **take** (goes into an issue now), **later** (good, not in this epic), **no**.

### Analytics and reports

| Idea | From | Value | Effort | Decision |
|---|---|---|---|---|
| Funnel with conversion between stages | Huntr, findajob, career-ops | High | Low | take: [#99](https://github.com/dremdem/job-radar/issues/99) |
| Time to hear back as a chart of application and answer dates | Huntr | High | Low | take: [#99](https://github.com/dremdem/job-radar/issues/99) |
| Advance rate per channel (which ATS or board answers) | career-ops | High | Low | take: [#100](https://github.com/dremdem/job-radar/issues/100) |
| Rejection patterns: what the rejected applications have in common | career-ops | Medium | Medium | take: [#101](https://github.com/dremdem/job-radar/issues/101) |
| Applications per week and an activity calendar | Huntr, CareerForge | Medium | Low | take: [#102](https://github.com/dremdem/job-radar/issues/102) |
| Fit distribution of the vacancies applied to | CareerForge | Medium | Low | take: [#109](https://github.com/dremdem/job-radar/issues/109) |
| Do the scores predict outcomes | career-ops | High | Medium | take: [#109](https://github.com/dremdem/job-radar/issues/109) |
| Pipeline strip that filters the list | CareerForge | Low | Low | no: the queue tabs already do it |
| Top companies applied to | CareerForge | Low | Low | no: says nothing to act on |
| Benchmarks against other people's numbers | reviews | Low | — | no: no trustworthy source, and the mix of roles differs |

### Market and skills

| Idea | From | Value | Effort | Decision |
|---|---|---|---|---|
| Share of postings per term, not a raw count | HN Hiring Trends | High | Low | take: [#105](https://github.com/dremdem/job-radar/issues/105) |
| Rank over time, and "new in the top N" as the headline | HN Hiring Trends | High | Low | take: [#105](https://github.com/dremdem/job-radar/issues/105) |
| Families on one chart (frameworks, databases, clouds) | HN Hiring Trends | Medium | Low | take: [#105](https://github.com/dremdem/job-radar/issues/105), needs the categories of [#103](https://github.com/dremdem/job-radar/issues/103) |
| Extract, normalise to a canonical entry, then count | taxonomies | High | Medium | take: [#103](https://github.com/dremdem/job-radar/issues/103) |
| Hard skills, soft skills and emphasis words as separate kinds | Teal | Medium | Low | take: [#103](https://github.com/dremdem/job-radar/issues/103) |
| Cut the vacancy to responsibilities and requirements before extracting | Teal | Medium | Medium | take: [#103](https://github.com/dremdem/job-radar/issues/103) |
| Role archetypes detected from the vacancy | career-ops | Medium | Medium | take: [#104](https://github.com/dremdem/job-radar/issues/104) |
| Name the gap after a run of rejections | career-ops | Medium | Low | take: [#106](https://github.com/dremdem/job-radar/issues/106) |
| A wider market than the own sources, from freehire's public API | freehire | Medium | Medium | later: a new source needs its own issue and a look at the API terms |
| Import a taxonomy | Lightcast, ESCO | Low | High | no, see above |

### CV

| Idea | From | Value | Effort | Decision |
|---|---|---|---|---|
| Matched and missing keywords of the CV, per vacancy and over the period | Teal, Huntr, Resume-Matcher | High | Low | take: [#107](https://github.com/dremdem/job-radar/issues/107) |
| Ignore a keyword as irrelevant | Teal | Medium | Low | take: [#107](https://github.com/dremdem/job-radar/issues/107) |
| A check without a vacancy: length, metrics in bullets, repetition, sections, dates | Huntr, Resume-Matcher | Medium | Low | take: [#107](https://github.com/dremdem/job-radar/issues/107) |
| A base CV that the variants are built from | Resume-Matcher, findajob | High | Medium | take: [#108](https://github.com/dremdem/job-radar/issues/108), a question for the ADR |
| Versions per role, a variant suggested by the archetype | Huntr, career-ops | High | Medium | take: [#108](https://github.com/dremdem/job-radar/issues/108) |
| Record the variant sent and compare answer rates, with a minimum sample | A/B testing guides | High | Low | take: [#108](https://github.com/dremdem/job-radar/issues/108) |
| A CV generated per vacancy, PDF export | most tools | Medium | High | later: already listed as "later" in #108. Risk of invented facts; needs the "only from the base CV" rule and a check |
| An ATS parse check of the PDF | Resume-Matcher | Low | Medium | later |

On comparing variants: the guides ask for 25 or more applications per variant to see a large difference, and call a gap below two times unreliable. The page must say "not enough data" below the minimum, as [#109](https://github.com/dremdem/job-radar/issues/109) does for scores.

### Everything else

| Idea | From | Value | Effort | Decision |
|---|---|---|---|---|
| Flag applications waiting too long, with a follow-up action | career-ops, freehire | High | Low | take: [#110](https://github.com/dremdem/job-radar/issues/110) |
| Repost and age as a ghost-job sign | career-ops, freehire | Medium | Medium | take: [#111](https://github.com/dremdem/job-radar/issues/111) |
| Gmail sets the stage by itself | JobOps | — | — | already there: applications and rejections come from mail |
| Reasons for rejecting feed the scoring | findajob | — | — | already there: reasons, auto-ignore by reason, Claude's memory |
| A digest of the period's report pushed to the phone | findajob, freehire | Medium | Medium | later: Telegram is read-only by the project rules, so it needs another channel and its own decision |
| A bank of interview stories | career-ops | Medium | Medium | later: not analytics |
| Visa sponsorship check | JobOps, career-ops | Low | Low | no: the location and residence checks cover the need |
| Auto-apply, form filling | AIHawk, ApplyPilot, FormFilla | — | — | no: against the "human in the loop" rule |

## Sources

- career-ops: <https://github.com/santifer/career-ops>
- JobOps: <https://github.com/Dakheera47/Job-Ops>
- findajob: <https://github.com/brockamer/findajob>
- Resume-Matcher: <https://github.com/srbhr/Resume-Matcher>
- freehire: <https://github.com/strelov1/freehire>, <https://www.opensourcealternatives.to/item/freehire>
- JobSync: <https://github.com/gsync/jobsync>
- CareerForge charts: <https://suraj-davariya.github.io/ai-job-search/docs/dashboard/charts/>
- job-radar on PyPI: <https://pypi.org/project/job-radar/>
- Huntr metrics: <https://huntr.co/product/job-search-metrics>; Huntr's own comparison with Teal: <https://huntr.co/blog/huntr-vs-teal>
- Teal job matching: <https://intercom.help/tealhq-9a9274919b13/en/articles/9524864-using-job-matching>
- HN Hiring Trends: <https://www.freecodecamp.org/news/trending-developer-skills-based-on-my-analysis-of-ask-hn-whos-hiring-26c02a3ca1fd/>, <https://github.com/ryanwi/hiringtrends>
- Taxonomies: <https://lightcast.io/open-skills/faqs>, <https://jobspipe.dev/blog/skills-taxonomy> (a vendor's overview)
- Testing CV versions: <https://resumegeni.com/blog/ab-testing-your-resume>
- A round-up of repositories: <https://pub.towardsai.net/github-repos-job-search-claude-code-codex-4a0db1e33e2f>
