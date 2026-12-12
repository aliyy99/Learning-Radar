# Learning Radar

Learning Radar helps teachers see **why** students get questions wrong, not just **how many** they got wrong.

The teacher uploads a worksheet and the students' handwritten papers. Learning Radar reads the solutions, checks every answer, finds the step where each wrong solution goes wrong, groups the mistakes of the whole class into kinds (for example *"adding numerators and denominators straight across"*), and suggests a short classroom activity for each kind, with follow-up questions to check that the mistake is gone.

The results are hypotheses for the teacher to review; the final decision always belongs to the teacher.

## What it does

1. **Create an assessment.** Upload the worksheet (PDF, Word, PowerPoint, a scan or a photo). The questions are read from it. If the document has no answer key, Gemini solves the questions; the teacher can check and edit every answer.
2. **Upload the papers.** Each student's paper is saved, and the solution area of every question is cut out of the page.
3. **Run the analysis.** The solutions are read with OCR, every answer is checked, and the mistakes are grouped into kinds.
4. **Review the results.**
   - **Learning map:** a student × question matrix with the status of each answer.
   - **Student page:** the evidence for each answer: what the student wrote, the first wrong step and an explanation.
   - **Teaching recommendations:** one card per kind of mistake, with the students who made it, an activity and follow-up questions that include answers.

Each answer gets one of these statuses:

| Status | Meaning |
|---|---|
| `confirmed_pattern` | The same kind of mistake appears in 2 or more questions |
| `likely_misconception` | A misunderstanding, seen in one question |
| `needs_followup` | A careless error, or a mistake whose cause is unclear |
| `unknown` | Blank or not analyzed |
| `no_issue_detected` | Correct |

## Architecture

```
React + Vite (5173)  ──/api──►  FastAPI (8000)  ──►  SQLite + page images on disk
                                     │
                                     ├──► RapidOCR          (local, CPU)
                                     ├──► Ollama · Gemma 3  (local, hard handwriting only)
                                     └──► Gemini API        (cloud, solving + analysis)
```

The **backend** is FastAPI with SQLAlchemy on SQLite. Routes are thin; the logic lives in `backend/app/services/`. An analysis runs as a background job, and the page polls its progress.

The **frontend** is a single-page app built with React 19, React Router, Tailwind CSS 4 and Recharts.

### Where each model is used

| Task | Model / tool | Runs | Code |
|---|---|---|---|
| Reading text from scans and photos | RapidOCR (PP-OCRv6 small, multilingual) | Local, CPU | `services/ocr.py` |
| Re-reading handwriting OCR is unsure about | Gemma 3 4B via Ollama (`gemma3:4b`) | Local | `services/handwriting.py` |
| Finding questions in a document | Rule-based parser | Local | `services/question_reader.py` |
| Solving questions without an answer key | Gemini | Cloud | `services/answer_solver.py` |
| Checking answers and finding the wrong step | Gemini (one request per question) | Cloud | `services/answer_analysis.py` |
| Grouping mistakes and writing activities | Gemini (one request per analysis) | Cloud | `services/answer_analysis.py` |
| Double-checking follow-up question answers | Gemini | Cloud | `services/answer_analysis.py` |

Gemini uses `gemini-4-hydrogen` first and falls back to `gemini-3.8-flash` if that fails. Both models can be changed in `backend/.env`.

### Analysis pipeline

```
paper ─► cut out each solution ─► OCR (+ Gemma if OCR confidence < 0.85)
      ─► Gemini solves questions that still have no answer
      ─► Gemini checks each question's answers (correct? first wrong step? why?)
      ─► Gemini groups all mistakes into kinds + writes an activity per kind
      ─► Gemini re-solves the follow-up questions to verify their answers
      ─► recurring kinds (2+ questions) become confirmed patterns ─► saved
```

### Project structure

```
backend/
  app/
    main.py          FastAPI app, routers, startup
    models.py        database tables
    schemas.py       API request/response models
    routes/          API endpoints
    services/        OCR, documents, Gemini, analysis, dashboard, recommendations
  requirements.txt
frontend/
  src/
    pages/           dashboard, class, assessment, answers, learning map, student, recommendations
    components/      shared UI and charts
scripts/             dev runner (starts backend + frontend together)
```

## Getting started

### Requirements

- Python 3.13 and Node.js 24 (the versions it is tested with)
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey). Analysis does not run without it.
- Optional: [Ollama](https://ollama.com) with `gemma3:4b`, for better reading of hard handwriting. Without it, OCR alone reads the papers.
- Optional: LibreOffice, to read older formats such as `.doc` and `.ppt`

### Setup

```bash
# 1. Install dependencies (Windows)
npm run setup

# On macOS / Linux, do the same by hand:
#   cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
#   cd ../frontend && npm install

# 2. Configure: copy the example and fill in your Gemini key
cp .env.example backend/.env

# 3. Optional: the local handwriting model
ollama pull gemma3:4b
```

The OCR models are downloaded automatically on first use, so the first run needs internet access.

### Run

```bash
npm run dev
```

This starts the backend on <http://localhost:8000> and the frontend on <http://localhost:5173>. The API docs are at <http://localhost:8000/docs>. Press `Ctrl+C` to stop both.

`npm test` builds the frontend as a quick check.

### Configuration (`backend/.env`)

| Variable | Default | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | (empty) | Required for solving and analysis |
| `GEMINI_MODEL` | `gemini-4-hydrogen` | Main Gemini model |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.8-flash` | Used when the main model fails |
| `HANDWRITING_MODEL` | `gemma3:4b` | Ollama model for hard handwriting; leave empty to use OCR only |
| `DATABASE_URL` | `backend/learning_radar.db` | SQLite database |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | Allowed origin (CORS) |

## Privacy

- Student names and codes are never sent to any model. Students appear as anonymous references such as `S1`.
- What students wrote and the question texts **are** sent to Gemini. On the free tier, Google may use this content to improve its products.
- Everything else (the database, page images and OCR) stays on your machine.

## License

MIT
