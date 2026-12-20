# SkillLoop

**Practice. Improve. Repeat.** SkillLoop is a practice app for anyone. Describe what you want to practise, optionally
add your own materials or requirements, and work through questions and exercises with **Nova, your practice coach**,
by chat or by voice.

- **Live app:** https://skillloop-ja-cpc7cjajg8fvarhx.westus2-01.azurewebsites.net (free tier, so the first load can take up to a minute)
- **Walkthrough:** [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md), a 15-minute guided tour

It isn't tied to any age, curriculum, subject, job, language or framework. There are three flexible starting paths
plus a free-text prompt:

1. **Study and test practice**: notes, syllabus, test topics, answer keys, rubrics.
2. **Interview and project practice**: resume, project documents, job description, interview instructions.
3. **Exercises and skills practice**: any topic, skill, language or framework, at your level.

> Portfolio prototype, not a production multi-user platform. Don't upload sensitive material to the public demo.

---

## Stack

| Layer | Tech |
|---|---|
| Frontend | React + TypeScript + Vite, Lucide icons, custom CSS |
| Backend | Python, FastAPI, SQLite (sessions, conversation, answers) |
| Coach | Claude API (`ANTHROPIC_MODEL`, default `claude-haiku-5-5`) |
| Retrieval | Azure AI Search (keyword + vector hybrid), OpenAI `text-embedding-3-small` embeddings, local keyword fallback |
| Voice | Azure AI Speech (speech-to-text + text-to-speech, via server proxy) |
| Python exercises | Pyodide 0.27.7 in a module Web Worker (browser only) |

## Run locally

```bash
cd skillLoop
cp .env.example .env            # add keys you have; every key is optional

# Backend
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/uvicorn app.main:app --reload --port 8000

# Frontend (second terminal)
cd frontend
npm install
npm run dev                      # http://localhost:5173 (proxies /api to :8000)
```

Single-server alternative: `cd frontend && npm run build` (writes `backend/web/`), then open
<http://localhost:8000>. FastAPI serves the built app.

With no keys at all the app still starts. The UI explains what's unavailable, and the curated Python exercises work
fully offline.

## Environment variables

| Variable | Required? | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | For AI coaching | Nova's questions, follow-ups and feedback |
| `ANTHROPIC_MODEL` | No (default `claude-haiku-5-5`) | Claude model ID |
| `ANTHROPIC_EFFORT` | No (default `low`) | `output_config.effort`; set empty for models without effort support |
| `AZURE_SEARCH_ENDPOINT` / `AZURE_SEARCH_KEY` / `AZURE_SEARCH_INDEX` | For cloud retrieval | Azure AI Search; index is created on first upload |
| `OPENAI_API_KEY` | Optional | Embeddings only (`text-embedding-3-small`) for hybrid search. **Separate key and billing from Claude.** |
| `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` | For voice | Azure Speech STT + TTS |
| `SQLITE_DB_PATH` | No | Local default `./data/skillloop.db`; on Azure `/home/data/skillloop.db` |
| `APP_SECRET` | Recommended | Signs session tokens. If unset, a temporary secret is used and sessions reset on restart |

All provider keys stay on the server. The browser only talks to `/api/*`.

## How it works

### Retrieval (RAG)

1. Uploads (PDF, TXT, Markdown; ≤5 MB each; ≤5 files) are spooled to a temp file, extracted, then the temp file is
   deleted. PDF chunks keep **page numbers**; Markdown chunks keep their **heading path**. A PDF with no extractable
   text (e.g. a scan) gets a clear error. Document text is never logged.
2. Chunks are stored in SQLite and, when configured, indexed in Azure AI Search with the session's ID.
3. Every search is **filtered by the server-issued session ID** (`session_id eq '<id>'`). Results are re-read from
   SQLite scoped to the same session, as a second check.
4. Retrieval mode is reported honestly with each turn and shown in the Sources panel:
   - **Azure AI Search (keyword + vector hybrid)** when Azure Search and `OPENAI_API_KEY` are set
   - **Azure AI Search (keyword only)** when there's no embedding key
   - **Local keyword search (fallback)** with no cloud search, or after an Azure error (labelled as such)
   - **Sampled from your uploaded materials** when a vague request ("Quiz me on this material") matches nothing,
     so Nova reads unused parts of your files instead

