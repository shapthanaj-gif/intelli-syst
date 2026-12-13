"""Live provider adapters and traceable normalized source selection."""
import asyncio, hashlib, re, uuid, sys, json, logging, time, os
log=logging.getLogger(__name__)
from urllib.parse import urlsplit,urlunsplit,parse_qsl,urlencode
import httpx
from sqlalchemy import select
from datetime import datetime, timedelta, timezone
from app.database.session import get_db_session
from app.database.models import SearchExecutionRow,RawSearchResultRow,NormalizedSearchResultRow,SourceRow,ResearchSourceRow,QuerySourceDiscoveryRow,SearchQueryRow,ResearchJobRow
from app.config.settings import get_settings
from app.source_registry import select_domains, matches_domain
from app.query_optimizer import variants, key as query_key

def uid(): return uuid.uuid4().hex

def canonical(url):
    try:
        p=urlsplit(url)
        if p.scheme not in ('https','http') or not p.hostname or p.username or p.password: return None
        host=p.hostname.lower(); port=p.port
        netloc=('['+host+']' if ':' in host else host)+(f':{port}' if port and (p.scheme,port) not in [('https',443),('http',80)] else '')
        query=urlencode([(k,v) for k,v in parse_qsl(p.query,keep_blank_values=True) if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid')])
        value=urlunsplit((p.scheme,netloc,p.path or '/',query,''))
        return value if len(value)<=2048 else None
    except (ValueError,TypeError): return None

def category(url):
    h=(urlsplit(url).hostname or '').lower()
    if h.endswith(('.gov','.gov.au','.gov.uk','.govt.nz')): return 'government'
    if h.endswith(('.edu','.edu.au','.ac.uk')) or h in ('doi.org','arxiv.org','pubmed.ncbi.nlm.nih.gov'): return 'academic'
    if h in ('reuters.com','www.reuters.com','bbc.com','www.bbc.com','abc.net.au','www.abc.net.au'):return 'news'
    return 'other'

def source_id(url): return 'SRC-'+hashlib.sha256(url.encode()).hexdigest()[:40]

async def ddgs(query):
    global _ddgs_unavailable
    if _ddgs_unavailable: raise SearchDependencyUnavailable("DDGS dependency unavailable")
    # Unlike to_thread, cancellation terminates the search subprocess.
    proc=await asyncio.create_subprocess_exec(sys.executable,'-m','app.search_worker',query,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    try:
        stdout,stderr=await asyncio.wait_for(proc.communicate(),timeout=20)
        if proc.returncode:
            log.warning('DDGS worker failed code=%s stderr=%s',proc.returncode,stderr.decode(errors='replace')[-500:])
            if any(marker in stderr.decode(errors='replace') for marker in ('DLL load failed', 'Application Control policy', 'ModuleNotFoundError', 'ImportError')):
                _ddgs_unavailable=True
                raise SearchDependencyUnavailable('DDGS native dependency blocked')
            raise RuntimeError('DDGS worker failed')
        if stderr:log.info("DDGS worker: %s",stderr.decode(errors="replace")[-500:])
        raw=json.loads(stdout)
        return raw,[dict(url=x.get('href'),title=x.get('title'),snippet=x.get('body')) for x in raw]
    finally:
        if proc.returncode is None:
            try:proc.kill()
            except ProcessLookupError:pass
            await proc.communicate()


class SearchDependencyUnavailable(RuntimeError):
    pass

_ddgs_unavailable = False

async def independent_web(query):
    """Official Brave API, if configured; otherwise permission-checked HTML."""
    import os
    from bs4 import BeautifulSoup
    from urllib.robotparser import RobotFileParser
    from urllib.parse import urljoin, parse_qs
    agent = 'AxioResearch/1.0'
    key = os.getenv('BRAVE_SEARCH_API_KEY')
    async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as c:
        if key:
            r = await c.get('https://api.search.brave.com/res/v1/web/search', params={'q':query,'count':8}, headers={'X-Subscription-Token':key,'Accept':'application/json'})
            r.raise_for_status()
            raw=r.json()
            return raw,[dict(url=x.get('url'),title=x.get('title'),snippet=x.get('description')) for x in raw.get('web',{}).get('results',[])]
        endpoint='https://html.duckduckgo.com/html/'
        robots=await c.get('https://html.duckduckgo.com/robots.txt',headers={'User-Agent':agent})
        # Fail closed on missing, restricted or ambiguous policy.
        robots.raise_for_status()
        if not robots.text.strip() or '<html' in robots.text.lower():
            raise RuntimeError('search robots policy unavailable')
        policy=RobotFileParser(); policy.parse(robots.text.splitlines())
        if not policy.can_fetch(agent,endpoint):
            raise RuntimeError('search endpoint disallowed by robots policy')
        if policy.crawl_delay(agent) or policy.request_rate(agent):
            raise RuntimeError('search endpoint requires configured rate policy')
        r=await c.get(endpoint,params={'q':query},headers={'User-Agent':agent})
        r.raise_for_status()
        soup=BeautifulSoup(r.text,'html.parser')
        hits=[]
        for a in soup.select('a.result__a')[:8]:
            url=urljoin(endpoint,a.get('href',''))
            p=urlsplit(url)
            if p.hostname in ('duckduckgo.com','html.duckduckgo.com','www.duckduckgo.com') and p.path.startswith('/l/'):
                url=parse_qs(p.query).get('uddg',[''])[0]
            if not canonical(url):continue
            parent=a.find_parent(class_='result')
            snippet=parent.select_one('.result__snippet') if parent else None
            hits.append(dict(url=url,title=a.get_text(' ',strip=True),snippet=snippet.get_text(' ',strip=True) if snippet else ''))
        if not hits: raise RuntimeError('search returned no parseable results')
        return {'provider':'permission_checked_html','hits':hits},hits

async def general_web(query):
    import os
    if os.getenv("AXIO_DISABLE_DDGS", "0") == "1":
        return await independent_web(query)

    try:
        raw,hits=await ddgs(query)
        if any(canonical(h.get('url')) for h in hits):
            return raw,hits
        log.info("DDGS returned no usable URLs; allowing query alternative recovery")
        return raw, []
    except (SearchDependencyUnavailable, RuntimeError, asyncio.TimeoutError, ValueError) as exc:
        log.warning("DDGS unavailable: %s",type(exc).__name__)
    return await independent_web(query)


async def crossref(query):
    async with httpx.AsyncClient(timeout=15,trust_env=False) as client:
        r=await client.get('https://api.crossref.org/works',params={'query.bibliographic':query,'rows':4});r.raise_for_status();raw=r.json()
    hits=[]
    for x in raw.get('message',{}).get('items',[]):
        parts=x.get('published',{}).get('date-parts',[[]])[0]
        hits.append(dict(url=x.get('URL'),title=' '.join(x.get('title',[])),snippet=x.get('abstract'),published_date='-'.join(map(str,parts)) or None))
    return raw,hits

async def openalex(query):
    import os
    params={'search':query,'per-page':4}
    if os.getenv('OPENALEX_API_KEY'):params['api_key']=os.environ['OPENALEX_API_KEY']
    async with httpx.AsyncClient(timeout=15,trust_env=False) as c:
        r=await c.get('https://api.openalex.org/works',params=params);r.raise_for_status();raw=r.json()
    return raw,[dict(url=(x.get('primary_location') or {}).get('landing_page_url') or x.get('doi'),title=x.get('display_name'),published_date=x.get('publication_date')) for x in raw.get('results',[])]

async def australian_open_data(query):
    # CKAN catalogue discovery; resource URLs are verified by the acquisition layer.
    async with httpx.AsyncClient(timeout=15,trust_env=False) as c:
        r=await c.get('https://data.gov.au/data/api/3/action/package_search',params={'q':query,'rows':4});r.raise_for_status();raw=r.json()
    hits=[]
    for x in raw.get('result',{}).get('results',[]):
        for resource in x.get('resources',[])[:3]:
            if resource.get('url'):hits.append(dict(url=resource['url'],title=' â€” '.join(filter(None,[x.get('title'),resource.get('name')])),snippet=' '.join(filter(None,[x.get('notes'),resource.get('description')]))))
    return raw,hits

async def searx(query):
    async with httpx.AsyncClient(timeout=15,trust_env=False) as c:
        r=await c.get(get_settings().searxng_url.rstrip('/')+'/search',params={'q':query,'format':'json'});r.raise_for_status();raw=r.json()
    return raw,[dict(url=x.get('url'),title=x.get('title'),snippet=x.get('content')) for x in raw.get('results',[])[:5]]

def tokens(s): return set(re.findall(r'[^\W_]{3,}',str(s).lower()))-{'the','and','for','with','about','from','find','research'}

_GENERIC={'data','source','sources','official','report','reports','current','historical','change','statistics','information','providers','methodology','consistent','analysis','study','market'}

def topical_terms(text):
    return {w.rstrip('s') for w in tokens(text)-_GENERIC if not w.isdigit()}

def candidate_relevant(topic, query, hit):
    # Metadata screening only; content still needs verification. Domain names are not evidence.
    if os.getenv('AXIO_V27','0')=='1':
        from urllib.parse import unquote
        path=unquote(urlsplit(hit.get('url') or '').path).lower()
        if re.search(r'\.(?:png|jpe?g|gif|webp|svg|ico|avif)$',path): return False
        # V27.1: retain original academic metadata guard.
        original_focus = topical_terms(topic)
        original_available = topical_terms(
            str(hit.get('title') or '') + ' ' +
            str(hit.get('snippet') or '') + ' ' + path
        )
        if (
            category(hit.get('url') or '') == 'academic'
            and len(original_focus) >= 5
            and len(original_focus & original_available)
                / len(original_focus) < .6
        ):
            return False

        focus=topical_terms(query) or topical_terms(topic)
        available=topical_terms(str(hit.get('title') or '')+' '+str(hit.get('snippet') or '')+' '+path)
        extra=focus-topical_terms(topic)
        if extra and not extra & available: return False
        return not focus or (len(focus & available)>=min(2,len(focus)) and len(focus & available)/len(focus)>=.4)
    focus=topical_terms(topic) or topical_terms(query)
    if not focus:return True
    from urllib.parse import unquote
    path=unquote(urlsplit(hit.get('url') or '').path)
    available=topical_terms(str(hit.get('title') or '')+' '+str(hit.get('snippet') or '')+' '+path)
    matches=focus & available
    if category(hit.get("url") or "") == "academic" and len(focus)>=5 and len(matches)/len(focus)<.6:
        return False
    return len(matches)>=min(2,len(focus)) and len(matches)/len(focus)>=.25

def compact_query(query):
    query = re.split(r"\bsource\s*:", query, maxsplit=1, flags=re.I)[0].strip() or query
    value=re.split(r'\\bsource\\s*:',query,maxsplit=1,flags=re.I)[0].strip()
    value=re.sub(r'\b(?:additional independent original evidence|independent original evidence|published evidence)\b',' ',value,flags=re.I)
    return ' '.join(value.split()) or query


async def search(rid,topic,objective,queries,max_sources=12,providers=None,excluded=None):
    universal = providers is None
    if universal:
        async def registry_search(query):
            domains=select_domains(str(topic)+' '+str(objective),query)
            async def scoped(domain):
                raw,hits=await general_web(f'{query} site:{domain}')
                return raw,[h for h in hits if matches_domain(h.get('url'),domain)]
            results=await asyncio.gather(*(scoped(d) for d in domains),return_exceptions=True)
            if results and all(isinstance(r,Exception) for r in results):
                raise RuntimeError('Registry search unavailable')
            good=[r for r in results if not isinstance(r,Exception)]
            return [r[0] for r in good],[h for r in good for h in r[1]]
        providers=([('searxng',searx)] if get_settings().searxng_url else [])+[('ddgs',general_web)]
        if any(re.search(r'\b(australia|australian|nsw|queensland|victoria|sydney|melbourne)\b',q['query_text'],re.I) for q in queries):providers.append(('australian_open_data',australian_open_data))
        providers += [('trusted_registry',registry_search),('crossref',crossref),('openalex',openalex)]
    sem=asyncio.Semaphore(get_settings().search_concurrency)
    async def one(q):
        attempts=[]
        async with sem:
            general_success=False
            any_success=False
            for name,fn in providers:
                if universal and name in ('ddgs','searxng') and general_success: continue
                if universal and name in ('crossref','openalex') and any_success and not re.search(r'\b(academic|literature|journal|peer.reviewed|research papers?)\b',q['query_text'],re.I): continue
                for attempt in range(1,2 if universal else 3):
                    try:
                        raw,hits=await asyncio.wait_for(fn(compact_query(q['query_text']) if universal else q['query_text']),25)
                        hits=[h for h in hits if canonical(h.get('url'))]
                        attempts.append((name,attempt,{'executed_query':compact_query(q['query_text']),'results':raw} if universal else raw,hits,None))
                        break
                    except Exception as e:
                        attempts.append((name,attempt,{'executed_query':compact_query(q['query_text'])},[],type(e).__name__))
                        if attempt==1 and not universal: await asyncio.sleep(.5)
                if universal and name in ('ddgs','searxng'):
                    alternatives=q.get('query_alternatives') or variants(topic,requirement=q['query_text'])
                    attempted={query_key(compact_query(q['query_text']))}
                    for alternate in alternatives:
                        alternate=compact_query(alternate)
                        if len({(urlsplit(canonical(h.get('url'))).hostname or '').removeprefix('www.') for a in attempts for h in a[3] if candidate_relevant(topic,q['query_text'],h) and canonical(h.get('url')) not in (excluded or set())}) >= 3:break
                        if os.getenv('AXIO_V27','0')=='1' and query_key(alternate)==query_key(topic):continue
                        if query_key(alternate) in attempted or len(attempted)>=3:continue
                        attempted.add(query_key(alternate))
                        try:
                            raw,hits=await asyncio.wait_for(fn(alternate),25)
                            hits=[h for h in hits if canonical(h.get('url'))]
                            attempts.append((name,len(attempted),{'executed_query':alternate,'results':raw},hits,None))
                        except Exception as e:
                            attempts.append((name,len(attempted),{'executed_query':alternate},[],type(e).__name__))
                if (any(candidate_relevant(topic,q['query_text'],h) for a in attempts if a[0]==name for h in a[3]) if universal else bool(attempts[-1][3])):
                    any_success=True
                    if name in ('ddgs','searxng'):
                        general_success = len({
                            (urlsplit(canonical(h.get('url'))).hostname or '').removeprefix('www.')
                            for a in attempts if a[0] in ('ddgs','searxng') for h in a[3]
                            if candidate_relevant(topic,q['query_text'],h)
                            and canonical(h.get('url')) not in (excluded or set())
                        }) >= min(3,max_sources)
                    if not universal: break
        return q,attempts
    started=time.monotonic()
    results=await asyncio.gather(*(one(q) for q in queries))
    search_elapsed=round(time.monotonic()-started,3)
    by_url={}; errors=[]; empty_results=[]; occurrences=[]; diagnostics=[]
    with get_db_session(write=True) as db:
        for q,attempts in results:
            qr=db.scalar(select(SearchQueryRow).where(SearchQueryRow.research_id==rid,SearchQueryRow.query_id==q['query_id']))
            if qr: qr.status='completed' if any((candidate_relevant(topic,q['query_text'],h) if universal else True) for a in attempts for h in a[3]) else 'failed'
            for name,attempt,raw,hits,error in attempts:
                eid=uid(); rawid=uid(); db.add(SearchExecutionRow(execution_id=eid,research_id=rid,query_id=q['query_id'],provider=name,attempt_number=attempt,status='failed' if error else 'completed',error_type=error))
                db.add(RawSearchResultRow(raw_result_id=rawid,research_id=rid,query_id=q['query_id'],execution_id=eid,provider=name,request_status='failed' if error else 'completed',raw_response_json={'payload':raw}))
                diagnostics.append(dict(query_id=q['query_id'],provider=name,attempt=attempt,executed_query=raw.get('executed_query',q['query_text']) if isinstance(raw,dict) else q['query_text'],normalized_candidates=len(hits),metadata_eligible=sum(1 for h in hits if not universal or candidate_relevant(topic,q['query_text'],h)),error=error))
                if error: errors.append({'query_id':q['query_id'],'provider':name,'error':error})
                elif not hits:empty_results.append({'query_id':q['query_id'],'provider':name})
                for rank,h in enumerate(hits,1):
                    u=canonical(h.get('url'))
                    if not u:continue
                    host=urlsplit(u).hostname; title=str(h.get('title') or '')[:2000]; snippet=str(h.get('snippet') or '')[:5000]; cat=category(u)
                    db.add(NormalizedSearchResultRow(search_result_id=uid(),raw_result_id=rawid,research_id=rid,query_id=q['query_id'],provider=name,title=title,url=u,snippet=snippet,domain=host,published_date=h.get('published_date'),rank=rank))
                    if universal and not candidate_relevant(topic,q['query_text'],h):continue
                    overlap=len(tokens(q['query_text']) & tokens(title+' '+snippet+' '+u))/max(1,len(tokens(q['query_text'])))
                    score=overlap+(.12 if overlap and cat in ('government','academic') else 0)+.1/rank
                    if urlsplit(u).path in ('','/') and not urlsplit(u).query:score-=.25
                    e=by_url.setdefault(u,dict(source_id=source_id(u),url=u,title=title,domain=host,source_type=cat,associated_queries=[],associated_subtopics=[],associated_requirements=[],relevance_score=score))
                    for key,val in [('associated_queries',q['query_id']),('associated_subtopics',q['subtopic_id']),('associated_requirements',q['requirement_id'])]:
                        if val not in e[key]:e[key].append(val)
                    e['relevance_score']=max(e['relevance_score'],score)
                    occurrences.append((u,q,eid,rank,snippet))
        # Recent failures from the same tenant are ranking hints, not a permanent blacklist.
        tenant=db.scalar(select(ResearchJobRow.tenant_id).where(ResearchJobRow.research_id==rid))
        if tenant is not None and by_url:
            cutoff=datetime.now(timezone.utc)-timedelta(days=1)
            failures=set(db.scalars(select(ResearchSourceRow.source_id).join(ResearchJobRow,ResearchJobRow.research_id==ResearchSourceRow.research_id).where(ResearchJobRow.tenant_id==tenant,ResearchSourceRow.source_id.in_([e['source_id'] for e in by_url.values()]),ResearchSourceRow.error_type.in_(['not_found','access_forbidden','rate_limited']),ResearchSourceRow.last_used_at>=cutoff)))
            for e in by_url.values():
                if e['source_id'] in failures:e['relevance_score']-=0.65
        ranked=sorted((e for u,e in by_url.items() if u not in (excluded or set()) and (not universal or e['relevance_score']>=0)),key=lambda e:(-e['relevance_score'],-len(e['associated_queries']),e['url']))
        selected=[];selected_ids=set()
        # Allocate coverage across requirements before filling remaining ranked slots.
        for target in (1,2):
            for q in queries:
                if len(selected)>=max_sources:break
                ir=q['requirement_id']
                covered=[e for e in selected if ir in e['associated_requirements']]
                if len(covered)>=target:continue
                domains={e['domain'].removeprefix('www.') for e in covered}
                options=[e for e in ranked if e['source_id'] not in selected_ids and ir in e['associated_requirements']]
                match=next((e for e in options if e['domain'].removeprefix('www.') not in domains),None) or next(iter(options),None)
                if match:selected.append(match);selected_ids.add(match['source_id'])
        for e in ranked:
            if len(selected)>=max_sources:break
            if e['source_id'] not in selected_ids:selected.append(e);selected_ids.add(e['source_id'])
        chosen={e['url']:e for e in selected}
        for e in by_url.values():
            sid=e['source_id']
            values=dict(source_id=sid,canonical_url=e['url'],domain=e['domain'],source_type=e['source_type'],title=e['title'])
            if db.bind.dialect.name=='postgresql':
                from sqlalchemy.dialects.postgresql import insert
                db.execute(insert(SourceRow).values(**values).on_conflict_do_nothing(index_elements=['source_id']))
            elif db.bind.dialect.name=='sqlite':
                from sqlalchemy.dialects.sqlite import insert
                db.execute(insert(SourceRow).values(**values).on_conflict_do_nothing(index_elements=['source_id']))
            elif db.get(SourceRow,sid) is None:db.add(SourceRow(**values))
        db.flush()
        for i,e in enumerate(selected):
            e['priority']='high' if i<max(1,len(selected)//3) else 'medium'; e['source_status']='selected';e['content_status']='pending_acquisition'
            if not db.scalar(select(ResearchSourceRow).where(ResearchSourceRow.research_id==rid,ResearchSourceRow.source_id==e['source_id'])):db.add(ResearchSourceRow(research_id=rid,source_id=e['source_id'],relevance_score=e['relevance_score'],priority=e['priority']))
        for u,q,eid,rank,snippet in occurrences:db.add(QuerySourceDiscoveryRow(research_id=rid,query_id=q['query_id'],source_id=by_url[u]['source_id'],execution_id=eid,result_rank=rank,snippet=snippet))
    return dict(research_id=rid,research_topic=topic,research_objective=objective,source_collection=dict(total_selected_sources=len(selected),sources=selected),search_execution_summary=dict(errors=errors,empty_results=empty_results,queries=len(queries),attempts=diagnostics,elapsed_seconds=search_elapsed),next_component='content_acquisition_layer')
