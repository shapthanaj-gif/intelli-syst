"""Australian property source discovery. Candidate registry is not a licence grant."""
import os
import re
from urllib.parse import urlsplit

# Candidate domains, tags. Enable only after reviewing access and reuse terms.
SOURCES = {
    'abs.gov.au': 'market quantitative economic population housing',
    'rba.gov.au': 'economic forecast interest inflation market',
    'data.gov.au': 'quantitative market housing environment',
    'housingdata.gov.au': 'housing rental market quantitative',
    'data.nsw.gov.au': 'nsw quantitative property environment infrastructure',
    'valuergeneral.nsw.gov.au': 'nsw property sales price market',
    'dcj.nsw.gov.au': 'nsw rental rent sales housing',
    'cotality.com': 'property market price sales forecast',
    'proptrack.com.au': 'property market price forecast',
    'domain.com.au': 'property market rental sales price',
    'realestate.com.au': 'property market rental sales price',
    'sqmresearch.com.au': 'rental rent vacancy yield investment market',
    'nhsac.gov.au': 'housing supply forecast market',
    'ahuri.edu.au': 'housing rental research forecast',
    'anz.com.au': 'economic forecast interest market',
    'bom.gov.au': 'environment climate flood weather',
    'ga.gov.au': 'environment hazard flood spatial',
    'epa.nsw.gov.au': 'nsw environment pollution contamination',
    'seed.nsw.gov.au': 'nsw environment flood spatial',
    'treasury.gov.au': 'economic forecast inflation housing',
    'apra.gov.au': 'economic lending mortgage finance',
    'infrastructureaustralia.gov.au': 'infrastructure transport development',
    'planningportal.nsw.gov.au': 'nsw infrastructure planning zoning development',
    'opendata.transport.nsw.gov.au': 'nsw infrastructure transport',
    'myschool.edu.au': 'infrastructure school education',
    'ato.gov.au': 'investment tax rental',
    'moneysmart.gov.au': 'investment risk finance',
    'housingaustralia.gov.au': 'housing investment affordability',
    'data.aurin.org.au': 'quantitative spatial housing infrastructure',
}


def approved_domains():
    return {d.strip().lower() for d in os.getenv('AXIO_APPROVED_SOURCE_DOMAINS', '').split(',')} & SOURCES.keys()


def matches_domain(url, domain):
    try:
        p = urlsplit(url)
        h = (p.hostname or '').lower().rstrip('.')
        return p.scheme in ('http', 'https') and not p.username and not p.password and (h == domain or h.endswith('.' + domain))
    except (ValueError, TypeError):
        return False


def select_domains(context, query, limit=2):
    words = set(re.findall(r'[a-z]+', (context + ' ' + query).lower()))
    # Do not route unrelated global/academic queries into Australian property sources.
    if not words & {'australia','australian','nsw','sydney','melbourne','bringelly','queensland','victoria','perth','brisbane','adelaide','tasmania','canberra','darwin'}:
        return []
    aliases = {'prices':'price','rentals':'rental','forecasting':'forecast','environmental':'environment','statistics':'quantitative','schools':'school','flooding':'flood','rates':'interest'}
    words |= {aliases[w] for w in words if w in aliases}
    approved = approved_domains()
    ranked = [(len(words & set(tags.split())), d) for d,tags in SOURCES.items() if d in approved]
    return [d for score,d in sorted(ranked, key=lambda x:(-x[0], not x[1].endswith('.gov.au'),x[1])) if score][:limit]
