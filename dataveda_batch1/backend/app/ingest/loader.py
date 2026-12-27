"""Admit, decode and read uploaded files."""

import codecs
import csv
import hashlib
import io
import re
import sqlite3
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from dateutil import parser as date_parser

from app.core.config import Settings
from app.guardrails.policy import looks_like_instruction

SQLITE_SUFFIXES = {".sqlite", ".sqlite3", ".db"}


@dataclass
class RawTable:
    """One table as read from the source, before any cleaning."""

    frame: pd.DataFrame
    original_columns: list[str]
    primary_key: list[str]


def normalize_name(name: str) -> str:
    """Turn any header into a safe lowercase identifier of at most 64 characters."""
    clean = re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "column"
    if clean[0].isdigit():
        clean = f"c_{clean}"
    return clean[:64]


def unique_names(names: list[str]) -> list[str]:
    """Normalize column names and add a suffix to repeats."""
    result: list[str] = []
    for name in names:
        base = normalize_name(name)
        candidate, number = base, 2
        while candidate in result:
            suffix = f"_{number}"
            candidate = base[: 64 - len(suffix)] + suffix
            number += 1
        result.append(candidate)
    return result


def admit(content: bytes, settings: Settings) -> None:
    """Reject empty or oversized uploads before doing any work."""
    if not content:
        raise ValueError("The file is empty")
    if len(content) > settings.max_upload_bytes:
        raise ValueError("The file is larger than the upload limit")


def decode_csv(content: bytes) -> str:
    """UTF-16 if it has a byte-order mark, else UTF-8, else CP1252."""
    try:
        if content.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return content.decode("utf-16")
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError:
            return content.decode("cp1252")
    except UnicodeError as error:
        raise ValueError("Unsupported text encoding") from error


def sniff_delimiter(text: str) -> str:
    """Guess the delimiter from the first 8,192 characters."""
    try:
        return csv.Sniffer().sniff(text[:8192], delimiters=",;\t|").delimiter
    except csv.Error:
        return ","  # for example, a single-column file


def _build_table(
    rows: pd.DataFrame, headers: list[str], primary_key: list[str], settings: Settings
) -> RawTable:
    if len(headers) > settings.max_columns_per_table:
        raise ValueError("A table has too many columns")
    if len(rows) > settings.max_rows_per_table:
        raise ValueError("A table has too many rows")
    if any(looks_like_instruction(header) for header in headers):
        raise ValueError("A column name looks like an instruction")
    names = unique_names(headers)
    rows.columns = names
    lookup = dict(zip(headers, names))
    return RawTable(rows, headers, [lookup[key] for key in primary_key])


def read_csv(content: bytes, filename: str, settings: Settings) -> dict[str, RawTable]:
    """Read a CSV upload as a single table of text values."""
    admit(content, settings)
    text = decode_csv(content)
    try:
        # header=None stops pandas renaming repeated headers itself.
        data = pd.read_csv(
            io.StringIO(text), sep=sniff_delimiter(text), header=None, dtype=str,
            keep_default_na=False, nrows=settings.max_rows_per_table + 2,
        ).fillna("")
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        raise ValueError("The CSV could not be parsed") from error
    headers = [str(value) for value in data.iloc[0]]
    rows = data.iloc[1:].reset_index(drop=True)
    name = normalize_name(Path(filename).stem)
    if looks_like_instruction(name):
        raise ValueError("The file name looks like an instruction")
    return {name: _build_table(rows, headers, [], settings)}


def _quote(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def read_sqlite(content: bytes, settings: Settings) -> dict[str, RawTable]:
    """Read the regular tables of a SQLite upload without modifying it."""
    admit(content, settings)
    with tempfile.TemporaryDirectory() as folder:  # private, removed afterwards
        path = Path(folder) / "upload.db"
        path.write_bytes(content)
        db = sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)
        try:
            db.execute("PRAGMA query_only = ON")
            db.execute("PRAGMA trusted_schema = OFF")
            return _read_tables(db, settings)
        except sqlite3.DatabaseError as error:
            raise ValueError("The SQLite file is malformed or unsupported") from error
        finally:
            db.close()


