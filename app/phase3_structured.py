
import json, re
from defusedxml import ElementTree

def sec(h,t,p=None): return dict(heading=h,text=t,page_numbers=p or [])
def dump(v): return json.dumps(v,ensure_ascii=False,allow_nan=False)
def html_rows(table):
    rows=[r for r in table.find_all('tr') if r.find_parent('table') is table]
    if len(rows)>200: raise ValueError('row limit')
    grid={}; headers=0; out=[]
    for i,row in enumerate(rows):
        j=0
        for c in row.find_all(['th','td'],recursive=False):
            while (i,j) in grid:j+=1
            rs=int(c.get('rowspan',1)); cs=int(c.get('colspan',1))
            if not 1<=rs<=200 or not 1<=cs<=100 or i+rs>len(rows) or j+cs>100:raise ValueError('span limit')
            value=c.get_text(' ',strip=True)
            if c.find('table'):raise ValueError('nested table')
            for a in range(i,i+rs):
                for b in range(j,j+cs):
                    if (a,b) in grid:raise ValueError('overlap')
                    grid[a,b]=(value,c.name,i,j)
            j+=cs
        cells=[v for (a,b),v in grid.items() if a==i]
        if i==headers and cells and all(v[1]=='th' for v in cells):headers+=1
    width=max((b for a,b in grid),default=-1)+1
    caption=table.find('caption',recursive=False)
    prefix=caption.get_text(' ',strip=True)+'\n' if caption else ''
    # A spanning group heading alone does not identify individual columns.
    paths = [tuple(dict.fromkeys(grid[a,j][0] for a in range(headers)
                                if (a,j) in grid and grid[a,j][0]))
             for j in range(width)]
    if not headers:
        # Explicit row-header tables: preserve label/value pairs without
        # guessing headers for unlabelled or multi-value rows.
        if width != 2 or not rows:
            raise ValueError('ambiguous column headers')
        for i in range(len(rows)):
            a,b=grid.get((i,0)),grid.get((i,1))
            if (not a or not b or a[1]!='th' or b[1]!='td'
                    or a[2:]!=(i,0) or b[2:]!=(i,1)
                    or not a[0] or not b[0]):
                raise ValueError('ambiguous row headers')
            out.append(prefix+a[0]+': '+b[0])
        return out
    if any(not p for p in paths) or len(set(paths)) != width:
        raise ValueError('ambiguous column headers')
    for i in range(headers,len(rows)):
        fields=[]
        for j in range(width):
            c=grid.get((i,j))
            if c is None:continue
            labels=list(dict.fromkeys(grid[a,j][0] for a in range(headers) if (a,j) in grid and grid[a,j][0]))
            label=' / '.join(labels) or f'Column {j+1}'
            if c[3]!=j:continue
            span=sum(grid.get((i,k))==c for k in range(width))
            if span>1:label=f'Columns {j+1}-{j+span} (merged; association uncertain)'
            fields.append(f'{label}: {c[0]}')
        if fields:out.append(prefix+' | '.join(fields))
    return out

def json_records(data):
    out=[]
    def walk(v,path,context,depth):
        if depth>40 or len(out)>=10000:raise ValueError('structure limit')
        if isinstance(v,dict):
            scalars={k:x for k,x in v.items() if not isinstance(x,(dict,list))}
            if scalars or not v:out.append(sec(path,dump({'path':path,'context':context,'fields':scalars})))
            for k,x in v.items():
                if isinstance(x,(dict,list)):walk(x,path+'/'+k.replace('~','~0').replace('/','~1'),context+[{'path':path,'fields':scalars}],depth+1)
        elif isinstance(v,list):
            if not v:out.append(sec(path,dump({'path':path,'value':[]})))
            for i,x in enumerate(v):walk(x,f'{path}/{i}',context,depth+1)
        else:out.append(sec(path,dump({'path':path,'context':context,'value':v})))
    walk(data,'$',[],0);return bounded(out)

def xml_records(root):
    out=[]
    def walk(e,path,context,depth):
        if depth>40 or len(out)>=10000:raise ValueError('structure limit')
        record={'path':path,'attributes':e.attrib,'text':e.text,'tail':e.tail}
        out.append(sec(path,dump({'context':context,**record})))
        for i,c in enumerate(e,1):walk(c,f'{path}/{c.tag}[{i}]',context+[{'path':path,'attributes':e.attrib}],depth+1)
    walk(root,'/'+root.tag,[],0);return bounded(out)

def bounded(out):
    if sum(len(s['text']) for s in out)>2000000:raise ValueError('output limit')
    return out

def aligned_candidates(page):
    # Geometry is heuristic, not a verified semantic table.
    tp=page.get_textpage()
    try:
        n=tp.count_chars()
        if n>20000:return []
        bands={}
        for i in range(n):
            ch=tp.get_text_range(i,1)
            if not ch.strip():continue
            l,b,r,t=tp.get_charbox(i, loose=True)
            # Loose boxes use font metrics, avoiding glyph-specific descenders.
            y=(b+t)/2
            band=next((k for k in bands if abs(k-y)<=3), y)
            bands.setdefault(band,[]).append((l,r,ch))
        rows=[]
        for y,chars in sorted(bands.items(),reverse=True):
            cells=[];end=None
            for l,r,ch in sorted(chars):
                if end is None or l-end>12:cells.append([l,ch])
                else:cells[-1][1]+= (' ' if l-end>2 else '')+ch
                end=r
            rows.append((y,cells))
        out=[];i=0
        while i+2<len(rows):
            base=rows[i][1];j=i+1
            if len(base)<2:i+=1;continue
            while j<len(rows) and rows[j-1][0]-rows[j][0]<=40 and len(rows[j][1])==len(base) and all(abs(a[0]-b[0])<=5 for a,b in zip(base,rows[j][1])):j+=1
            if j-i>=3:
                out.append('\n'.join(' | '.join(c[1] for c in row) for _,row in rows[i:j]));i=j
            else:i+=1
        return out[:10]
    finally:tp.close()

def contextual_split(text,heading,max_chars=1500):
    # Preserve exact field labels on oversized records; never silently truncate.
    prefix=('Section: '+heading+'\n') if heading else ''
    if len(prefix)>300:prefix=''
    if len(text)<=max_chars:return [text]
    out=[]
    for line in text.splitlines():
        if not line.strip():continue
        for field in line.split(' | '):
            label,sep,value=field.partition(': ')
            lead=prefix+(label+sep if sep and len(label)<200 else '')
            body=value if sep and len(label)<200 else field
            size=max_chars-len(lead)-30
            for i in range(0,len(body) or 1,size):out.append(lead+('[continued] ' if i else '')+body[i:i+size])
    return out
