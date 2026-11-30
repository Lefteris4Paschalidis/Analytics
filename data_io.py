"""Read uploaded tables and interpret common retail data formats."""

from __future__ import annotations

import csv
from io import BytesIO, StringIO
from numbers import Number
import re
import unicodedata
from pathlib import Path

import pandas as pd


ALIASES = {
    "product": ("product name", "item description", "item name", "coffee name", "product",
                "προϊόν", "όνομα προϊόντος", "περιγραφή προϊόντος", "είδος", "description",
                "product id", "item code", "sku", "stockcode", "stock code", "item", "κωδικός προϊόντος",
                "product line", "product category", "category", "item type", "κατηγορία"),
    "sales": ("sales", "sales revenue", "revenue", "total sales", "sales amount",
              "total amount", "total spent", "line total", "total revenue", "net sales",
              "grand total", "money", "total", "πωλήσεις", "αξία πωλήσεων", "έσοδα",
              "τζίρος", "συνολικό ποσό", "σύνολο"),
    "quantity": ("quantity", "transaction qty", "quantity sold", "qty", "units sold",
                 "units", "ποσότητα", "τεμάχια"),
    "profit": ("profit", "net profit", "gross profit", "κέρδος", "κέρδη", "καθαρό κέρδος"),
    "stock": ("available stock", "stock on hand", "stock quantity", "inventory quantity",
              "in stock", "stock", "διαθέσιμο απόθεμα", "απόθεμα", "τεμάχια σε απόθεμα"),
    "date": ("order date", "transaction date", "invoice date", "sale date", "sales date",
             "purchase date", "date", "datetime", "timestamp", "ημερομηνία παραγγελίας",
             "ημερομηνία πώλησης", "ημερομηνία"),
    "group": ("category", "product category", "item type", "product line", "κατηγορία",
              "region", "περιοχή", "sub category", "segment", "country", "store location",
              "store", "supplier", "payment method", "cash type", "type of payment"),
}
PERIOD_LABEL = "Έτος και μήνας"
_CURRENCY = r"(?i)(?:EUR|USD|GBP|CAD|AUD|INR|UAH|CHF|JPY|€|\$|£|₹|₴|¥)"


def decode_csv(payload: bytes) -> str:
    if payload.startswith((b"\xff\xfe", b"\xfe\xff")):
        return payload.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1253", "cp1252"):
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    return payload.decode("latin-1")


def read_csv(payload: bytes, header_row: int = 0) -> pd.DataFrame:
    contents = decode_csv(payload)
    sample_lines = contents.splitlines()[:header_row + 16]
    sample = "\n".join(sample_lines[header_row:])
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        # A damaged data row should still be parsed against the delimiter in the header.
        header = next((line for line in sample_lines[header_row:] if line.strip()), "")
        counts = {sep: len(next(csv.reader([header], delimiter=sep))) for sep in (",", ";", "\t", "|")}
        delimiter = max(counts, key=counts.get)
    return pd.read_csv(StringIO(contents), sep=delimiter, skiprows=header_row)


def read_table(filename: str, payload: bytes) -> pd.DataFrame:
    if Path(filename).suffix.casefold() == ".csv":
        rows = decode_csv(payload).splitlines()[:12]
        header_row = max(range(len(rows)), key=lambda index: csv_header_score(rows[index]), default=0)
        return tidy_headers(read_csv(payload, header_row))

    with pd.ExcelFile(BytesIO(payload)) as workbook:
        candidates = []
        for sheet in workbook.sheet_names:
            preview = workbook.parse(sheet_name=sheet, header=None, nrows=12)
            for index, row in preview.iterrows():
                score = header_score(row.dropna().tolist())
                candidates.append((score, sheet, index))
        if not candidates:
            return pd.DataFrame()
        score, sheet, index = max(candidates, key=lambda candidate: candidate[0])
        return tidy_headers(workbook.parse(sheet_name=sheet, header=index if score else 0))


def csv_header_score(line: str) -> int:
    return max(header_score(next(csv.reader([line], delimiter=sep))) for sep in (",", ";", "\t", "|"))


def header_score(values) -> int:
    fields = [str(value) for value in values]
    return sum(suggest_column(fields, role) is not None for role in ALIASES)


def tidy_headers(data: pd.DataFrame) -> pd.DataFrame:
    names = []
    seen = set()
    for column in data.columns:
        label = " ".join(str(column).strip().split()) or "Στήλη"
        name, suffix = label, 2
        while name in seen:
            name = f"{label} ({suffix})"
            suffix += 1
        names.append(name)
        seen.add(name)
    data = data.dropna(how="all").copy()
    data.columns = names
    return data


