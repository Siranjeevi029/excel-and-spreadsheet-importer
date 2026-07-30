from __future__ import annotations

import sys
import time
from pathlib import Path

from pydantic import BaseModel, Field

from agent.registry import registry


class ExcelImportCsvArgs(BaseModel):
    csv_path: str = Field(description="Path to the CSV file to import.")
    xlsx_path: str | None = Field(
        default=None, description="Output .xlsx path. Defaults to same name as the CSV."
    )
    # No LLM-controllable visibility switch here on purpose: whether Excel is
    # shown is an operator decision (EXCEL_VISIBLE in .env), not something the
    # model should be able to silently opt out of on a given call.


def _default_xlsx_path(csv_path: Path, xlsx_path: str | None) -> Path:
    return Path(xlsx_path) if xlsx_path else csv_path.with_suffix(".xlsx")


def _bring_to_foreground(excel) -> None:
    """DispatchEx + Visible=True opens the window but leaves it behind
    whatever window has focus, so it's easy to miss. Force it forward."""
    try:
        import win32con
        import win32gui

        hwnd = excel.Hwnd
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)
    except Exception:  # noqa: BLE001
        pass  # cosmetic only — never fail the import over a focus nicety


def _excel_import_com(csv_path: Path, out_path: Path, visible: bool, close_after: bool) -> dict:
    import pythoncom
    import win32com.client as win32

    pythoncom.CoInitialize()
    excel = None
    try:
        excel = win32.DispatchEx("Excel.Application")
        excel.Visible = visible
        excel.DisplayAlerts = False

        wb = excel.Workbooks.Open(str(csv_path.resolve()))
        ws = wb.Worksheets(1)
        rows = ws.UsedRange.Rows.Count
        cols = ws.UsedRange.Columns.Count

        if visible:
            _bring_to_foreground(excel)

        wb.SaveAs(str(out_path.resolve()), FileFormat=51)  # xlOpenXMLWorkbook (.xlsx)

        if close_after:
            wb.Close(SaveChanges=False)

        return {
            "success": True,
            "backend": "com",
            "path": str(out_path),
            "rows": rows,
            "columns": cols,
            "excel_visible": visible,
        }
    finally:
        if excel is not None:
            excel.DisplayAlerts = True
            if close_after:
                try:
                    excel.Quit()
                except Exception:  # noqa: BLE001
                    pass
        pythoncom.CoUninitialize()


def _excel_import_openpyxl(csv_path: Path, out_path: Path) -> dict:
    import csv as csv_mod

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    with csv_path.open(encoding="utf-8") as f:
        reader = csv_mod.reader(f)
        rows_written = 0
        cols = 0
        for row in reader:
            ws.append(row)
            rows_written += 1
            cols = max(cols, len(row))
    wb.save(out_path)

    return {
        "success": True,
        "backend": "openpyxl",
        "path": str(out_path),
        "rows": rows_written,
        "columns": cols,
        "excel_visible": False,
    }


def excel_import_csv(csv_path: str, xlsx_path: str | None = None) -> dict:
    from agent.config import load_settings

    settings = load_settings()
    src = Path(csv_path)
    if not src.exists():
        return {"success": False, "error": f"CSV not found: {src}"}

    out_path = _default_xlsx_path(src, xlsx_path)
    backend = settings.excel_backend
    show = settings.excel_visible

    if backend == "com" and sys.platform == "win32":
        try:
            return _excel_import_com(src, out_path, show, settings.excel_close_after_save)
        except Exception as exc:  # noqa: BLE001
            fallback = _excel_import_openpyxl(src, out_path)
            fallback["fallback_reason"] = f"COM automation failed: {exc}"
            return fallback

    return _excel_import_openpyxl(src, out_path)


registry.register(
    "excel_import_csv",
    "Open Microsoft Excel, import the given CSV, and save it as an .xlsx workbook. "
    "Uses real Excel COM automation on Windows so the window is visibly opened. "
    "Falls back to a headless writer if Excel isn't available.",
    ExcelImportCsvArgs,
)(excel_import_csv)
