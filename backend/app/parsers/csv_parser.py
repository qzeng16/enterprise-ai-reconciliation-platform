import csv
from collections.abc import Iterator
from io import BytesIO, TextIOWrapper

MAX_CSV_ROWS = 10_000


class CSVValidationError(ValueError):
    """The uploaded bytes cannot be interpreted as a rectangular UTF-8 CSV."""


def iter_csv_rows(content: bytes) -> Iterator[dict[str, str]]:
    """Validate while reading. Exhaust the iterator to validate the whole file."""
    if b"\x00" in content:
        raise CSVValidationError("CSV contains a null byte")

    try:
        with TextIOWrapper(
            BytesIO(content), encoding="utf-8-sig", newline=""
        ) as stream:
            reader = csv.reader(stream, strict=True)
            headers = [name.strip() for name in next(reader, [])]
            if not headers or not all(headers):
                raise CSVValidationError("CSV requires nonempty column names")
            if len(headers) != len(set(headers)):
                raise CSVValidationError("CSV contains duplicate column names")

            count = 0
            for row in reader:
                if not row:
                    continue
                if len(row) != len(headers):
                    raise CSVValidationError(
                        f"Invalid column count near line {reader.line_num}"
                    )
                count += 1
                if count > MAX_CSV_ROWS:
                    raise CSVValidationError(f"CSV exceeds {MAX_CSV_ROWS} rows")
                yield dict(zip(headers, row, strict=True))

            if count == 0:
                raise CSVValidationError("CSV contains no data rows")
    except UnicodeDecodeError as exc:
        raise CSVValidationError("CSV must use UTF-8 encoding") from exc
    except csv.Error as exc:
        raise CSVValidationError("Malformed CSV file") from exc


def parse_csv(content: bytes) -> list[dict[str, str]]:
    """Collect rows when a caller needs the entire table."""
    return list(iter_csv_rows(content))
