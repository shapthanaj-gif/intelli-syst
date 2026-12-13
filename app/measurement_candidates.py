"""Bounded English-language measurement candidates; never verified facts."""
import re
from decimal import Decimal

NUM=r'\d+(?:,\d{3})*(?:\.\d+)?'
SCALE=r'(?:trillion|billion|million|thousand|tn|bn|mn|[kmbt])'
UNIT=r'(?:house sales|property sales|transactions|participants|patients|people|households|samples|milliseconds|seconds|megawatts|MW|kWh|degrees Celsius|per\s+cent|percent|%|trillion|billion|million|thousand|km²|km|kg|hectares?|tonnes?|dollars?|AUD|USD|EUR|GBP|LKR)'
PAT=re.compile(r'(?<![\w.,])(?:(?P<sign>[-+−])?\s*(?P<currency>AUD|USD|EUR|GBP|LKR|A\$|US\$|[$£€])\s*(?P<inner>[-+−])?(?P<a>'+NUM+r')(?:\s*(?P<scale>'+SCALE+r')\b)?|(?P<b>[-+−]?'+NUM+r')\s*(?P<unit>'+UNIT+r')(?!\w))(?!\w|[,.]\d)',re.I)
MULT={'thousand':1000,'k':1000,'million':10**6,'m':10**6,'mn':10**6,'billion':10**9,'b':10**9,'bn':10**9,'trillion':10**12,'t':10**12,'tn':10**12}

def clean(s): return ' '.join(s.split())

def mentions(text,url,section='',limit=20):
    out=[]
    for m in PAT.finditer(text):
        if m['sign'] and m['inner']: continue
        number=(m['a'] or m['b']).replace(',','').replace('−','-')
        if len(number)>15: continue
        value=Decimal(number)
        if (m['sign'] or m['inner']) in ('-','−'): value=-value
        unit=m['currency'] or m['unit']; scale=m['scale'] or (unit if unit.lower() in MULT else None)
        multiplier=MULT.get((scale or '').lower(),1)
        currency={'A$':'AUD','US$':'USD','£':'GBP','€':'EUR'}.get(unit,unit.upper() if unit.upper() in ('AUD','USD','EUR','GBP','LKR') else None)
        # $ alone is ambiguous; retain the symbol and leave currency unknown.
        prefix=text[max(0,m.start()-45):m.start()].rstrip()
        role='change' if re.search(r'\b(?:by|down|up)\s*$',prefix,re.I) else 'level' if re.search(r'\b(?:to|was|were|at|of)\s*$',prefix,re.I) else None
        # Preserve the literal magnitude; direction is a separate grounded hint.
        change=re.search(r'\b(?:growth|change|increase|decrease|decline|reduction|rise|fall)\s*(?:of|:)?\s*$',prefix,re.I)
        down=re.search(r'\b(?:decreased|declined|fell|dropped|reduced|down)(?:\s+by)?\s*$',prefix,re.I)
        if change or down or re.search(r'\b(?:increased|rose|grew|decreased|fell|declined)\s+by\s+an average of$',prefix,re.I): role='change'
        elif re.search(r'\b(?:yield|rate)\s*(?:of|:)?\s*$',prefix,re.I): role='rate'
        elif m['currency'] and role is None: role='level'
        if unit.lower() in ('house sales','property sales','transactions','participants','patients','people','households','samples'): role='count'
        literal_value=str(value*multiplier)
        signed_value=str(-abs(value*multiplier)) if down else literal_value
        out.append({'signed_value':signed_value,'direction_quote':down.group(0) if down else None,'raw':m.group().strip(),'value':str(value*multiplier),'unit':unit.strip() if not scale or m['currency'] else None,'scale':scale,'currency':currency,'role_hint':role,'context':text[max(0,m.start()-150):m.end()+150],'paragraph':text,'offset':m.start(),'section':section,'source_url':url,'metric':None,'geography':None,'observation_period':None,'status':'unverified_measurement_candidate'})
        if len(out)>=limit: break
    return out

