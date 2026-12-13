from app.phase2_search import candidate_relevant, compact_query

def test_unrelated_catalogue_metadata():
    topic='Residential property prices in Bringelly NSW Australia'
    assert not candidate_relevant(topic,topic,{'url':'https://data.nsw.gov.au/data/document.pdf','title':'Department of Education Annual Report 2013','snippet':'Government report'})
    assert candidate_relevant(topic,topic,{'url':'https://example.org/bringelly','title':'Bringelly NSW residential property prices','snippet':'Median house sale prices'})

def test_historical_legal_sources_not_excluded():
    topic='NSW Government Gazette 2007 land acquisition'
    assert candidate_relevant(topic,topic,{'url':'https://example.org/gazette','title':'NSW Government Gazette 2007 land acquisition'})

def test_compact_query():
    assert compact_query('Bringelly median price Source: Official reports')=='Bringelly median price'
