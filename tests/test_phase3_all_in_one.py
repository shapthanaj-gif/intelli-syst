
from bs4 import BeautifulSoup
from app.phase3_structured import html_rows,json_records,xml_records,contextual_split,aligned_candidates
from defusedxml import ElementTree
import io

def test_hierarchical_headers():
    t=BeautifulSoup('<table><tr><th rowspan="2">Place</th><th colspan="2">Price</th></tr><tr><th>2025</th><th>2026</th></tr><tr><td>A</td><td>12</td><td>14</td></tr></table>','html.parser').table
    assert html_rows(t)==['Place: A | Price / 2025: 12 | Price / 2026: 14']
def test_json_context():
    r=json_records({'unit':'kg','rows':[{'value':12}]})
    assert 'kg' in r[-1]['text'] and '12' in r[-1]['text'] and '$/rows/0' in r[-1]['text']
def test_xml_context():
    r=xml_records(ElementTree.fromstring('<root unit="kg"><value>12</value></root>'))
    assert 'kg' in r[-1]['text'] and '12' in r[-1]['text']
def test_chunk_context():
    r=contextual_split('Measurement: '+'x'*4000,'Table')
    assert all(len(x)<=1500 and 'Measurement:' in x for x in r)
def test_borderless_candidate():
    from reportlab.pdfgen import canvas
    import pypdfium2 as pdfium
    b=io.BytesIO();c=canvas.Canvas(b)
    for i,(a,v) in enumerate([('Metric','Value'),('Alpha','12'),('Beta','14')]):
        c.drawString(50,700-i*20,a);c.drawString(250,700-i*20,v)
    c.save()
    with pdfium.PdfDocument(b.getvalue()) as d:
        p=d[0]
        try: assert any('Alpha | 12' in x for x in aligned_candidates(p))
        finally:p.close()
