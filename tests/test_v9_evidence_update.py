from app.evidence_context import context_hints
from app.phase5_verification import bounded_candidates, anchored_followup


def test_chart_window_not_history_span():
    text='The chart shows median house price over the past 24 years to 26 Nov 2026.\nCurrent median price: $745,900\nWe use the median sale price over the 12 months prior to each date on the chart.'
    h=context_hints(text)
    assert 'past 24 years' in h['observation_period_mentions']
    assert 'over the 12 months prior to each date on the chart' in h['observation_period_mentions']
    assert h['reference_date_mentions']==['to 26 Nov 2026']
    assert not h['data_update_dates']
    shown=bounded_candidates([{'chunk_id':'a','text':text,'metadata':{}}],{'description':'median price'})[0]
    assert shown['text']==text
    assert shown['context_hints']['reference_date_mentions']==['to 26 Nov 2026']


def test_quarter_and_update_separate():
    h=context_hints('In the June quarter 2025, output was 42. Data updated 2026-12-01.')
    assert 'June quarter 2025' in h['observation_period_mentions']
    assert h['data_update_dates'][0]['date']=='2026-12-01'


def test_followup_preserves_subject():
    q=anchored_followup('Residential property prices in Bringelly NSW Australia','Current median house price','current_median_house_price, observation_period')
    assert all(x in q for x in ['Bringelly','NSW','Australia','observation period'])
    assert '_' not in q
    q=anchored_followup('Water quality in Lake Victoria','Annual nitrate concentrations','sampling_method')
    assert 'Lake Victoria' in q and 'sampling method' in q