def _read_tables(db: sqlite3.Connection, settings: Settings) -> dict[str, RawTable]:
    found = db.execute(
        "SELECT name, sql FROM sqlite_master "
        "WHERE type = 'table' AND name NOT LIKE 'sqlite!_%' ESCAPE '!'"
    ).fetchall()
    if not 1 <= len(found) <= settings.max_tables:
        raise ValueError("The database must have a supported number of tables")
    tables: dict[str, RawTable] = {}
    for source_name, sql in found:
        if (sql or "").lstrip().upper().startswith("CREATE VIRTUAL"):
            raise ValueError("Virtual tables are not supported")
        if looks_like_instruction(source_name):
            raise ValueError("A table name looks like an instruction")
        name = normalize_name(source_name)
        if name in tables:
            raise ValueError("Two table names collide after normalization")
        info = db.execute(f"PRAGMA table_info({_quote(source_name)})").fetchall()
        headers = [row[1] for row in info]
        key = [row[1] for row in sorted(info, key=lambda r: r[5]) if row[5]]
        rows = db.execute(f"SELECT * FROM {_quote(source_name)}").fetchmany(
            settings.max_rows_per_table + 1
        )
        frame = pd.DataFrame(rows, columns=range(len(headers)), dtype=object)
        tables[name] = _build_table(frame, headers, key, settings)
    return tables


def _clean_cell(value: object, settings: Settings) -> object:
    """Trim text, turn blanks into None and reject unsafe content."""
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return None
    if len(text) > settings.max_cell_chars:
        raise ValueError("A cell is longer than the allowed limit")
    if looks_like_instruction(text):
        raise ValueError("A cell looks like an instruction")
    return text


def screen_cells(frame: pd.DataFrame, settings: Settings) -> pd.DataFrame:
    """Return a cleaned copy. The input frame is not changed."""
    columns = {
        name: pd.Series(
            [_clean_cell(value, settings) for value in frame[name]],
            index=frame.index, dtype=object,
        )
        for name in frame.columns
    }
    return pd.DataFrame(columns, index=frame.index, columns=frame.columns)


@dataclass
class Deduplicated:
    """Unique rows plus the information needed to trace every original row."""

    frame: pd.DataFrame  # first occurrence of each row
    positions: list[int]  # 1-based original position of each retained row
    codes: list[int]  # for each original row, its index in `frame`
    duplicate_of: dict[int, int]  # duplicate position -> retained position


def deduplicate(frame: pd.DataFrame) -> Deduplicated:
    """Exclude exact duplicate rows while remembering where each row came from."""
    seen: dict[tuple, int] = {}
    keep: list[int] = []
    codes: list[int] = []
    duplicate_of: dict[int, int] = {}
    for index, row in enumerate(frame.itertuples(index=False, name=None)):
        key = tuple((type(value).__name__, value) for value in row)  # 1 is not 1.0
        if key in seen:
            duplicate_of[index + 1] = keep[seen[key]] + 1
        else:
            seen[key] = len(keep)
            keep.append(index)
        codes.append(seen[key])
    return Deduplicated(
        frame=frame.iloc[keep].reset_index(drop=True),
        positions=[index + 1 for index in keep],
        codes=codes,
        duplicate_of=duplicate_of,
    )


def expand(retained: pd.DataFrame, codes: list[int]) -> pd.DataFrame:
    """Rebuild the original row order and multiplicity from retained rows."""
    return retained.iloc[codes].reset_index(drop=True)


# A full date is required, so dateutil never fills in missing parts from today.
_FULL_DATE = re.compile(r"\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}|[A-Za-z]{3,}\.? \d{1,2},? \d{4}")
_NUMBER = re.compile(r"[+-]?((\d{1,3}(,\d{3})+|\d+)(\.\d+)?|\.\d+)([eE][+-]?\d+)?")
# Assumption: identifiers and contact fields stay text even if they look numeric.
_KEEP_AS_TEXT = re.compile(r"(^|_)(id|key|code|zip|pin|phone|mobile|ssn|passport|account)($|_)")
NUMERIC_THRESHOLD = 0.8


def is_date_column(name: str) -> bool:
    """Documented rule: contains 'date' or 'timestamp', or ends with '_at'."""
    return "date" in name or "timestamp" in name or name.endswith("_at")


