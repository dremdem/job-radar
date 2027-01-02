# Deep analysis with Claude

The local model (docs/ai.md) sorts every vacancy cheaply. For the few vacancies worth a closer look, Job Radar asks **Claude** through **Claude Code in print mode** (`claude -p`). It runs on your Claude subscription limits: no API key and no extra cost.

## How to use it

1. **One vacancy:** press **✨ Claude** in its row. It is queued at once. The button is there only when the vacancy has a description: without one there is nothing to analyze, and the row says so (open the vacancy and click the bookmarklet). A row with a finished analysis has **↻ again** to run it once more.
2. **Several:** tick them, or press **Select ≥ 6.5** to tick every row with that score or more and a description. Vacancies without a description are skipped when queued; the status says how many. On a phone, the tick is the big **Select** toggle in the row's buttons, away from the title link. While anything is ticked, a bar stays at the bottom of the screen with the count and **Analyze with Claude**, so there is no scrolling back to the top. Press it. The vacancies are queued and analyzed in the background, **4 at a time** by default (about 20–60 s each; see *Parallel analyses* below). You can keep working, reload the page or close it.
   With **Analyze new descriptions automatically** (on by default) you don't press anything: a vacancy is queued as soon as its description arrives.
3. Each finished vacancy updates its row by itself: a verdict badge (`apply` / `maybe` / `skip`), the match in %, and the analysis under **Claude**. The header shows the progress (`Claude: 2 queued, 1 running`). It checks every 3 s while something is queued and every 15 s when idle, so it notices vacancies the worker queued by itself (auto-analyze after Fill from Chrome, Descriptions or Sync) without a reload. There are no browser notifications: it all runs in the background.
4. You decide. Nothing changes the vacancy's state by itself, unless you switched on the auto-ignore rule **Claude said skip** for some reasons ([settings.md](settings.md#claude-said-skip)); "ignore with reason" stays a click away.

## What Claude gets