### Nova: a bounded, single agent

Nova is one stateful, tool-using agent. The **FastAPI backend owns session state and every limit**; the model can
only propose actions.

Each learner turn normally takes **one Claude call**:

1. The backend reads session state, the current item (with its hidden rubric and answer key) and up to 3 source
   chunks, then builds a concise prompt.
2. Claude replies by calling `record_turn`, the only tool that changes state. It *may* first call
   `search_materials` or `get_rubric_and_key`, which are typed, session-scoped and share the same chunk budget.
3. The backend **validates** the action (pydantic schema plus rules) before saving anything. Invalid output is sent
   back as a tool error, within a hard cap of 3 model calls per turn.

There's no SQL, shell, web search or arbitrary tools. Hints, retry, reveal and skip never call Claude.

| Limit (enforced server-side) | Value |
|---|---|
| Questions per session | 5 or 10 (max 10) |
| Follow-ups per question | 1 |
| Source chunks per turn | 3 (including chunks attached to the current item) |
| Claude calls per turn | 1 normally, hard cap 3 |
| Solutions | Hidden until the learner has made an attempt |

**Grounding and grading rules**
- Citations are kept only if they point at a chunk retrieved for *this* turn in *this* session. Invented or
  cross-session IDs are dropped. Items with no valid citation are labelled **AI-generated practice**.
- **Numeric answers** are marked correct only when the expected value comes from a supplied answer key (the number
  must appear in a cited chunk) or from a calculation the backend verifies with a safe arithmetic evaluator. Otherwise
  the verdict is **Can't verify**, with an explanation, whatever the model said.
- When the supplied criteria aren't enough to judge an answer, Nova says so (`not_verifiable`).
- Study and interview feedback uses the rubric: strengths, gaps, next steps.
- Multi-skill requests ("Python and SQL") become a **balanced round-robin queue**, one item at a time.

### Chat and voice

Chat and Voice are equal options before a session, and there's a switch during it. Switching keeps the same session
and conversation history.

- **Chat:** a real conversation. Ask questions, answer, request exercises and follow up, all by text. **Send**
  lets Nova decide whether your message is an answer; **Submit answer** marks it as one explicitly.
- **Voice (push-to-talk):** Nova speaks new questions and feedback through Azure text-to-speech. Tap the mic to
  record, then tap again to stop (up to 60 s). The audio is converted in the browser to 16 kHz WAV and sent to the
  server, which proxies Azure speech-to-text. The transcript appears in the text box so you can **edit it before
  sending**. Text entry stays available.
- The UI covers microphone permission, recording, transcribing and failure states. Without Speech credentials the
  app explains that voice is unavailable, and chat works as normal.

- **Hands-free (optional, in Voice mode):** turn on the **Hands-free** switch and the exchange runs like a spoken
  conversation. After Nova finishes speaking, the mic opens automatically; the browser detects when you start and stop
  talking (about 1.2 s of silence ends a turn), transcribes it, and shows the transcript with a 2.5 s countdown and
  **Send now / Edit / Discard**, so nothing is sent unchecked. Say "repeat", "hint", "skip", "next question" or
  "pause" for quick commands (handled in the browser, no Claude call). It pauses for coding exercises and at the end
  of a session. A "Mic on" pill shows whenever the microphone is open.

Hands-free mode is half-duplex: the microphone is off while Nova speaks, so you can't interrupt mid-sentence (use
**Stop Nova**). There's no full-duplex live voice. Each spoken answer is still about one Claude call plus one Azure
speech-to-text and one text-to-speech request. Best in Chrome or Edge on `localhost` or HTTPS.

### Coding practice

- **Python:** readable code editor (line numbers, Tab indents, Esc then Tab to leave), starter code, **Run** (visible
  examples) and **Submit** (all tests, including hidden ones), plus output and test results. Code runs only in your
  browser, in **Pyodide 0.27.7 inside a module Web Worker**. A run that exceeds 5 s is stopped and the worker is
  terminated and recreated.
