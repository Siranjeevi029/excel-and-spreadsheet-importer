# Employee Data Agent

An autonomous agent that takes a single natural-language instruction, decides which
tools it needs, and executes a real-world workflow: generate sample employee data,
open real Microsoft Excel and import it, save the workbook, create a Google Sheet via
the Sheets API, import the same data, and verify both imports against ground truth.

The agent is built on **LangGraph** (plan → execute → verify → reflect → report) with
**Groq's `openai/gpt-oss-120b`** doing the reasoning and tool selection. Tools are not
hardcoded into a linear script — the model is given a registry of tool schemas and
decides at runtime which ones the request actually needs (see "Dynamic tool selection"
below).

Every LLM call (including its reasoning/chain-of-thought), every tool call, every retry,
and every node transition is written to a per-run trace file so the whole execution is
auditable after the fact.

## Requirements

- Windows, with Python 3.11+
- Microsoft Excel installed (for the `com` backend — real Excel automation)
- A Groq API key
- A Google Cloud project with the Sheets API and Drive API enabled, plus an OAuth
  **Desktop app** client

## Setup

1. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

2. **Configure credentials.** Copy `.env.example` to `.env` at the project root and fill
   it in:
   ```bash
   cp .env.example .env
   ```
   Then edit `.env`:
   - `GROQ_API_KEYS` — comma-separated Groq API key(s) from https://console.groq.com/keys.
     Multiple keys let the agent rotate automatically on rate-limit errors. (You can
     also use `GROQ_API_KEY_1`, `GROQ_API_KEY_2`, ... if that's easier to paste.)
   - `GOOGLE_OAUTH_CLIENT_SECRETS` — path to a Google OAuth **Desktop app** client JSON.
     To create one: [Google Cloud Console](https://console.cloud.google.com/) → new
     project → enable **Google Sheets API** and **Google Drive API** → **APIs &
     Services → Credentials** → **Create OAuth client ID** → type **Desktop app** →
     download the JSON → save it at `secrets/client_secret.json`. On the **OAuth
     consent screen**, add your own Google account under **Audience → Test users**
     (the app stays in Testing mode — no Google review needed for personal use).

   `.env` and `secrets/` are both gitignored; nothing in them is ever committed.

3. **First run** will open a browser once for Google consent and cache the resulting
   token at `secrets/token.json`. Subsequent runs are silent.

## Usage

```bash
python -m agent "Create a sample employee CSV and import it into Excel and Google Sheets."
```

The agent will:
1. Print its plan (which tools it intends to call and why).
2. Generate a CSV of ≥20 realistic employee rows.
3. Launch real Excel via COM automation, import the CSV, save it as `.xlsx`.
4. Create a new Google Sheet via the Sheets API and import the same data.
5. Independently re-read both the saved workbook and the live Sheet to verify the
   data actually landed correctly (not just trusting the model's say-so).
6. Print a per-step success/failure table and write a full trace to `traces/<run_id>/`.

### Example prompts

```bash
python -m agent "Create a sample employee CSV and import it into Excel and Google Sheets."
python -m agent "Generate 50 employees with a Job Title column, save as XLSX, and push to Google Sheets."
python -m agent "Just make the employee CSV and open it in Excel — skip Google Sheets."
python -m agent "Redo the last run but with 30 rows."
```

The third prompt is a useful sanity check: the agent should call only
`generate_employee_csv` and `excel_import_csv` — never `gsheets_create_and_import` —
proving tool selection is genuinely dynamic rather than a fixed pipeline.

## Architecture

```
agent/
  cli.py           entry point — live progress lines, final summary tables
  config.py        pydantic-settings config, loads .env
  llm.py           direct Groq SDK wrapper (key rotation, trace capture)
  registry.py      @tool decorator: pydantic model -> OpenAI tool schema
  retry.py         retry-with-backoff wrapper, traced per attempt
  tracing.py       JSONL span writer, HTML timeline, listener hooks for live progress
  logging_setup.py structlog JSON logging (traces/<run_id>/run.log)
  memory.py        cross-run history (memory/history.json)
  state.py         LangGraph state shape
  nodes.py         plan / execute / verify / reflect / report node functions
  graph.py         LangGraph StateGraph wiring
  sequence.py       sequential run/file numbering (run_0001, employees_1.csv, ...)
  mcp_server.py    exposes the same tool registry over MCP stdio
  tools/
    csv_tools.py       generate_employee_csv, convert_spreadsheet
    excel_tools.py     excel_import_csv (COM automation + openpyxl fallback)
    sheets_tools.py    gsheets_create_and_import (OAuth + Sheets API)
    verify_tools.py    verify_excel_workbook, verify_google_sheet (ground truth)
```

### Agent loop

```
START → planner → execute ⇄ (tool calls) → verify → reflect → END
                                              ↑___________|  (on failure, bounded retries)
```

- **planner** — one LLM call that produces a JSON plan (which tools, in what order,
  and why) before anything executes. Printed to the console up front.
- **execute** — a ReAct-style loop: the model is given every tool's schema and picks
  which to call, with what arguments, entirely on its own. Nothing here is hardcoded
  per-step; removing a sentence from the prompt genuinely changes what runs.
- **verify** — after execution, the saved `.xlsx` and the live Google Sheet are
  independently re-read via their own APIs and compared against the source CSV. This
  is ground truth, not the LLM being asked "did it work?".
- **reflect** — if any step failed, the error is fed back to the model so it can adjust
  (skip an unavailable service, fix arguments, etc.) up to `MAX_TOOL_RETRIES` times.

### Tracing

Every run writes `traces/<run_id>/trace.jsonl` — one JSON object per line, one per LLM
call, tool call, retry, or node transition, including token usage and (with
`LLM_INCLUDE_REASONING=true`) the model's raw reasoning content. A self-contained
`trace.html` viewer is written alongside it (open directly in a browser, no server
needed) for the demo video.

### Memory

`memory/history.json` accumulates a summary of every run (request, artifacts produced,
status). The planner reads recent history so follow-up prompts like "redo the last run
with 30 rows" have something to refer to.

### Progress updates & structured logging

The tracer exposes a listener hook fired on every span start/end/retry. The CLI
registers two listeners on top of it:
- a **live progress printer** — one line per tool/node as it actually starts and
  finishes, not just a spinner followed by a wall of tables at the end;
- a **structured (JSON) logger** (via `structlog`) writing to
  `traces/<run_id>/run.log`, independent of `trace.jsonl` — useful for grepping/log
  aggregation by field (`status`, `span_type`, `duration_ms`, ...) rather than reading
  the trace file directly.

### MCP server

The same tool registry the agent uses internally is also exposed as an MCP server, so
any MCP client (Claude Desktop, Claude Code, etc.) can call `generate_employee_csv`,
`excel_import_csv`, `gsheets_create_and_import`, and the verify tools directly:

```bash
python -m agent.mcp_server
```

Point an MCP client's config at that command (stdio transport). It's the exact same
`registry.py` — no separate reimplementation to keep in sync.

### Docker

```bash
docker build -t employee-agent .
docker run --rm -it \
  -v "$(pwd)/.env:/app/.env" \
  -v "$(pwd)/secrets:/app/secrets" \
  -v "$(pwd)/data:/data" \
  employee-agent "Create a sample employee CSV and import it into Excel and Google Sheets."
```

Excel COM automation needs real Windows + Office, which a Linux container doesn't have,
so the image defaults to `EXCEL_BACKEND=openpyxl` (headless workbook writer) —
everything else (CSV generation, Sheets import, verification, tracing) works
identically. Mount `/data` for `output/`/`traces/`/`memory/` and `/app/secrets` for
Google credentials.

## Configuration reference

See `.env.example` for every setting — LLM model/temperature/reasoning effort, Excel
backend and visibility, retry limits, output/trace directories, etc. Notable ones:

- `EXCEL_BACKEND=com` uses real Excel via `pywin32`/COM (what the assignment asks for);
  set to `openpyxl` to force the headless fallback. `com` automatically falls back to
  `openpyxl` if Excel COM automation fails for any reason (result includes
  `fallback_reason`).
- `TOOLS_ENABLED` — comma-separated allowlist of tool names the model is offered;
  leave blank to offer all registered tools.
- `GOOGLE_DRIVE_FOLDER_ID` — optional; if set to a real Drive folder ID, the created
  sheet is moved there. Leave blank to create it at Drive root.

## Tests

```bash
pytest -q
```

Covers: tool schema generation, CSV generation (row/column contracts), Excel import
(openpyxl backend directly, plus COM-failure-falls-back-to-openpyxl), Google Sheets
import (Sheets/Drive API calls mocked), the trace writer (span structure, error
capture, parent/child nesting, usage aggregation), the retry wrapper (success,
exhaustion, recovery), the MCP server (every registry tool exposed with a correct
schema, an actual tool call round-trip), and the full LangGraph graph end-to-end with a
scripted fake LLM (no network calls).

Excel COM automation and the real Google OAuth flow are Windows/credential-dependent
and are exercised by running the CLI directly rather than in the unit suite.

## Demo video shot list

1. Show `secrets/.env` and `secrets/client_secret.json` present (blur/skip the actual
   key values).
2. Run the main example prompt; narrate the printed plan as it appears.
3. Show the real Excel window opening and the workbook being saved.
4. Show the Google Sheet URL and open it to show the data.
5. Show the final verification table (both OK).
6. Open `traces/<run_id>/trace.html` and walk through a couple of spans, pointing out
   the captured reasoning content and tool arguments/results.
7. Run the "skip Google Sheets" prompt to demonstrate dynamic tool selection.
