"""Unit tests for hardened CSV/XLSX parsing, formula defense, templates, and validators."""

from __future__ import annotations

import io
import zipfile
from typing import Any

import openpyxl
import pytest

from carpet_planner.integrations.import_validator import (
    ImportEntityType,
    render_csv_template,
    validate_machines_table,
    validate_orders_table,
    validate_products_table,
)
from carpet_planner.integrations.tabular_parser import (
    MAX_XLSX_ARCHIVE_MEMBERS,
    ImportFileSecurityError,
    is_formula_injection_candidate,
    neutralize_csv_cell,
    parse_uploaded_tabular_file,
)


def _make_xlsx_bytes(
    headers: list[str],
    rows: list[list[Any]],
    *,
    extra_entries: dict[str, bytes] | None = None,
) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()
    raw = buf.getvalue()
    if not extra_entries:
        return raw

    out_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw), "r") as src, zipfile.ZipFile(out_buf, "w") as dst:
        for item in src.infolist():
            dst.writestr(item, src.read(item.filename))
        for name, data in extra_entries.items():
            dst.writestr(name, data)
    return out_buf.getvalue()


def test_parse_valid_utf8_bom_csv_and_xlsx() -> None:
    csv_bytes = (
        "\ufeffproduct_code,name,base_uom,pattern_code,color_code,width_mm,length_mm\n"
        "P-001,Klasik Bej Hali,m2,KLASIK,BEJ,2000,3000\n"
        "\n"
    ).encode("utf-8")
    parsed_csv = parse_uploaded_tabular_file(
        filename="products.csv",
        content_type="text/csv; charset=utf-8",
        content=csv_bytes,
    )
    assert parsed_csv.file_format == "csv"
    assert len(parsed_csv.rows) == 1
    assert parsed_csv.rows[0][0] == 2
    assert parsed_csv.rows[0][1]["product_code"] == "P-001"

    xlsx_bytes = _make_xlsx_bytes(
        ["product_code", "name", "base_uom", "width_mm"],
        [["P-002", "Modern Gri", "m2", 1600]],
    )
    parsed_xlsx = parse_uploaded_tabular_file(
        filename="products.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        content=xlsx_bytes,
    )
    assert parsed_xlsx.file_format == "xlsx"
    assert len(parsed_xlsx.rows) == 1
    assert parsed_xlsx.rows[0][1]["width_mm"] == "1600"


@pytest.mark.parametrize(
    ("filename", "content_type", "content", "expected_code"),
    [
        ("empty.csv", "text/csv", b"", "EMPTY_FILE"),
        ("bad.exe", "application/octet-stream", b"abc", "UNSUPPORTED_EXTENSION"),
        ("orders.csv", "application/javascript", b"a,b\n1,2\n", "UNSUPPORTED_MIME"),
        ("fake.csv", "text/csv", b"PK\x03\x04not-a-csv", "INVALID_SIGNATURE"),
        ("nul.csv", "text/csv", b"a,b\n1\x00,2\n", "INVALID_SIGNATURE"),
        ("bad.xlsx", "application/octet-stream", b"plain,csv,text", "INVALID_SIGNATURE"),
        (
            "encrypted.xlsx",
            "application/octet-stream",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1payload",
            "FILE_ENCRYPTED",
        ),
    ],
)
def test_parser_security_rejections(
    filename: str,
    content_type: str,
    content: bytes,
    expected_code: str,
) -> None:
    with pytest.raises(ImportFileSecurityError) as exc_info:
        parse_uploaded_tabular_file(
            filename=filename,
            content_type=content_type,
            content=content,
        )
    assert exc_info.value.code == expected_code


def test_parser_rejects_size_row_col_cell_and_xlsx_archive_threats() -> None:
    with pytest.raises(ImportFileSecurityError) as exc_size:
        parse_uploaded_tabular_file(
            filename="big.csv",
            content_type="text/csv",
            content=b"a\n1\n2\n",
            max_bytes=5,
        )
    assert exc_size.value.code == "FILE_TOO_LARGE"

    with pytest.raises(ImportFileSecurityError) as exc_rows:
        parse_uploaded_tabular_file(
            filename="rows.csv",
            content_type="text/csv",
            content=b"a\n1\n2\n3\n",
            max_rows=2,
        )
    assert exc_rows.value.code == "TOO_MANY_ROWS"

    with pytest.raises(ImportFileSecurityError) as exc_cols:
        parse_uploaded_tabular_file(
            filename="cols.csv",
            content_type="text/csv",
            content=b"a,b,c\n1,2,3\n",
            max_columns=2,
        )
    assert exc_cols.value.code == "TOO_MANY_COLUMNS"

    with pytest.raises(ImportFileSecurityError) as exc_cell:
        parse_uploaded_tabular_file(
            filename="cell.csv",
            content_type="text/csv",
            content=b"a\n" + (b"x" * 20) + b"\n",
            max_cell_length=10,
        )
    assert exc_cell.value.code == "CELL_TOO_LONG"

    macro_xlsx = _make_xlsx_bytes(
        ["product_code", "name", "base_uom"],
        [["P-1", "Hali", "m2"]],
        extra_entries={"xl/vbaProject.bin": b"macro-bytes"},
    )
    with pytest.raises(ImportFileSecurityError) as exc_macro:
        parse_uploaded_tabular_file(filename="macro.xlsx", content_type=None, content=macro_xlsx)
    assert exc_macro.value.code == "MACROS_FORBIDDEN"

    ext_link_xlsx = _make_xlsx_bytes(
        ["product_code", "name", "base_uom"],
        [["P-1", "Hali", "m2"]],
        extra_entries={"xl/externalLinks/externalLink1.xml": b"<externalLink/>"},
    )
    with pytest.raises(ImportFileSecurityError) as exc_link:
        parse_uploaded_tabular_file(filename="link.xlsx", content_type=None, content=ext_link_xlsx)
    assert exc_link.value.code == "EXTERNAL_LINKS_FORBIDDEN"

    traversal_xlsx = _make_xlsx_bytes(
        ["product_code", "name", "base_uom"],
        [["P-1", "Hali", "m2"]],
        extra_entries={"../evil.xml": b"<evil/>"},
    )
    with pytest.raises(ImportFileSecurityError) as exc_trav:
        parse_uploaded_tabular_file(filename="trav.xlsx", content_type=None, content=traversal_xlsx)
    assert exc_trav.value.code == "UNSAFE_ARCHIVE_PATH"

    many_members = {f"xl/dummy/{i}.xml": b"<d/>" for i in range(MAX_XLSX_ARCHIVE_MEMBERS + 5)}
    bomb_xlsx = _make_xlsx_bytes(
        ["product_code", "name", "base_uom"],
        [["P-1", "Hali", "m2"]],
        extra_entries=many_members,
    )
    with pytest.raises(ImportFileSecurityError) as exc_bomb:
        parse_uploaded_tabular_file(filename="bomb.xlsx", content_type=None, content=bomb_xlsx)
    assert exc_bomb.value.code == "ARCHIVE_BOMB"


