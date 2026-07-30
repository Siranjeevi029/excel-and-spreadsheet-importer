import csv
from pathlib import Path

from agent.tools.csv_tools import GenerateEmployeeCsvArgs, convert_spreadsheet, generate_employee_csv


def test_generate_employee_csv_args_rows_defaults_to_none():
    # `rows` is nullable (not just "optional") because Groq's tool-calling
    # sends an explicit `null` for any arg the model omits, which a plain
    # `int` field would reject at the API's schema-validation layer.
    args = GenerateEmployeeCsvArgs()
    assert args.rows is None


def test_generate_employee_csv_omitted_rows_uses_config_default(tmp_path):
    # Regression: `rows` used to have no default, so a tool-calling model
    # would just pick the schema floor (20) every single time.
    from agent.config import load_settings

    out = tmp_path / "employees.csv"
    result = generate_employee_csv(rows=None, path=str(out))
    assert result["rows"] == load_settings().default_row_count


def test_generate_employee_csv_min_rows(tmp_path):
    out = tmp_path / "employees.csv"
    result = generate_employee_csv(rows=25, path=str(out))

    assert result["success"] is True
    assert result["rows"] == 25
    assert out.exists()

    with out.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 25
    assert set(rows[0].keys()) >= {"Employee ID", "Name", "Department", "Email", "Salary"}


def test_generate_employee_csv_custom_columns(tmp_path):
    out = tmp_path / "custom.csv"
    result = generate_employee_csv(rows=20, columns=["Employee ID", "Name"], path=str(out))
    assert result["columns"] == ["Employee ID", "Name"]
    with out.open(encoding="utf-8") as f:
        header = next(csv.reader(f))
    assert header == ["Employee ID", "Name"]


def test_convert_spreadsheet_csv_to_xlsx(tmp_path):
    csv_path = tmp_path / "data.csv"
    generate_employee_csv(rows=20, path=str(csv_path))

    result = convert_spreadsheet(str(csv_path), "xlsx")

    assert result["success"] is True
    assert Path(result["path"]).exists()
    assert result["path"].endswith(".xlsx")


def test_convert_spreadsheet_missing_source():
    result = convert_spreadsheet("does/not/exist.csv", "xlsx")
    assert result["success"] is False
    assert "error" in result


def test_convert_spreadsheet_unsupported_format(tmp_path):
    csv_path = tmp_path / "data.csv"
    generate_employee_csv(rows=20, path=str(csv_path))
    result = convert_spreadsheet(str(csv_path), "pdf")
    assert result["success"] is False
