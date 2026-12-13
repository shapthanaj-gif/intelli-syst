from app.query_optimizer import variants, key

def test_separate_model_query():
    q=variants('Residential property prices in Bringelly NSW Australia',None,'Current median price','Bringelly NSW Australia median property price')
    assert q[0]=='Bringelly NSW Australia median property price'
    assert len(q)<=3 and len({key(x) for x in q})==len(q)

def test_reject_missing_location_and_malformed_requirement():
    q=variants('Residential property prices in Bringelly NSW Australia','Bringelly NSW','Median price Bring:ely','Sydney median price')
    assert all('Bringelly' in x and 'NSW' in x for x in q)
    assert all('Bring:ely' not in x and 'Sydney' not in x for x in q)

def test_legal_period_preserved():
    q=variants('NSW land acquisition law 2007',None,'Court judgments','NSW land acquisition law judgments')
    assert all('2007' in x for x in q)
