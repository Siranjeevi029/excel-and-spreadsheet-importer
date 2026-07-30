from __future__ import annotations

import csv
from pathlib import Path

from pydantic import BaseModel, Field

from agent.registry import registry


class VerifyExcelWorkbookArgs(BaseModel):
    xlsx_path: str = Field(description="Path to the .xlsx workbook to verify.")
    expected_csv_path: str | None = Field(
        default=None, description="If given, compares row/header count against this source CSV."
    )


class VerifyGoogleSheetArgs(BaseModel):
    spreadsheet_id: str = Field(description="The Google Sheet's spreadsheetId to verify.")
    expected_csv_path: str | None = Field(
        default=None, description="If given, compares row/header count against this source CSV."
    )


def _csv_shape(path: Path) -> tuple[int, int]:
    with path.open(encoding="utf-8") as f:
        rows = list(csv.reader(f))
    return len(rows), (len(rows[0]) if rows else 0)


def verify_excel_workbook(xlsx_path: str, expected_csv_path: str | None = None) -> dict:
    from openpyxl import load_workbook

    path = Path(xlsx_path)
    if not path.exists():
        return {"success": False, "error": f"Workbook not found: {path}"}

    wb = load_workbook(path, read_only=True)
    ws = wb.active
    rows = ws.max_row
    cols = ws.max_column
    header = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]

    result = {"success": True, "path": str(path), "rows": rows, "columns": cols, "header": header}

    if expected_csv_path:
        exp_rows, exp_cols = _csv_shape(Path(expected_csv_path))
        result["matches_source"] = rows == exp_rows and cols == exp_cols
        result["expected_rows"] = exp_rows
        result["expected_columns"] = exp_cols

    return result


def verify_google_sheet(spreadsheet_id: str, expected_csv_path: str | None = None) -> dict:
    from googleapiclient.discovery import build

    from agent.config import load_settings
    from agent.tools.sheets_tools import _get_credentials

    settings = load_settings()
    creds = _get_credentials(settings)
    sheets = build("sheets", "v4", credentials=creds)

    resp = sheets.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range="A1:ZZ100000"
    ).execute()
    values = resp.get("values", [])
    rows = len(values)
    cols = max((len(r) for r in values), default=0)
    header = values[0] if values else []

    result = {
        "success": True,
        "spreadsheet_id": spreadsheet_id,
        "url": f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit",
        "rows": rows,
        "columns": cols,
        "header": header,
    }

    if expected_csv_path:
        exp_rows, exp_cols = _csv_shape(Path(expected_csv_path))
        result["matches_source"] = rows == exp_rows and cols == exp_cols
        result["expected_rows"] = exp_rows
        result["expected_columns"] = exp_cols

    return result


registry.register(
    "verify_excel_workbook",
    "Reopen a saved .xlsx workbook and report its actual row/column counts and header, "
    "optionally comparing against the source CSV. Use this to confirm the Excel import succeeded.",
    VerifyExcelWorkbookArgs,
)(verify_excel_workbook)

registry.register(
    "verify_google_sheet",
    "Read back a Google Sheet's actual contents via the Sheets API to confirm the import succeeded, "
    "optionally comparing against the source CSV.",
    VerifyGoogleSheetArgs,
)(verify_google_sheet)
