"""Run the project's SQL files with DuckDB (no database server needed).

What it does: executes sql/00_clean_views.sql (which re-cleans the RAW csv files in SQL), then every `-- @query NAME`
block of the other SQL files, returning each result as a pandas DataFrame. Also exposes the query text so the
answer table and the report can print the exact SQL that produced each answer.

Usage (PowerShell, project root):   python -m src.sql_runner            # runs all and saves outputs/analysis_results/sql/*.csv
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import duckdb
import pandas as pd

from . import config as C

QUERY_MARK = re.compile(r"^--\s*@query\s+(\S+)\s*$", re.M)


def parse_queries(path: Path) -> dict[str, str]:
    """Split a SQL file into {query_name: sql_text} using the '-- @query NAME' markers."""
    text = Path(path).read_text(encoding="utf-8")
    marks = list(QUERY_MARK.finditer(text))
    out = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out[m.group(1)] = text[m.end():end].strip()
    return out


def split_statements(sql: str) -> list[str]:
    stmts, buf = [], []
    for line in sql.splitlines():
        if line.strip().startswith("--") and not buf:
            continue
        buf.append(line)
        if line.rstrip().endswith(";"):
            stmts.append("\n".join(buf))
            buf = []
    if "".join(buf).strip():
        stmts.append("\n".join(buf))
    return stmts


def connect() -> duckdb.DuckDBPyConnection:
    """In-memory DuckDB with all independent cleaning views created. Paths in the SQL are relative to the project root."""
    os.chdir(C.PROJECT_ROOT)
    con = duckdb.connect(":memory:")
    for stmt in split_statements((C.SQL_DIR / "00_clean_views.sql").read_text(encoding="utf-8")):
        con.execute(stmt)
    return con


def run_file(con, filename: str) -> dict[str, pd.DataFrame]:
    results = {}
    for name, sql in parse_queries(C.SQL_DIR / filename).items():
        body = "\n".join(l for l in sql.splitlines() if not l.strip().startswith("--"))
        results[name] = con.execute(body.rstrip().rstrip(";")).df()
    return results


def run_all(save: bool = True) -> dict[str, pd.DataFrame]:
    con = connect()
    allres: dict[str, pd.DataFrame] = {}
    for f in ["01_data_quality.sql", "02_business_questions.sql", "03_unit_economics.sql", "04_experiment_analysis.sql"]:
        allres.update(run_file(con, f))
    if save:
        out = C.RESULTS_DIR / "sql"
        out.mkdir(parents=True, exist_ok=True)
        for k, df in allres.items():
            df.to_csv(out / f"{k}.csv", index=False)
    return allres


def question_sql_text() -> dict[str, str]:
    return parse_queries(C.SQL_DIR / "02_business_questions.sql")


if __name__ == "__main__":
    res = run_all()
    for k, v in res.items():
        print(f"\n=== {k} ===")
        print(v.head(12).to_string(index=False))