- **Curated set:** 8 Python exercises (beginner to advanced) for dependable demos. They work without any API key.
- **AI-generated exercises** are validated (function name, starter code and solution define the function, at least one
  visible test, JSON-safe test data). An invalid exercise is replaced by a curated one, with a note.
- **Other languages and frameworks** (JavaScript, TypeScript, React, SQL, Go, …): submit code for a **rubric-based AI
  review**. The UI states clearly that this code is **not executed**.
- The FastAPI server never executes user code: no `exec`, `eval`, `subprocess` or shell. A test enforces this.

## Tests and evaluation

No test or eval makes a network call or a paid API call. Claude is replaced by a scripted fake, and Azure by
`httpx.MockTransport`.

```bash
cd backend
.venv/bin/python -m pytest -q          # unit + API tests
.venv/bin/python -m evals.run_eval     # offline evaluation set → evals/results.json
```

Test coverage:
- **Session isolation:** signed tokens, scoped storage, scoped search, Azure `session_id` filters, clearing data.
- **Citations:** page and heading preservation, fabricated or cross-session citations dropped, ≤3 chunks per turn.
- **Answer evaluation:** numeric verification, action validation and retries, follow-up and question caps, refusals.
- **Python exercises:** the browser harness (`frontend/src/workers/harness.py`) run against every curated solution,
  stdout and error reporting, generated-exercise validation, hidden solutions.

The **evaluation set** (`backend/evals/eval_set.json`) covers four scenarios: study practice with your own material
and an answer key, interview practice with a resume, job description and project notes, a multi-skill exercise request
(Python + SQL), and general practice with no documents. It drives the real app with a deliberately overconfident
scripted model, so it measures the **backend's grounding and guardrails**, not the quality of Claude's writing.

Measured on 2026-12-20: **52/52 tests passed**; **38/38 eval checks passed** across the 4 scenarios.

A headless-Chrome check also confirmed the Pyodide worker in a real browser:
- Pyodide loaded and the visible tests ran.
- An infinite loop was stopped at 5 s and the worker restarted.
- Submit graded 4/4.

## Privacy and limitations

- Each session gets a random, server-issued ID (HMAC-signed with `APP_SECRET`), kept in the browser's
  `sessionStorage`. There are no accounts.
- **Clear session and delete my materials** removes the session's indexed Azure chunks, stored chunks, answers,
  feedback and messages. Starting a new loop clears the previous session too.
- File type and size limits apply; temporary upload files are deleted after extraction; document text isn't logged.
- Grading is only as reliable as the supplied material and criteria. Without an answer key or rubric, Nova's
  judgement is labelled accordingly and numeric answers may be "Can't verify".
- Single SQLite file and one worker: fine for a demo, not for concurrent multi-user production use.
- Pyodide loads from the jsDelivr CDN on first use (about 10 MB).

## Deploy to Azure

See **[docs/DEPLOY_AZURE.md](docs/DEPLOY_AZURE.md)**: App Service Linux **F1**, Azure AI Search **Free**,
Azure Speech **F0**, `SQLITE_DB_PATH=/home/data/skillloop.db`, one gunicorn worker. It also covers free-tier limits and
the separate billing for Claude and OpenAI embeddings.

## Before publishing

The footer's LinkedIn and GitHub links come from `frontend/src/siteConfig.ts` (already filled in). Rebuild the
frontend (`npm run build`) after changing them. A placeholder or invalid URL is shown as a plain label, never a link.

## Project layout

```
skillLoop/
├── backend/
│   ├── app/            config, db, security, ingest, retrieval, agent (Nova), evaluation, exercises, speech, main
│   ├── tests/          pytest suite (mocked providers)
│   ├── evals/          eval_set.json, run_eval.py, fixtures/
│   └── web/            built frontend (generated, git-ignored)
├── frontend/
│   ├── public/favicon.svg
│   └── src/            App, components/, lib/ (pyRunner, audio), workers/ (Pyodide worker + harness.py), siteConfig.ts
├── docs/DEPLOY_AZURE.md
└── .env.example
```
