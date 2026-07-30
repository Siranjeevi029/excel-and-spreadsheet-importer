from openpyxl import load_workbook

from agent.tools.csv_tools import generate_employee_csv
from agent.tools.excel_tools import _excel_import_openpyxl, excel_import_csv


def test_excel_import_openpyxl_backend(tmp_path):
    csv_path = tmp_path / "employees.csv"
    generate_employee_csv(rows=20, path=str(csv_path))
    xlsx_path = tmp_path / "employees.xlsx"

    result = _excel_import_openpyxl(csv_path, xlsx_path)

    assert result["success"] is True
    assert result["backend"] == "openpyxl"
    assert xlsx_path.exists()

    wb = load_workbook(xlsx_path)
    assert wb.active.max_row == 21  # header + 20 rows


def test_excel_import_csv_missing_file(tmp_path):
    result = excel_import_csv(csv_path=str(tmp_path / "missing.csv"))
    assert result["success"] is False
    assert "error" in result


def test_excel_import_csv_com_failure_falls_back(tmp_path, monkeypatch):
    csv_path = tmp_path / "employees.csv"
    generate_employee_csv(rows=20, path=str(csv_path))

    import agent.tools.excel_tools as excel_tools

    def boom(*args, **kwargs):
        raise RuntimeError("COM not available on this machine")

    monkeypatch.setattr(excel_tools, "_excel_import_com", boom)
    monkeypatch.setattr(
        "agent.config.load_settings",
        lambda: type(
            "S", (), {"excel_backend": "com", "excel_visible": True, "excel_close_after_save": False}
        )(),
    )

    result = excel_import_csv(csv_path=str(csv_path))
    assert result["success"] is True
    assert result["backend"] == "openpyxl"
    assert "fallback_reason" in result
