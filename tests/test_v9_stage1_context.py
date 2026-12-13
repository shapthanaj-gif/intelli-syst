from app.evidence_context import measurement_hints, context_hints
from app.phase5_verification import bounded_candidates

CHART = ('The chart below shows the median house price in Bringelly, NSW over the past 24 years to 26 Nov 2026 .\n'
         'Current median price: $745,900\nAll time 5 years 1 year\n0 500K 1M 2003 2026\n'
         'How we calculate this: For individual suburbs, we use the median sale price over the 12 months prior\n'
         'to each date on the chart.')

def test_multiline_window_and_chart_context():
    h=context_hints(CHART)
    assert h['measurement_window_mentions']==['over the 12 months prior\nto each date on the chart']
    row=measurement_hints(CHART)[0]
    p=row['context_proposals']
    assert p['metric']['value']=='median house price'
    assert p['geography']['value']=='Bringelly, NSW'
    assert p['observation_window']['value']=='12 months'
    assert p['historical_coverage']['value']=='24 years'
    assert all(v['quote'] in CHART for v in p.values())
    assert row['currency'] is None

def test_shared_heading_and_direction():
    text='In the June quarter 2025, the price of a three-bedroom house in Cobbitty - Bringelly:\nincreased by 6.5% to $1,172,000\ndecreased by 0.8% compared with one year earlier\nincreased by an average of 9.9% per annum compared with five years earlier'
    rows=measurement_hints(text)
    assert len(rows)==4
    assert rows[2]['value']=='0.8' and rows[2]['signed_value']=='-0.8'
    assert rows[2]['context_proposals']['geography']['value']=='Cobbitty - Bringelly'
    assert rows[3]['context_proposals']['comparison_period']['value']=='compared with five years earlier'
    assert all(v['quote'] in text for r in rows for v in r['context_proposals'].values())

def test_counts_and_roles():
    rows=measurement_hints('Annual capital growth of 11.28%. There were 17 house sales. Rental yield of 1.38%.')
    assert [r['role_hint'] for r in rows]==['change','count','rate']
    assert rows[1]['value']=='17'

def test_no_heading_leak():
    rows=measurement_hints('In the June quarter 2025, the price of a house in A:\nincreased by 2%\n\nRevenue was $500.')
    assert 'geography' not in rows[-1]['context_proposals']

def test_abbreviated_period():
    assert 'Jun-25' in context_hints('Type | Jun-25 | Annual Change')['observation_period_mentions']

def test_hint_cap_retains_exact_text():
    c={'chunk_id':'a','text':CHART,'metadata':{}}
    result=bounded_candidates([c],{'description':'median house price'})[0]
    assert result['text']==CHART
    assert result['measurement_hints'][0]['proposals']['observation_window']=='12 months'
    assert len(result['measurement_hints'])<=3