| Part | From |
|---|---|
| Your CV | the file in `JOB_RADAR_CV_PATH` (e.g. `~/cv/backend.md`); with [several CVs](cv.md#several-cvs), the one that goes with this vacancy ([the CV of a vacancy](cv.md#the-cv-of-a-vacancy)). The run stores which one it read |
| Your profile | known / learnable / blockers / rules from [Profile](ai.md#stack-vs-your-cv); languages and anything else about you go into `rules` |
| Fixed facts | full remote only, any timezone is fine |
| Where you live | `home` from the Profile: "I live in <home> and will not relocate"; left out when `home` is empty. The quick prompts (cover letter, questions to ask) say "remote from <home>" too |
| The vacancy | title, company, location, salary, the latest description |

Nothing from Gmail, company history or other vacancies is sent. The vacancy text and your CV go to Anthropic, as in any Claude conversation.

Claude is also asked once per finished analytics period for a conclusion on what to learn, from the numbers of the period, your profile and your CV, without any vacancy text ([analytics.md](analytics.md#the-conclusion-by-claude)). The same step asks for advice on the CV itself, from the CV, the profile and the numbers of the period, again without any vacancy text; a button on the Analytics page asks for it at any time ([analytics.md](analytics.md#the-advice-by-claude)).

## What comes back

A fixed JSON structure (`--json-schema`):

| Field | Meaning |
|---|---|
| `verdict` | `apply`, `maybe` or `skip` |
| `match` | 0–100 |
| `summary` | Two or three sentences |
| `location` | `ok` / `risk` / `blocker` with a note and a quote |
| `strengths`, `gaps`, `red_flags` | Each item with a quote from the description; a gap says whether it is must-have or nice-to-have and whether it is a blocker for you |
| `ignore_reason` | When the verdict is `skip`: the one main reason, `kind` (`location`, `work_format`, `language`, `stack`, `seniority`, `salary`, `contract`, `other`) and a 1–3 word `detail` ("EU only"); `none` otherwise |
| `questions` | What to ask the recruiter |
| `cv_keywords` | Words from the vacancy worth having in the CV |

Every quote is checked against the description, as for the local model. A quote that is not found is shown as *unverified*. The explanations are written in the language chosen in Settings (Russian by default); quotes stay as in the original.

## How it runs

- **Workers:** the server runs a pool of analysis threads; each takes the oldest queued vacancy and runs `claude -p --output-format json --json-schema … --model <model> --tools "" --strict-mcp-config --setting-sources ""`, with the prompt on stdin.
  - No tools: Claude only reads and answers. It cannot open files, run commands or go online. The vacancy text is not ours, so an analysis never gets the internet: a line planted in a description could steer it.
  - **The chat can search the web**, unless **Internet in chat** is off in Settings: its runs get `--tools WebSearch,WebFetch` (allowed without asking) and nothing else. LinkedIn and hh.ru are denied by Claude Code's own permission rules (`--disallowedTools "WebFetch(domain:linkedin.com)" "WebFetch(domain:*.linkedin.com)" …`, both forms: a bare domain does not cover `www.`), because the project never fetches them automatically. The risk that is left: a description could ask Claude to open a URL that carries something from the conversation; turn the switch off if that worries you.
  - `ANTHROPIC_API_KEY` is removed from its environment, so it never falls back to paid API billing.
  - `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` is set: `data/claude` is inside the repository, and without it Claude Code adds its own auto-memory of the repository (`MEMORY.md`) to every session. Job Radar's memory is [claude-memory.md](claude-memory.md), not those files.
  - **Parallel analyses** (Settings, 1–8, default 4) is how many run at once; a change applies without a restart. A vacancy is claimed atomically, so two threads never run the same one.
  - Chat questions have **their own thread**, outside that number: an answer never waits behind analyses.
  - The daily cap counts running analyses too, so parallel runs cannot pass it.
- **Sessions:**
  - each analysis is a Claude session (`--session-id`), kept so the vacancy chat can continue it with `--resume`;
  - Claude Code ignores `--system-prompt` on `--resume` (the session keeps the analysis' system prompt), so a chat question goes out with the chat's instructions and the current memory at the start of its message, in a `<job-radar-instructions>` block; the chat page shows only the question;
  - sessions live under `data/claude/`, apart from your own Claude Code sessions.
- **Stored:** `claude_analyses` holds state, model, session id, the answer, the error if any, the notional cost Claude reports, and the prompt version. A server restart puts unfinished vacancies back in the queue.
- **Errors:**
  - **Transient errors are retried by themselves**, up to 3 attempts with 10 s and then 30 s in between, each with a fresh session. Transient means: Claude Code could not fit its answer into the schema (`error_max_structured_output_retries`, seen once in 27 runs; the same prompt worked on the next try), a timeout, or an overloaded / rate-limited / 5xx answer.
  - **The subscription's usage limit** ("usage limit", "rate limit", "429", "too many requests") is not retried at once: the vacancy goes back to the queue and **new analyses pause for 15 minutes**; the header says until when. Running ones finish as usual.
  - A missing `claude` or an expired login fails at once.
  - A failed row shows the reason, the number of attempts and a **retry** button.

## Settings

| Where | Setting | Default |
|---|---|---|
| Settings page | Model | `sonnet` (`opus`, `haiku`) |
| Settings page | Analyses per day | 30; the rest wait in the queue until tomorrow |
| Settings page | Language of the explanations | Russian |
| Settings page | Analyze new descriptions automatically | on: every To review vacancy that gets a description (Descriptions, Fill from Chrome, the bookmarklet, Sync…) and was never analyzed is queued by the worker within seconds, no button needed; the daily cap still applies. Turning it on queues the ones already waiting |
| Settings page | Internet in chat | on: the vacancy chat may use web search and open pages, except LinkedIn and hh.ru |
| Settings page | Parallel analyses | 4 (1–8): how many run at once; more finishes the queue sooner and uses the subscription's limit sooner |
| `.env` | `JOB_RADAR_CV_PATH`, `JOB_RADAR_CV_DIR` | none: without a CV, the analysis says there is none |
| `.env` | `JOB_RADAR_CLAUDE_COMMAND` | `claude` |
| `.env` | `JOB_RADAR_CLAUDE_WORKER` | `true`; set `false` on a test server over a copy of the database, so it never runs the queue a second time |
| `.env` | `JOB_RADAR_DICTATION_SOCKET` | `~/.local/state/voice-paste/docker-transcribe.sock`: the speech-to-text service behind **🎤 Dictate** in the chat ([dictation.md](dictation.md#what-it-needs)) |

You need Claude Code installed and logged in on this machine (`claude` in a terminal, once).

## Vacancy page and chat

**Memory.** The chat keeps facts about you and skills between conversations and every analysis reads them: [claude-memory.md](claude-memory.md).

Every vacancy has its own page, `/opportunities/<id>`: the **page →** link next to the title in the queue and in the Description window. A row with a finished analysis also has **Chat with Claude →** (with the number of messages), which opens the page at the chat. It shows:
- title, company, location, salary and the source links;
- the description, with Python marked;
- the company history;
- the reasons behind the score (local checks and the local model);
- the Claude analysis, opened.

**Chat.** Below the analysis (or the **Analyze with Claude** button) you can ask Claude anything about this vacancy, e.g. "how do I answer the TensorFlow requirement?" or "write a short cover note".
- Each question continues **the same Claude session** as the analysis (or the chat-only session, see below) (`claude -p --resume <session id>`), so Claude remembers the vacancy, your CV, your profile and everything said before. A question is answered in plain text in the language chosen in Settings.
- Questions have their own background thread, so they are answered while analyses run; they don't count towards the daily cap. The page shows *thinking…* and the answer when it is ready, without a reload.
- Every message is stored in `claude_messages` and shown on every visit. Each Claude answer has a **Copy** button that puts its plain text on the clipboard in one tap. Text meant to be sent or pasted (a cover letter, a reply, an answer to an application form question, #61) Claude puts in a fenced block, shown framed in the chat; Copy then takes only that block, without the notes around it (several blocks are joined by a blank line). An answer without a block is copied whole (#54). Links in an answer (`https://…` and Markdown `[text](url)`) are clickable and open in a new tab.
- **No analysis needed** (#85). The chat is on every vacancy page, also for one without a description, like a vacancy added by hand after a recruiter wrote on Telegram. Without a finished analysis the first question starts a chat-only Claude session (a `claude_analyses` row with state `chat` and no result); its first message carries your CV and profile, the title, company, location, salary, links, the description if there is one, and what happened so far (the vacancy's events and notes, applications and rejections at the company), then your question. Later questions resume that session. A chat-only session is not an analysis: the page does not show it as one, it does not count towards the daily cap, and a description that arrives later is still analyzed. Once an analysis is finished, new questions continue the analysis session; the earlier messages stay on the page. Paste a recruiter's questions straight into the box.
- **Ctrl+Enter** (**⌘+Enter** on a Mac) sends the message, like **Ask Claude**; plain **Enter** is a new line. A second press while the message is still being sent does nothing, and an empty box is not sent.
- **🎤 Dictate** (or `M`) records from the microphone and puts the recognized text into the box; you send it yourself. It needs a speech-to-text service on the same machine and is not drawn without one: [dictation.md](dictation.md).
- **Quick prompts**. Buttons above the chat box put a ready question into it; edit it if you like, then press **Ask Claude**. The buttons never send anything themselves.

  | Button | Asks for |
  |---|---|
  | Cover letter (EN) / Сопроводительное (RU) | A cover letter for this company and vacancy, 150–200 words, based only on your CV and the vacancy text (no invented facts or numbers), plain text ready to paste |
  | Why I fit | 3–5 bullets tying your CV to the vacancy's requirements |
  | Questions to ask | What to ask the recruiter about this job |
  | Reply to recruiter (EN) | A short, polite reply to a recruiter's message (paste their message after the prompt) |
  | Find original posting | The same vacancy on the employer's own careers page or its ATS (Greenhouse, Lever, Ashby, Workable, …), for boards that hide the apply link behind a paywall, like We Work Remotely. Claude searches the web, checks that the title and company match and that the posting looks open, and gives the link and where it found it, or says it found nothing. It never applies or fills a form. Needs **Internet in chat** on |

  The prompts live in `job_radar/ai/claude/prompt.py` (`QUICK_PROMPTS`).

Sending a message keeps the panel or the page where it is and the cursor in the text box: the redraws of the chat do not scroll. The box also keeps what you type while Claude thinks: its text, cursor and focus survive every redraw of the chat and of the panel, and the text waits for its vacancy while the panel shows another one ([dictation.md](dictation.md#the-box-keeps-its-text)).

**When the answer comes** (#89). The chat checks every 3 s while a question waits. When Claude's answer (or a failure) arrives:
- the page is in front: it goes to the end of the chat with the cursor in the box, like `C`; not when the cursor is in another field, such as a note;
- the page is in the background (another tab or window): a desktop notification "Claude answered" with the vacancy title and the start of the answer ("Claude: the answer failed" for a failure); a click on it brings the tab forward at the end of the chat, cursor in the box. The tab title also gets a ✓ until the window is focused.

The browser asks for permission to notify the first time you send a question, never on page load. Notifications need a secure origin: `http://localhost` / `127.0.0.1` works, plain http on a LAN address does not (the browser refuses), and then only the ✓ in the title remains. Nothing leaves the browser: the notification is local, and only for the page that is open.