def normalize_header(label: str) -> str:
    folded = unicodedata.normalize("NFKD", str(label).casefold())
    stripped = "".join(ch for ch in folded if not unicodedata.combining(ch))
    return " ".join(re.sub(r"[\W_]+", " ", stripped).split())


def suggest_column(columns, role):
    by_label = {normalize_header(column): column for column in reversed(list(columns))}
    for alias in ALIASES[role]:
        name = normalize_header(alias)
        if name in by_label:
            return by_label[name]
        if role in {"sales", "profit"}:
            for currency in ("usd", "eur", "gbp", "uah", "cad", "aud", "inr"):
                if f"{name} {currency}" in by_label:
                    return by_label[f"{name} {currency}"]
    return None


def warehouse_quantity(columns):
    """The Montgomery County file reports volume in its RETAIL SALES column."""
    names = {normalize_header(column): column for column in columns}
    if {"retail sales", "retail transfers", "warehouse sales"} <= names.keys():
        return names["retail sales"]
    return None


def decimal_separator(strings: pd.Series) -> str:
    sample = strings.dropna().head(500)
    comma = sample.str.contains(r"\d,\d{1,2}$|\.\d{3},\d+$", regex=True).sum()
    point = sample.str.contains(r"\d\.\d{1,2}$|,\d{3}\.\d+$", regex=True).sum()
    return "," if comma > point else "."


def parse_numbers(values: pd.Series, decimal="auto") -> pd.Series:
    if pd.api.types.is_numeric_dtype(values) and not pd.api.types.is_bool_dtype(values):
        return values.replace([float("inf"), float("-inf")], float("nan"))
    strings = (values.astype("string").str.strip()
               .str.replace(_CURRENCY, "", regex=True)
               .str.replace(r"[\s’']", "", regex=True)
               .str.replace("−", "-", regex=False)
               .str.replace(r"^\((.+)\)$", r"-\1", regex=True))
    mark = decimal_separator(strings) if decimal == "auto" else decimal
    thousands = re.escape("," if mark == "." else ".")
    fraction = re.escape(mark)
    valid = strings.str.fullmatch(
        rf"[+-]?(?:\d+|\d{{1,3}}(?:{thousands}\d{{3}})+)(?:{fraction}\d+)?(?:[Ee][+-]?\d+)?",
        na=False,
    )
    converted = pd.to_numeric(
        strings.where(valid).str.replace(thousands, "", regex=True).str.replace(mark, ".", regex=False),
        errors="coerce",
    )
    if pd.api.types.is_object_dtype(values):
        # Excel may mix genuine numeric cells with cells containing formatted text.
        native = values.map(lambda value: isinstance(value, Number) and not isinstance(value, bool))
        converted.loc[native] = pd.to_numeric(values.loc[native], errors="coerce")
    return converted.replace([float("inf"), float("-inf")], float("nan"))


def parse_dates(values: pd.Series, order="auto") -> pd.Series:
    if pd.api.types.is_datetime64_any_dtype(values):
        return pd.to_datetime(values, errors="coerce", utc=True).dt.tz_localize(None)
    strings = values.astype("string").str.strip()
    ymd = strings.str.match(r"^\d{4}[-/]\d{1,2}(?:[-/]\d{1,2})?(?:$|[ T])", na=False)
    pairs = strings.str.extract(r"^(\d{1,2})[./-](\d{1,2})[./-]\d{2,4}\b").apply(pd.to_numeric)
    first_over_12, second_over_12 = (pairs[0] > 12).sum(), (pairs[1] > 12).sum()
    day_first = first_over_12 >= second_over_12 if order == "auto" else order == "dmy"
    serial = strings.str.fullmatch(r"\d{5}(?:\.\d+)?", na=False)
    parsed = pd.to_datetime(strings.mask(ymd | serial), format="mixed", dayfirst=day_first,
                            errors="coerce", utc=True)
    parsed.loc[ymd] = pd.to_datetime(strings[ymd], format="mixed", errors="coerce", utc=True)
    if serial.any():
        numbers = pd.to_numeric(strings[serial], errors="coerce")
        parsed.loc[serial] = pd.to_datetime(numbers, origin="1899-12-30", unit="D",
                                           errors="coerce", utc=True)
    return parsed.dt.tz_localize(None)


def monthly_dates(data: pd.DataFrame) -> pd.Series | None:
    names = {normalize_header(column): column for column in data.columns}
    year = names.get("year", names.get("ετοσ"))
    month = names.get("month", names.get("μηνασ"))
    if not year or not month:
        return None
    years = pd.to_numeric(data[year], errors="coerce")
    months = pd.to_numeric(data[month], errors="coerce")
    years = years.where(years.between(1900, 2261) & years.mod(1).eq(0))
    months = months.where(months.between(1, 12) & months.mod(1).eq(0))
    return pd.to_datetime({"year": years, "month": months, "day": 1}, errors="coerce")