def test_formula_injection_detection_and_export_neutralization() -> None:
    assert neutralize_csv_cell("=SUM(A1:A2)") == "'=SUM(A1:A2)"
    assert neutralize_csv_cell("+1+1") == "'+1+1"
    assert neutralize_csv_cell("normal") == "normal"

    for payload in ("=SUM(1,2)", " =CMD()", "+1+1", "@SUM(1,1)", "-1+1", "\t=1"):
        assert is_formula_injection_candidate(payload) is True

    csv_table = parse_uploaded_tabular_file(
        filename="p.csv",
        content_type="text/csv",
        content=(
            b"product_code,name,base_uom\n"
            b"P-1,\"=SUM(1,2)\",m2\n"
            b"P-2,+cmd,m2\n"
            b"P-3,\"@evil\",m2\n"
            b"P-4,-1,m2\n"
        ),
    )
    outcome = validate_products_table(csv_table, existing_product_codes=set())
    assert outcome.error_rows == 4
    assert outcome.valid_rows == 0
    assert all(err.code == "FORMULA_INJECTION" for err in outcome.errors)

    xlsx_bytes = _make_xlsx_bytes(
        ["product_code", "name", "base_uom"],
        [["P-10", '=HYPERLINK("https://evil","click")', "m2"]],
    )
    xlsx_table = parse_uploaded_tabular_file(filename="p.xlsx", content_type=None, content=xlsx_bytes)
    xlsx_outcome = validate_products_table(xlsx_table, existing_product_codes=set())
    assert xlsx_outcome.error_rows == 1
    assert xlsx_outcome.errors[0].code == "FORMULA_INJECTION"


def test_entity_validators_and_csv_templates() -> None:
    assert "order_no,customer_name,product_code" in render_csv_template(ImportEntityType.ORDERS)
    assert "machine_code,name,machine_type" in render_csv_template(ImportEntityType.MACHINES)
    assert "product_code,name,base_uom" in render_csv_template(ImportEntityType.PRODUCTS)

    # Products: missing header
    bad_hdr = parse_uploaded_tabular_file(
        filename="p.csv", content_type="text/csv", content=b"product_code,name\nP1,A\n"
    )
    p_hdr_out = validate_products_table(bad_hdr, existing_product_codes=set())
    assert p_hdr_out.errors[0].code == "MISSING_HEADER"

    # Machines: duplicate in file & DB
    m_table = parse_uploaded_tabular_file(
        filename="m.csv",
        content_type="text/csv",
        content=(
            b"machine_code,name,machine_type,capacity_per_hour,capacity_uom,status\n"
            b"L01,Loom 1,loom,50,m2,available\n"
            b"L01,Loom 1 Dup,loom,50,m2,available\n"
            b"L02,Loom Existing,loom,50,m2,available\n"
        ),
    )
    m_out = validate_machines_table(m_table, existing_machine_codes={"L02"})
    assert m_out.valid_rows == 1
    assert {e.code for e in m_out.errors} == {"DUPLICATE_IN_FILE", "DUPLICATE_IN_DB"}

    # Orders: unknown product, UOM mismatch, naive timestamp, inconsistent multi-line header
    o_table = parse_uploaded_tabular_file(
        filename="o.csv",
        content_type="text/csv",
        content=(
            b"order_no,customer_name,product_code,quantity,uom,order_date,requested_due_at,priority\n"
            b"O-1,Cust 1,P-GOOD,100,m2,2026-12-16,2026-12-20T12:00:00Z,1\n"
            b"O-1,Cust DIFF,P-GOOD,50,m2,2026-12-16,2026-12-20T12:00:00Z,1\n"
            b"O-2,Cust 2,P-MISS,100,m2,2026-12-16,2026-12-20T12:00:00Z,2\n"
            b"O-3,Cust 3,P-GOOD,100,adet,2026-12-16,2026-12-20T12:00:00,2\n"
        ),
    )
    o_out = validate_orders_table(
        o_table,
        existing_order_nos=set(),
        company_products_by_code={"P-GOOD": "m2"},
    )
    assert o_out.valid_rows == 1
    assert {e.code for e in o_out.errors} == {
        "INCONSISTENT_ORDER_HEADER",
        "UNKNOWN_PRODUCT",
        "UOM_MISMATCH",
        "TIMEZONE_REQUIRED",
    }
