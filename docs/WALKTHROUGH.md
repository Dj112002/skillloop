# Try it yourself: step-by-step walkthrough (about 15 minutes)

- Live app: https://skillloop-ja-cpc7cjajg8fvarhx.westus2-01.azurewebsites.net
- Code: https://github.com/Dj112002/skillloop

## What this app does

SkillLoop is a practice app with an AI coach called **Nova**. You say what you want to practise (or upload your
notes, a resume or a job description), and Nova asks one question at a time, gives feedback with strengths, gaps
and next steps, and ends with a short summary. You can type or talk. Python exercises run inside your browser.

It isn't tied to any age, school subject, job or language. The same three paths work for a school quiz, a job
interview or coding practice.

## Before you start

**On the live site:**

- **The first load can take up to a minute.** The site runs on Azure's free tier, which sleeps when nobody has used
  it for a while.
- Everything is already set up there: Nova, cloud search and voice.
- Sample files to upload are in the repo at
  [`backend/evals/fixtures/`](https://github.com/Dj112002/skillloop/tree/main/backend/evals/fixtures). Download the
  ones a step mentions.

**Or run it locally** (needs Python 3.11+ and Node 18+):

```bash
cp .env.example .env              # then add your keys (see below)
cd backend && python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cd ../frontend && npm install && npm run build
cd ../backend && uvicorn app.main:app --port 8000
```

Open http://localhost:8000.

**Keys:** everything except the Python exercises needs at least an Anthropic API key (`ANTHROPIC_API_KEY`) in
`.env`. The others are optional:

| Key | What it adds | Without it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Nova (Claude Haiku) | Only the curated Python exercises work |
| `AZURE_SEARCH_*` + `OPENAI_API_KEY` | Cloud search over your files | A built-in keyword search is used, and labelled as such |
| `AZURE_SPEECH_*` | Voice mode | Voice is shown as unavailable; chat still works |

**Good to know:**

- Each answer you send is about **one Claude call**, so expect a 2–6 second wait.
- Use **Chrome or Edge** for voice. The browser will ask for microphone permission.
- Sample files to upload are in `backend/evals/fixtures/` (study notes, an answer key, a resume, a job
  description and project notes). They're made up for testing.
- Please don't upload anything sensitive. Files stay in this session only, and you can delete them at any time.

## Step 1: The start screen

You'll see three paths:

1. **Study and test practice:** notes, a syllabus, answer keys or marking rubrics.
2. **Interview and project practice:** a resume, project docs or a job description.
3. **Exercises and skills practice:** a topic, skill, language or framework.

Below them is **What would you like to practise?** with example requests you can click, then **Chat / Voice**,
**Difficulty** and **Session length** (5 or 10 questions).

## Step 2: Practise from your own notes (about 4 minutes)

1. Pick **Study and test practice**.
2. Under **Upload materials**, add `study_notes.md` and `answer_key.md` from `backend/evals/fixtures/`.
3. In the text box, type `Quiz me on this material`. Choose **Beginner**, **5 questions**, **Chat**.
4. Click **Start practising**.

What to look at:

- **The question card** says whether a question is based on your files or is **AI-generated practice**.
- **The Sources panel** on the right shows which file and section a question came from, and which search was used.
  Nova only cites parts of your files it actually looked up.
- **Answer a maths question wrong on purpose.** For example, if asked for the percentage change from 80 to 100,
  answer `20%`. Numbers are checked by the app itself against your answer key or a worked calculation, not only by
  the AI. If neither exists, the result says it **can't be verified** instead of guessing.
- Try **Hint**, **Skip** and **Reveal solution** (available after your first attempt).

## Step 3: A mock interview (about 4 minutes)

1. Click **Home** at the top, then **Clear it** to discard the first session (or start a new one directly).
2. Pick **Interview and project practice** and upload `resume.txt` and `job_description.md`.
3. Type `Mock interview for this role using my resume` and start.

Nova asks questions tied to the resume and the job, then grades your answer against a rubric (structure,
specificity, impact, technical accuracy) and suggests a stronger outline. A short answer like
`I worked on a team project` gets a follow-up question asking for detail. Nova asks at most one follow-up per
question.

## Step 4: Coding exercises (about 3 minutes)

1. Start a new session with **Exercises and skills practice**.
2. Type `Create 3 Python exercises on lists at beginner level`, or tick
   **Use the curated Python exercise set** (works even without an AI key).
3. On a Python exercise, write code in the editor and click **Run** (checks the visible examples), then **Submit**
   (runs every test).

Things to try:

- **An infinite loop:** add `while True: pass` and click Run. It stops after about 5 seconds and the Python
  engine restarts. Your code runs in your browser only, never on the server.
- **Other languages** (JavaScript, SQL and so on) get a written review against a rubric, clearly marked
  **not executed**.

## Step 5: Voice and hands-free (about 3 minutes)

1. In any session, switch to **Voice** at the top.
2. **Push-to-talk:** tap the mic, speak, tap again. The transcript appears in the text box so you can fix it before
   sending. Nova reads its replies aloud.
3. **Hands-free:** turn on the **Hands-free** switch. Now it works like a conversation:
   - Nova speaks, then the mic opens by itself (a **Mic on** label shows).
   - Answer, then pause. After about a second of silence your words appear with a short countdown and
     **Send now / Edit / Discard**, so nothing is sent unchecked.
   - Say **"repeat"**, **"hint"**, **"skip"**, **"next question"** or **"pause"** for quick commands.
   - The mic is off while Nova talks. To cut Nova off, click **Stop Nova**.

## Step 6: The summary and clearing your data

- After the last question, Nova shows a **summary**: what went well, what to work on and suggested next steps.
- Click **Clear session and delete my materials** (top right). Your files, answers and messages are deleted,
  including from the cloud search index if it was used.

## Good to know

- **Sessions are private to your browser tab.** Each one has a random, signed ID, and every lookup is limited to
  that session.
- **Fallbacks are labelled.** If cloud search or the AI is unavailable, the app says what it used instead and never
  claims otherwise.
- **Limits:** at most 10 questions per session, one follow-up per question and three file excerpts per turn. These
  keep answers focused and costs low.
