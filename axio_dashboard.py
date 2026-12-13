import json
from urllib.parse import quote
import requests
import streamlit as st

st.set_page_config(page_title='AXIO Research V9', page_icon='🔎', layout='wide')
BASE='http://127.0.0.1:8002'
TERMINAL={'completed','failed','blocked','partially_completed','cancelled'}
NAMES=['Research planning','Web search','Web crawling','Knowledge processing','Evidence verification','Report generation']

def api(path, method='GET', **kwargs):
    try:
        r=requests.request(method,BASE+path,headers={'Authorization':'Bearer '+token} if token else {},timeout=20,**kwargs)
        if r.status_code==409:
            st.info('Data not ready (HTTP 409).'); return None
        r.raise_for_status(); return r.json()
    except (requests.RequestException,ValueError) as e:
        st.error(f'{path}: {e}'); return None

def raw(data, name):
    if data is not None:
        st.json(data,expanded=False)
        st.download_button('Export JSON',json.dumps(data,indent=2,ensure_ascii=False),file_name=name+'.json',mime='application/json',key='export_'+name)

def records(data,key):
    return data.get(key,[]) if isinstance(data,dict) else []

st.title('AXIO Universal Deep Research V9')
st.caption('Local research control panel • Actual backend data')
with st.sidebar:
    st.header('Connection')
    token=st.text_input('Bearer token (if required)',type='password')
    if st.button('Check backend'):
        raw(api('/health'),'health')
    st.header('Research job')
    with st.form('submit'):
        topic=st.text_area('Research topic',max_chars=1000)
        depth=st.selectbox('Research depth',['standard','quick','deep'])
        submit=st.form_submit_button('Start research')
    if submit:
        if len(topic.strip())<3: st.error('Enter a topic of at least 3 characters.')
        else:
            payload={'topic':topic.strip(),'research_depth':depth,'allow_partial_report':False}
            job=api('/research','POST',json=payload)
            if isinstance(job,dict) and job.get('research_id'):
                st.session_state['rid']=job['research_id'];st.session_state['submitted_request']=payload
    with st.form('load'):
        existing=st.text_input('Existing research ID',value=st.session_state.get('rid',''))
        load=st.form_submit_button('Load research')
    if load and existing.strip(): st.session_state['rid']=existing.strip()
    screen=st.radio('Screen',list(range(1,7)),format_func=lambda n:f'{n}. {NAMES[n-1]}')
    auto=st.checkbox('Auto refresh every 15 seconds',value=True)
    st.button('Refresh now')

@st.fragment(run_every=15 if auto else None)
def dashboard():
    rid=st.session_state.get('rid')
    if not rid: st.info('Start research or load an existing research ID.');return
    root='/research/'+quote(rid,safe='')
    status=api(root)
    if not isinstance(status,dict): return
    phases=status.get('phases',{})
    st.subheader(status.get('topic',rid));st.caption(rid)
    cols=st.columns(3)
    cols[0].metric('Research status',status.get('status','Unknown'))
    cols[1].metric('Current phase',status.get('current_phase','Unknown'))
    cols[2].metric('Verification iteration',status.get('verification_iteration','Unknown'))
    cols=st.columns(6)
    for n,c in enumerate(cols,1):
        state=phases.get(str(n),{}).get('status','Not exposed')
        c.caption(f'Phase {n}');c.write(state)
    st.divider();st.header(f'Phase {screen} — {NAMES[screen-1]}')
    raw(phases.get(str(screen),{}),f'phase_{screen}_status')
    if screen==1:
        st.write('Topic:',status.get('topic','Not exposed'))
        st.info('Generated objectives, subtopics and query plan are not exposed by the current status API.')
        raw(status,'research_status')
    elif screen==2:
        data=api(root+'/sources'); rows=records(data,'sources')
        st.metric('Source records returned (including child sources)',len(rows))
        if rows: st.dataframe(rows,use_container_width=True)
        raw(data,'sources')
    elif screen in (3,4):
        key='documents' if screen==3 else 'chunks'
        offset=st.number_input('Offset',min_value=0,step=20 if screen==3 else 50,key='offset_'+key)
        limit=st.selectbox('Page size',[10,20,50],index=1 if screen==3 else 2,key='limit_'+key)
        data=api(root+'/'+key,params={'offset':int(offset),'limit':limit})
        rows=records(data,key);st.metric('Records on this page',len(rows))
        for i,row in enumerate(rows):
            label=row.get('title') or row.get('chunk_id') or row.get('document_id') or str(i+1)
            with st.expander(str(label)):
                if row.get('text'): st.text(row['text'])
                st.json(row,expanded=False)
        if screen==4: st.caption('Stored chunks are not necessarily the candidates selected by verification. Embedding vectors and ranking decisions are not exposed here.')
        raw(data,key)
    elif screen==5:
        data=api(root+'/results')
        if isinstance(data,dict):
            ver=data.get('verification') or {};summary=ver.get('summary') or {}
            st.write('Verification status:',ver.get('status','Not exposed'))
            for a in summary.get('assessments',[]):
                with st.expander(str(a.get('requirement_id','Requirement'))+' — '+str(a.get('reason','')),expanded=True):
                    st.json(a,expanded=True)
            st.subheader('Evidence gaps and follow-up queries');st.json(summary.get('gaps',[]))
            st.subheader('Conflicts');st.json(summary.get('conflicts',[]))
            st.caption('Exact selected candidate text and intermediate criterion reasoning may not be exposed.')
            raw(ver,'verification')
    else:
        rs=api(root+'/report/status');raw(rs,'report_status')
        data=api(root+'/results')
        if isinstance(data,dict):
            report=data.get('report')
            if report is None: st.warning('No report returned. See verification and report status for the reason.')
            else:
                raw(report,'report')
                if isinstance(report,dict) and report.get('report_id'):
                    rp='/reports/'+quote(str(report['report_id']),safe='')
                    raw(api(rp),'report_detail');raw(api(rp+'/validation'),'report_validation')
    if status.get('status') in TERMINAL: st.caption('Research reached a terminal state. You can turn off auto refresh.')

dashboard()
