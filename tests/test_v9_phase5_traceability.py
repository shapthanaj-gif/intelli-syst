from app.phase5_verification import alias_candidates, resolve_chunk_id, validate_passages, Passage


def test_alias_roundtrip():
    shown=[{'chunk_id':'CHUNK-abc','text':'Median price is $745,900.'}]
    model, aliases=alias_candidates(shown)
    assert model[0]['chunk_id']=='C1'
    assert shown[0]['chunk_id']=='CHUNK-abc'
    assert resolve_chunk_id('C1',aliases)=='CHUNK-abc'
    assert resolve_chunk_id('CH-abc',aliases) is None
    assert resolve_chunk_id('C2',aliases) is None


def test_passage_validation_and_diagnostics():
    text='Median price is $745,900. Observation period is 12 months.'
    byid={'CHUNK-abc':{'text':text}}
    shown={'CHUNK-abc':text}
    quote='Median price is $745,900.'
    passages=[Passage(chunk_id='C1',quote=quote),Passage(chunk_id='C1',quote=quote),Passage(chunk_id='C2',quote=quote),Passage(chunk_id='C1',quote='Median price is $900,000.')]
    valid,rejected=validate_passages(passages,{'C1':'CHUNK-abc'},shown,byid)
    assert len(valid)==1 and valid[0][0]=='CHUNK-abc'
    assert [r['reason'] for r in rejected]==['duplicate_passage','unknown_chunk_id','quote_not_verbatim']


def test_no_quotes_outside_shown_window():
    quote='Observation period is 12 months.'
    valid,rejected=validate_passages([Passage(chunk_id='C1',quote=quote)],{'C1':'CHUNK-abc'},{'CHUNK-abc':'Median price is $745,900.'},{'CHUNK-abc':{'text':quote}})
    assert not valid and rejected[0]['reason']=='quote_not_verbatim'
