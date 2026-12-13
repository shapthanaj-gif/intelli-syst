import io
from openpyxl import Workbook
from app.processors import process_excel, route_and_extract

def workbook(rows):
    w=Workbook(); w.active.title="Data"
    for row in rows: w.active.append(row)
    b=io.BytesIO(); w.save(b); w.close(); return b.getvalue()

def test_excel_header_context():
    b=workbook([["Region","Count"],["Example",42],["Other",0]])
    result=process_excel(b)
    assert result["status"]=="success"
    assert "Region: Example | Count: 42" in result["text"]
    assert "Region: Other | Count: 0" in result["text"]
    assert result["sections"][1]["heading"]=="Data: row 2"
    assert route_and_extract("excel",b,"https://example.org/a.xlsx")==result

def test_excel_ambiguous_header():
    result=process_excel(workbook([["Count","Count"],[1,2]]))
    assert result["status"]=="partial_success"
    assert "Row: 1 | 2" in result["text"]

def test_excel_invalid():
    assert process_excel(b"invalid")["status"]=="failed"
