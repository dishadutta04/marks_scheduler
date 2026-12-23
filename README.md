#  — Exam Marks Upload Window Scheduler

A working prototype of an automated marks-upload window scheduling system built for the MyKawach assessment. All school data (settings, deadlines, holidays, weekly off-days, teachers, and exam datesheets) can be configured directly from the **web front end** — manually, via **bulk CSV import**, or via **JSON workspace import/export** — with local SQLite persistence.

## Key Features

- **Full Front-End Data Configuration**:
  - Click **`+ Configure Data`** in the header (or the **`Configure Data`** tab) to add, edit, duplicate, or delete teachers, holidays, exam datesheet entries, and scheduler rules.
  - **Bulk CSV Import** for Exams, Teachers, and Holidays with downloadable sample templates, `.csv` file upload or paste, *Append / Replace* modes, optional auto-creation of missing teachers, and per-row validation error reporting.
  - **JSON Workspace Export / Import** to back up and restore your complete configuration (settings + teachers + holidays + exams).
  - **Start Blank** option (*Clear Exams Only* or *Clear Everything*) to enter your own school dataset from scratch without editing code.
  - **Rapid Multi-Section Entry**: *Duplicate* button on every exam row and *Save & Add Another Section* inside the exam modal, plus inline `+ New Teacher` creation.
- **Holiday & Non-Working Day Awareness**: Configurable school holiday calendar and weekly off-day toggles (default Mon–Sat working with Sunday off; switch to Mon–Fri in one click). Active upload days never land on holidays or off-days.
- **Teacher Workload & Overlap Control**: Same-teacher, same-subject assignments automatically overlap when combined active students stay within `max_overlap_students` (default `80`), and separate cleanly into distinct waves when exceeded. Same-teacher different-subject overlap is also separated by default (configurable toggle).
- **Per-Subject Day Limits**: Honors individual `max_allowed_days` (and optional `min_allowed_days` / daily script capacity floor) for every exam entry.
- **Preferred Deadline + Controlled Compression**: Attempts full `max_allowed_days` first across 4 scheduling heuristics; if tight, applies minimal targeted compression before ever flagging infeasibility.
- **No Invalid Schedules + Actionable Conflicts**: When a preferred deadline is impossible, the system explicitly returns `DEADLINE_UNACHIEVABLE`, explains every conflict and binding constraint, and computes exact What-If fixes with one-click apply buttons.
- **Multiple Interactive Views**:
  - **Class-Section View** with inline `"Why?"` step-by-step decision explanations
  - **Teacher View** with peak concurrent student load vs. threshold meter bars
  - **Calendar / Gantt Timeline** with holiday shading, exam markers, preferred deadline line, and a **Teacher Daily Load Heatmap** toggle
- **CSV Export & SQLite Persistence**: Download the generated schedule as CSV; all edits persist in `scheduler.db`.
- **Zero Paid APIs / Zero External Build Step**: Pure Python standard-library scheduling core, FastAPI + SQLite backend, and a zero-CDN HTML/CSS/JS frontend served directly by FastAPI.

## Built-in Evaluation Scenarios

Use the scenario dropdown in the top header to explore all three cases immediately (or switch to your own data via `+ Configure Data`):

1. **Balanced Pre-Board Exams (Achievable)** — 12 exams across `9-A`, `9-B`, `10-A`, `10-B`, `10-C` with Makar Sankranti (`2027-01-14`) and Republic Day (`2027-01-26`).
2. **Tight Deadline — Auto-Compression (Achievable)** — Demonstrates Stage 2 compression trimming flexible windows (`5d → 3d` / `5d → 4d`) to hit `2027-01-22`.
3. **Unachievable Deadline (Conflict Diagnosis)** — Demonstrates Stage 3 failure handling with a strict 70-student threshold, Sat/Sun off, and a 2-day holiday block, returning `DEADLINE_UNACHIEVABLE`, conflict diagnostics, and one-click What-If resolutions.

## Tech Stack

- **Backend**: Python 3.9+, FastAPI, Pydantic v2, Uvicorn
- **Core Engine**: Pure Python standard library (`app/scheduler.py`)
- **Database**: SQLite3 (`scheduler.db`, auto-created and seeded on first run)
- **Frontend**: Responsive HTML5, CSS3, Vanilla JavaScript (served by FastAPI, zero Node/npm required)
- **Tests**: Python `unittest` (also compatible with `pytest`)

## Setup & Execution

### 1. Create a Virtual Environment & Install Dependencies
```bash
cd mykawach_marks_scheduler
python -m venv .venv

# Windows (PowerShell)
.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Run the Application
```bash
python run.py
```
Or directly with Uvicorn:
```bash
uvicorn app.main:app --reload
```
Then open:
- **Web UI**: `http://127.0.0.1:8000`
- **Interactive API Docs (Swagger)**: `http://127.0.0.1:8000/docs`

> Note: Always open the UI via `http://127.0.0.1:8000` after starting `python run.py` rather than double-clicking `static/index.html`.

### 3. Run Automated Tests
```bash
python -m unittest discover -s tests -v
```

## Key API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/health` | Health check |
| `GET` | `/api/state` | Full UI bootstrap state (config, teachers, holidays, exams, schedule) |
| `POST` | `/api/scenarios/load` | Load one of the 3 built-in scenarios |
| `POST` | `/api/data/clear` | Wipe `exams_only` or `all` data to start blank from the UI |
| `GET` / `POST` | `/api/data/export-json` · `/api/data/import-json` | Full JSON workspace backup and restore |
| `GET` | `/api/import/template/{kind}` | Download CSV template (`teachers`, `holidays`, or `exams`) |
| `POST` | `/api/import/csv/{kind}` | Bulk import CSV (`append` or `replace`) with per-row validation |
| `GET` / `POST` | `/api/schedule` · `/api/schedule/generate` | Compute current schedule & conflict report |
| `GET` | `/api/schedule/export-csv` | Download schedule and decision summaries as CSV |
| `PUT` | `/api/config` | Update deadline, threshold, weekly offs, and rule toggles |
| `GET/POST/PUT/DELETE` | `/api/teachers` | Manage teachers / examiners (delete blocked while exams assigned) |
| `GET/POST/PUT/DELETE` | `/api/holidays` | Manage school holiday dates |
| `GET/POST/PUT/DELETE` | `/api/exams` | Manage exam datesheet entries |

## Technical Approach Summary

For the complete algorithmic breakdown, constraint matrix, exact skipping logic, and complexity analysis, see [`ALGORITHM.md`](ALGORITHM.md).
