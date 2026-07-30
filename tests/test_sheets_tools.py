from types import SimpleNamespace

from agent.tools.csv_tools import generate_employee_csv
from agent.tools.sheets_tools import gsheets_create_and_import


class _FakeValuesUpdate:
    def execute(self):
        return {}


class _FakeSpreadsheetsValues:
    def update(self, **kwargs):
        return _FakeValuesUpdate()

    def get(self, **kwargs):
        class _R:
            def execute(self_inner):
                return {"values": [["Employee ID", "Name"], ["EMP001", "A"]]}

        return _R()


class _FakeSpreadsheets:
    def create(self, body):
        class _R:
            def execute(self_inner):
                return {"spreadsheetId": "fake-id-123"}

        return _R()

    def values(self):
        return _FakeSpreadsheetsValues()


class _FakeSheetsService:
    def spreadsheets(self):
        return _FakeSpreadsheets()


class _FakeFilesUpdate:
    def execute(self):
        return {"id": "fake-id-123", "parents": ["folder"]}


class _FakeFiles:
    def update(self, **kwargs):
        return _FakeFilesUpdate()


class _FakeDriveService:
    def files(self):
        return _FakeFiles()


def test_gsheets_create_and_import_missing_csv():
    result = gsheets_create_and_import(csv_path="missing.csv")
    assert result["success"] is False


def test_gsheets_create_and_import_success(tmp_path, monkeypatch):
    csv_path = tmp_path / "employees.csv"
    generate_employee_csv(rows=20, path=str(csv_path))

    import agent.tools.sheets_tools as sheets_tools

    monkeypatch.setattr(sheets_tools, "_get_credentials", lambda settings: object())

    def fake_build(service_name, version, credentials):
        return _FakeSheetsService() if service_name == "sheets" else _FakeDriveService()

    monkeypatch.setattr("googleapiclient.discovery.build", fake_build)
    monkeypatch.setattr(
        "agent.config.load_settings",
        lambda: SimpleNamespace(
            google_sheet_title_prefix="Employee Data",
            google_drive_folder_id=None,
        ),
    )

    result = gsheets_create_and_import(csv_path=str(csv_path), title="Test Sheet")

    assert result["success"] is True
    assert result["spreadsheet_id"] == "fake-id-123"
    assert result["url"].endswith("fake-id-123/edit")
