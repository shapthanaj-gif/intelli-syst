import asyncio
from app.phase3_extensions import nearest, shingles, browser_slot

def test_phase3_near_duplicate_preserves_changed_value():
    a=' '.join(f'Observation {i} was recorded during the survey.' for i in range(40))
    b=a.replace('Observation 20','Observation 999')
    (doc,score),_=nearest(b,[('A',shingles(a))])
    assert doc=='A' and 0.85<=score<1

def test_phase3_unrelated_not_near_duplicate():
    assert nearest('completely unrelated words '*30,[('A',shingles('original research data '*30))])[0][0] is None

def test_phase3_global_render_slots():
    async def run():
        active=peak=0
        async def job():
            nonlocal active,peak
            async with browser_slot():
                active+=1;peak=max(peak,active)
                await asyncio.sleep(.03)
                active-=1
        await asyncio.gather(*(job() for _ in range(6)))
        assert peak==2
    asyncio.run(run())

def test_phase3_ocr_fallback_preserves_page(monkeypatch):
    import app.processors as p
    class Page:
        def extract_text(self):return ''
    class Reader:
        is_encrypted=False;metadata=None;pages=[Page()]
    monkeypatch.setattr(p,'PdfReader',lambda *a:Reader())
    monkeypatch.setattr(p,'ocr_pages',lambda body,pages:{1:'Recovered scanned research text.'})
    monkeypatch.setattr(p,'pdf_tables',lambda *a:([],[]))
    result=p.process_pdf(b'fixture')
    assert result['status']=='partial_success' and result['error_type']=='ocr_unverified'
    assert result['sections'][0]['page_numbers']==[1]
    assert 'tesseract' in result['method']

def test_phase3_real_pdf_table():
    import pytest,io
    pytest.importorskip('pypdfium2')
    canvas=pytest.importorskip('reportlab.pdfgen.canvas')
    from app.processors import process_pdf
    b=io.BytesIO();c=canvas.Canvas(b)
    for x in (72,200,330):c.line(x,650,x,730)
    for y in (650,690,730):c.line(72,y,330,y)
    for x,y,t in [(80,710,'Metric'),(210,710,'Value'),(80,670,'Precision'),(210,670,'90%')]:c.drawString(x,y,t)
    c.save();r=process_pdf(b.getvalue())
    assert any(s['text']=='Metric | Value\nPrecision | 90%' and s['page_numbers']==[1] for s in r['sections'])

def test_phase3_real_scanned_pdf():
    import pytest,io,shutil,os
    if not (os.getenv('AXIO_TESSERACT_EXE') or shutil.which('tesseract')):pytest.skip('Tesseract unavailable')
    pytest.importorskip('pypdfium2')
    canvas=pytest.importorskip('reportlab.pdfgen.canvas')
    from PIL import Image,ImageDraw,ImageFont
    from reportlab.lib.utils import ImageReader
    from app.processors import process_pdf
    try:font=ImageFont.truetype('DejaVuSans.ttf',44)
    except OSError:
        try:font=ImageFont.truetype('arial.ttf',44)
        except OSError:pytest.skip('Fixture font unavailable')
    im=Image.new('RGB',(1000,250),'white');ImageDraw.Draw(im).text((25,70),'Research observation: 90 percent.',font=font,fill='black')
    b=io.BytesIO();c=canvas.Canvas(b,pagesize=(500,125));c.drawImage(ImageReader(im),0,0,500,125);c.save()
    r=process_pdf(b.getvalue())
    assert r['status']=='partial_success' and '90 percent' in r['text'] and r['ocr_pages']==[1]
