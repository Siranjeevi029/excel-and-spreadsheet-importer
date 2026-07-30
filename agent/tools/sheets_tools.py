from __future__ import annotations

import csv
import time
import webbrowser
from pathlib import Path

from pydantic import BaseModel, Field

from agent.registry import registry

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.file",
]


class GsheetsCreateAndImportArgs(BaseModel):
    csv_path: str = Field(description="Path to the CSV file to import into a new Google Sheet.")
    title: str | None = Field(default=None, description="Title for the new spreadsheet.")


def _get_credentials(settings):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    token_path = Path(settings.google_token_path)
    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            secrets_path = Path(settings.google_oauth_client_secrets)
            if not secrets_path.exists():
                raise FileNotFoundError(
                    f"Google OAuth client secrets not found at {secrets_path}. "
                    "See .env.example / README for setup."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), SCOPES)
            creds = flow.run_local_server(port=0)
        token_path.parent.mkdir(parents=True, exist_ok=True)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    return creds


def gsheets_create_and_import(csv_path: str, title: str | None = None) -> dict:
    from googleapiclient.discovery import build

    from agent.config import load_settings

    settings = load_settings()
    src = Path(csv_path)
    if not src.exists():
        return {"success": False, "error": f"CSV not found: {src}"}

    with src.open(encoding="utf-8") as f:
        rows = list(csv.reader(f))

    creds = _get_credentials(settings)
    sheets = build("sheets", "v4", credentials=creds)
    drive = build("drive", "v3", credentials=creds)

    sheet_title = title or f"{settings.google_sheet_title_prefix} {int(time.time())}"
    spreadsheet = sheets.spreadsheets().create(
        body={"properties": {"title": sheet_title}}
    ).execute()
    spreadsheet_id = spreadsheet["spreadsheetId"]

    sheets.spreadsheets().values().update(
        spreadsheetId=spreadsheet_id,
        range="A1",
        valueInputOption="RAW",
        body={"values": rows},
    ).execute()

    folder_warning = None
    if settings.google_drive_folder_id:
        try:
            drive.files().update(
                fileId=spreadsheet_id,
                addParents=settings.google_drive_folder_id,
                fields="id, parents",
            ).execute()
        except Exception as exc:  # noqa: BLE001
            folder_warning = (
                f"Could not move sheet into GOOGLE_DRIVE_FOLDER_ID="
                f"'{settings.google_drive_folder_id}': {exc}. Sheet was still created at Drive root."
            )

    url = f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit"
    result = {
        "success": True,
        "spreadsheet_id": spreadsheet_id,
        "url": url,
        "title": sheet_title,
        "rows": len(rows),
        "columns": len(rows[0]) if rows else 0,
    }
    if folder_warning:
        result["warning"] = folder_warning
    return result


registry.register(
    "gsheets_create_and_import",
    "Create a new Google Sheet via the Google Sheets API and import the given CSV's data into it. "
    "Requires Google OAuth consent on first use (opens a browser).",
    GsheetsCreateAndImportArgs,
)(gsheets_create_and_import)
