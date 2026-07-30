from __future__ import annotations

import csv
import random
from pathlib import Path

import pandas as pd
from faker import Faker
from pydantic import BaseModel, Field

from agent.config import Settings, load_settings
from agent.registry import registry
from agent.sequence import next_sequence_number

DEPARTMENTS = ["Sales", "HR", "Engineering", "Marketing", "Finance", "Operations", "Support"]
DEFAULT_COLUMNS = [
    "Employee ID",
    "Name",
    "Department",
    "Email",
    "Salary",
    "Job Title",
    "Hire Date",
    "Location",
]


class GenerateEmployeeCsvArgs(BaseModel):
    # int | None (not a plain required int): tool-calling models like Groq's
    # gpt-oss send an explicit `null` for any argument they choose not to set,
    # rather than truly omitting the key — a plain `int` field rejects that
    # null at the API's own schema-validation layer before it ever reaches
    # Python. None here means "use the configured default row count".
    rows: int | None = Field(
        default=None,
        ge=20,
        description=(
            "Number of employee rows to generate. Must be >= 20 if provided. "
            "Leave null to use the configured default row count — only set it "
            "if the user asks for a specific or different number of rows."
        ),
    )
    columns: list[str] | None = Field(
        default=None,
        description="Column names to include. Defaults to the standard 8-column employee schema.",
    )
    path: str | None = Field(
        default=None, description="Output CSV path. Defaults to output/employees_<timestamp>.csv"
    )


class ConvertSpreadsheetArgs(BaseModel):
    source_path: str = Field(description="Path to the source spreadsheet file (csv/xlsx/ods).")
    target_format: str = Field(description="Target format: 'csv', 'xlsx', or 'ods'.")


def _build_faker(settings: Settings) -> Faker:
    fake = Faker(settings.faker_locale)
    if settings.faker_seed is not None:
        Faker.seed(settings.faker_seed)
        random.seed(settings.faker_seed)
    return fake


def _row_for_columns(fake: Faker, columns: list[str], idx: int) -> dict:
    name = fake.name()
    dept = random.choice(DEPARTMENTS)
    values = {
        "Employee ID": f"EMP{idx:03d}",
        "Name": name,
        "Department": dept,
        "Email": f"{name.lower().replace(' ', '.')}@example.com",
        "Salary": random.randint(45000, 150000),
        "Job Title": fake.job(),
        "Hire Date": fake.date_between(start_date="-8y", end_date="today").isoformat(),
        "Location": fake.city(),
    }
    return {c: values.get(c, fake.word()) for c in columns}


def generate_employee_csv(
    rows: int | None = None, columns: list[str] | None = None, path: str | None = None
) -> dict:
    settings = load_settings()
    if rows is None:
        rows = settings.default_row_count
    fake = _build_faker(settings)
    cols = columns or DEFAULT_COLUMNS
    if path:
        out_path = Path(path)
    else:
        n = next_sequence_number(settings.output_dir, r"employees_(\d+)\.csv$")
        out_path = settings.output_dir / f"employees_{n}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=cols)
        writer.writeheader()
        for i in range(1, rows + 1):
            writer.writerow(_row_for_columns(fake, cols, i))

    return {
        "path": str(out_path),
        "rows": rows,
        "columns": cols,
        "success": True,
    }


def convert_spreadsheet(source_path: str, target_format: str) -> dict:
    src = Path(source_path)
    if not src.exists():
        return {"success": False, "error": f"Source file not found: {src}"}

    target_format = target_format.lower().lstrip(".")
    if target_format not in {"csv", "xlsx", "ods"}:
        return {"success": False, "error": f"Unsupported target format: {target_format}"}

    reader = {".csv": pd.read_csv, ".xlsx": pd.read_excel, ".ods": pd.read_excel}
    df = reader.get(src.suffix.lower(), pd.read_csv)(src)

    dest = src.with_suffix(f".{target_format}")
    if target_format == "csv":
        df.to_csv(dest, index=False)
    elif target_format == "xlsx":
        df.to_excel(dest, index=False, engine="openpyxl")
    else:
        df.to_excel(dest, index=False, engine="odf")

    return {"success": True, "path": str(dest), "rows": len(df), "columns": list(df.columns)}


registry.register(
    "generate_employee_csv",
    "Generate a CSV of realistic sample employee data (minimum 20 rows enforced "
    "internally). Use this as the first step whenever the user wants sample/mock "
    "employee data. Do not pass the `rows` argument unless the user explicitly asks "
    "for a specific or different row count — leave it null to use the sensible "
    "built-in default.",
    GenerateEmployeeCsvArgs,
)(generate_employee_csv)

registry.register(
    "convert_spreadsheet",
    "Convert a spreadsheet file between csv, xlsx, and ods formats.",
    ConvertSpreadsheetArgs,
)(convert_spreadsheet)
