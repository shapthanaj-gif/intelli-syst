import asyncio
import io
from app.content import clean_sections, build_output
from app.processors import process_html, process_pdf
from app.schemas import Phase2Handoff
from app.manager import create_batch
from app.fetcher import RawResponse
from pypdf import PdfWriter


def test_phase3_methodology_notes_preserved():
    result=process_html(b'<main><h2>Results</h2><p>Median $745,900.</p><h2>Notes</h2><p>Rolling 12 month median.</p><h2>References</h2><p>Bibliography only.</p></main>', 'https://example.org')
    sections=clean_sections(result['sections'],'webpage')
    assert 'Rolling 12 month median.' in ' '.join(x['text'] for x in sections)
    assert 'Bibliography only.' not in result['text']


def test_phase3_repeated_measurements_and_labels_preserved():
    sections=[{'heading':f'Page {i}', 'text':f'Confidential\nMedian house price\n$745,900\nPage {i}', 'page_numbers':[i]} for i in range(1,4)]
    cleaned=clean_sections(sections,'pdf')
    assert len(cleaned)==3
    assert all(x['text']=='Median house price\n$745,900' for x in cleaned)


def test_phase3_blank_pdf_reports_ocr_required():
    writer=PdfWriter();writer.add_blank_page(100,100);buf=io.BytesIO();writer.write(buf)
    result=process_pdf(buf.getvalue())
    assert result['status']=='failed' and result['error_type']=='ocr_required'


def test_phase3_mixed_pdf_partial(monkeypatch):
    import app.processors as p
    class Page:
        def __init__(self,text):self.text=text
        def extract_text(self):return self.text
    class Reader:
        is_encrypted=False;metadata=None
        pages=[Page('A readable page with substantial research content.'),Page('')]
    monkeypatch.setattr(p,'PdfReader',lambda *a:Reader())
    result=p.process_pdf(b'fixture')
    assert result['status']=='partial_success' and result['missing_pages']==[2]
    assert result['sections'][0]['page_numbers']==[1]


def test_phase3_partial_handoff_warning():
    h=Phase2Handoff(research_id='RES-P3',research_topic='Test',sources=[{'source_id':'S1','url':'https://example.org'}])
    body=b'<main><p>Useful observation.</p></main>'
    ext=process_html(body,h.sources[0].url)
    out=build_output(h,create_batch(h),{'S1':{'status':ext['status'],'error_type':ext['error_type'],'extraction':ext,'raw':RawResponse(h.sources[0].url)}})
    assert out.phase_status=='completed_with_warnings' and out.handoff.status=='ready'
    assert out.failures[0].acquisition_status=='partial_success'
    assert out.chunks[0].source_id=='S1'


def test_phase3_browser_scope_concurrent(monkeypatch):
    import app.acquire as a
    closed=[]
    class Pool:
        async def close(self):closed.append(self)
    monkeypatch.setattr(a,'BrowserPool',Pool)
    async def run():
        async def job():
            async with a.acquisition_browser() as pool:
                await asyncio.sleep(0)
                assert a._pool.get() is pool
                return pool
        p1,p2=await asyncio.gather(job(),job())
        assert p1 is not p2 and set(closed)=={p1,p2}
        assert a._pool.get() is None
    asyncio.run(run())
