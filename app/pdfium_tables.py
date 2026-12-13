"""Conservative extraction of complete, axis-aligned ruled grids."""
import ctypes


def extract_page(page):
    import pypdfium2 as pdfium
    r = pdfium.raw
    horizontal, vertical = [], []
    def add(a,b):
        x,y=a; u,v=b
        if abs(y-v)<=0.2 and abs(x-u)>3:
            horizontal.append((round((y+v)/2,1),round(min(x,u),1),round(max(x,u),1)))
        elif abs(x-u)<=0.2 and abs(y-v)>3:
            vertical.append((round((x+u)/2,1),round(min(y,v),1),round(max(y,v),1)))
    for k,obj in enumerate(page.get_objects(filter=[r.FPDF_PAGEOBJ_PATH],max_depth=1)):
        if k>=1000: return [], True
        fill,stroke=ctypes.c_int(),ctypes.c_int()
        if not r.FPDFPath_GetDrawMode(obj,ctypes.byref(fill),ctypes.byref(stroke)) or not stroke.value: continue
        n=r.FPDFPath_CountSegments(obj)
        if not 0<n<=100: continue
        matrix=obj.get_matrix(); points=[]; valid=True
        for i in range(n):
            s=r.FPDFPath_GetPathSegment(obj,i); x,y=ctypes.c_float(),ctypes.c_float()
            kind=r.FPDFPathSegment_GetType(s)
            if kind not in (r.FPDF_SEGMENT_MOVETO,r.FPDF_SEGMENT_LINETO) or not r.FPDFPathSegment_GetPoint(s,ctypes.byref(x),ctypes.byref(y)):
                valid=False; break
            points.append((kind,matrix.on_point(x.value,y.value),bool(r.FPDFPathSegment_GetClose(s))))
        if not valid: continue
        first=prev=None
        for kind,point,close in points:
            if kind==r.FPDF_SEGMENT_MOVETO: first=prev=point
            elif prev is not None: add(prev,point);prev=point
            if close and first is not None: add(point,first);prev=first
    h=list(set(horizontal));v=list(set(vertical))
    if len(h)+len(v)>400: return [],True
    # Connect only intersecting rules; separate unrelated tables.
    graph=[set() for _ in range(len(h)+len(v))]
    for i,(y,l,u) in enumerate(h):
        for j,(x,b,t) in enumerate(v,len(h)):
            if l-.3<=x<=u+.3 and b-.3<=y<=t+.3:
                graph[i].add(j);graph[j].add(i)
    seen=set();tables=[];incomplete=False
    def covers(intervals,lo,hi):
        end=lo
        for a,b in sorted(intervals):
            if b<end-.3:continue
            if a>end+.3:return False
            end=max(end,b)
            if end>=hi-.3:return True
        return False
    textpage=page.get_textpage()
    try:
        for i in range(len(graph)):
            if i in seen or not graph[i]:continue
            stack=[i];group=set()
            while stack:
                j=stack.pop()
                if j in group:continue
                group.add(j);stack.extend(graph[j]-group)
            seen.update(group)
            hs=[h[j] for j in group if j<len(h)];vs=[v[j-len(h)] for j in group if j>=len(h)]
            xs=sorted({x for x,_,_ in vs});ys=sorted({y for y,_,_ in hs},reverse=True)
            if len(xs)<3 or len(ys)<3:continue
            if len(xs)>31 or len(ys)>101 or (len(xs)-1)*(len(ys)-1)>1000:
                incomplete=True;continue
            if not all(covers([(a,b) for y,a,b in hs if y==q],xs[0],xs[-1]) for q in ys) or not all(covers([(a,b) for x,a,b in vs if x==q],ys[-1],ys[0]) for q in xs):
                incomplete=True;continue
            rows=[]
            for top,bottom in zip(ys,ys[1:]):
                row=[]
                for left,right in zip(xs,xs[1:]):
                    cell=textpage.get_text_bounded(left+.25,bottom+.25,right-.25,top-.25,errors='strict')
                    row.append(' '.join(cell.split()))
                rows.append(row)
            if sum(any(row) for row in rows)>=2 and sum(any(row[c] for row in rows) for c in range(len(xs)-1))>=2:
                tables.append('\n'.join(' | '.join(row) for row in rows))
    finally:textpage.close()
    return tables[:10], incomplete or len(tables)>10