def parse_date(value: object) -> str | None:
    """Parse month-first and return ISO text, or None if invalid."""
    text = str(value)
    if not _FULL_DATE.search(text):
        return None
    try:
        parsed = date_parser.parse(text, dayfirst=False, default=datetime(1900, 1, 1))
    except (ValueError, OverflowError):
        return None
    if parsed.time() == datetime.min.time():
        return parsed.date().isoformat()
    return parsed.isoformat(sep=" ")


def parse_number(value: object) -> float | None:
    """Strip currency symbols and separators. Percentages are divided by 100."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = re.sub(r"[$\u20ac\u00a3\u20b9\s]", "", str(value))
        percent = text.endswith("%")
        text = text.removesuffix("%")
        if not _NUMBER.fullmatch(text):
            return None
        number = float(text.replace(",", "")) / (100 if percent else 1)
    return number if number - number == 0 else None  # rejects NaN and infinity


@dataclass
class TypedTable:
    """Typed rows plus the 0-based row indexes of every parsing problem."""

    frame: pd.DataFrame
    invalid_dates: dict[str, list[int]]
    future_dates: dict[str, list[int]]
    type_errors: dict[str, list[int]]


def parse_values(frame: pd.DataFrame, today: date | None = None) -> TypedTable:
    """Convert date and numeric columns. The input frame is not changed."""
    today = today or date.today()
    typed = frame.copy()
    invalid: dict[str, list[int]] = {}
    future: dict[str, list[int]] = {}
    errors: dict[str, list[int]] = {}
    for name in frame.columns:
        values = [None if pd.isna(v) else v for v in frame[name]]
        present = [i for i, v in enumerate(values) if v is not None]
        if is_date_column(name):
            parsed = [None if v is None else parse_date(v) for v in values]
            typed[name] = pd.Series(parsed, index=frame.index, dtype=object)
            bad = [i for i in present if parsed[i] is None]
            late = [i for i in present if parsed[i] and parsed[i][:10] > today.isoformat()]
            if bad:
                invalid[name] = bad
            if late:
                future[name] = late
        elif present and not _KEEP_AS_TEXT.search(name):
            numbers = [parse_number(v) for v in values]
            bad = [i for i in present if numbers[i] is None]
            if (len(present) - len(bad)) / len(present) >= NUMERIC_THRESHOLD:
                typed[name] = pd.Series(numbers, index=frame.index, dtype="float64")
                if bad:
                    errors[name] = bad
    return TypedTable(typed, invalid, future, errors)


@dataclass
class Dataset:
    """Everything the app keeps about one upload. No raw PII is stored."""

    name: str
    fingerprint: str  # SHA-256 of the uploaded bytes
    tables: dict[str, pd.DataFrame]  # cleaned analysis copy
    before_tables: dict[str, pd.DataFrame]  # keeps duplicates and original labels
    health: dict[str, dict]  # table profiles
    row_origins: dict[str, list[int]]


def ingest(content: bytes, filename: str, settings: Settings,
           redactor=None, scanner=None) -> Dataset:
    """Read, screen, deduplicate, type, protect and profile an upload."""
    from app.guardrails import pii
    from app.profile.service import profile_table

    redactor = redactor or pii.redact
    scanner = scanner or pii.scan
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        raw = read_csv(content, filename, settings)
    elif suffix in SQLITE_SUFFIXES:
        raw = read_sqlite(content, settings)
    else:
        raise ValueError("Only CSV and SQLite files are supported")
    dataset = Dataset(redactor(Path(filename).name),
                      hashlib.sha256(content).hexdigest(), {}, {}, {}, {})
    for name, table in raw.items():
        unique = deduplicate(screen_cells(table.frame, settings))
        typed = parse_values(unique.frame)
        dates = {n for n in typed.frame.columns if is_date_column(n)}
        typed.frame, masked = pii.mask_columns(typed.frame, dates, scanner)
        dataset.health[name] = profile_table(
            unique, typed, table.original_columns, table.primary_key, masked, redactor
        )
        dataset.tables[name] = typed.frame
        dataset.before_tables[name] = expand(typed.frame, unique.codes)
        dataset.row_origins[name] = unique.positions
    return dataset