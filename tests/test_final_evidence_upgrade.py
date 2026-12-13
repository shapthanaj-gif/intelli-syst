from app.final_evidence import attribution, measurement_priority, comparison_hints

def test_attribution_exact():
    text='Values derived from Example Agency settled-sale records.'
    name,quote=attribution(text)
    assert name=='Example Agency' and quote in text

def test_measurement_priority():
    assert measurement_priority('Median price: $745,900','median price') > measurement_priority('Median price chart','median price')

def test_comparison_hint_not_fact():
    rows=[{'source_id':'a','span_id':'A','quote':'Median price $100'}, {'source_id':'b','span_id':'B','quote':'Median price $200'}]
    assert comparison_hints(rows,{})[0]['status'].startswith('potential_difference')
