import pytest

from app.parsers.csv_parser import MAX_CSV_ROWS, CSVValidationError, parse_csv


def test_parse_valid_csv():
    data = '\ufeffsku, description ,quantity\r\nA,"Paper, A4",2\r\n\r\nB,Pen,5\r\n'
    assert parse_csv(data.encode()) == [
        {"sku": "A", "description": "Paper, A4", "quantity": "2"},
        {"sku": "B", "description": "Pen", "quantity": "5"},
    ]


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"sku,quantity\n",
        b"sku, sku \nA,B\n",
        b"sku,quantity\nA,10,extra\n",
        b"sku,quantity\nA\n",
        b"\xff\xfe\xfa",
        b"sku,\nA,10\n",
    ],
    ids=["empty", "header-only", "duplicate", "wide", "short", "encoding", "blank"],
)
def test_invalid_csv(content):
    with pytest.raises(CSVValidationError):
        parse_csv(content)


def test_csv_row_limit():
    data = b"sku,quantity\n" + b"A,1\n" * MAX_CSV_ROWS
    assert len(parse_csv(data)) == MAX_CSV_ROWS
    with pytest.raises(CSVValidationError, match="exceeds"):
        parse_csv(data + b"B,2\n")
