"""CSV ingestion utilities for the raw Olist datasets.

Standard library only. All values are returned as raw strings so that
identifiers and leading zeros (e.g. ZIP code prefixes) are preserved
exactly. Original CSV files are never modified; readers open files in
read-only text mode and stream rows for memory efficiency.
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Iterator, Sequence

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DATA_DIR = PROJECT_ROOT / "data" / "raw"

ENCODING = "utf-8-sig"


class DataLoadError(Exception):
    """Base class for all ingestion failures."""


class MissingFileError(DataLoadError):
    """Raised when an expected dataset file does not exist."""


class SchemaError(DataLoadError):
    """Raised when required columns are absent from a dataset."""


class CSVParseError(DataLoadError):
    """Raised when the CSV parser cannot read a file."""


def get_raw_path(filename: str) -> Path:
    """Return the path of a raw dataset, validating its existence."""
    path = RAW_DATA_DIR / filename
    if not path.is_file():
        raise MissingFileError(f"Dataset not found: {path}")
    return path


def read_header(path: Path) -> list[str]:
    """Read and return the header row of a CSV file."""
    try:
        with path.open("r", encoding=ENCODING, newline="") as handle:
            reader = csv.reader(handle)
            try:
                header = next(reader)
            except StopIteration:
                raise CSVParseError(f"File is empty: {path}") from None
    except (OSError, UnicodeDecodeError) as exc:
        raise DataLoadError(f"Cannot read {path}: {exc}") from exc
    except csv.Error as exc:
        raise CSVParseError(f"{path.name}: {exc}") from None
    return [column.strip() for column in header]


def iter_rows(path: Path) -> Iterator[list[str]]:
    """Stream data rows as lists of raw strings (memory-efficient)."""
    try:
        with path.open("r", encoding=ENCODING, newline="") as handle:
            reader = csv.reader(handle)
            next(reader, None)
            try:
                for row in reader:
                    yield row
            except csv.Error as exc:
                raise CSVParseError(
                    f"{path.name} near line {reader.line_num}: {exc}"
                ) from None
    except (OSError, UnicodeDecodeError) as exc:
        raise DataLoadError(f"Cannot read {path}: {exc}") from exc


def open_dataset(
    filename: str,
    required_columns: Sequence[str] | None = None,
) -> tuple[list[str], Iterator[list[str]]]:
    """Open a raw dataset, validating existence and required columns.

    Returns (header, row_iterator). Rows contain raw strings; no type
    conversion is applied here so identifiers and leading zeros in, for
    example, ZIP prefixes survive untouched.
    """
    path = get_raw_path(filename)
    header = read_header(path)
    if required_columns is not None:
        missing = [col for col in required_columns if col not in header]
        if missing:
            raise SchemaError(
                f"{filename}: missing required columns: {missing}"
            )
    return header, iter_rows(path)
