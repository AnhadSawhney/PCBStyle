"""Finishing steps for an octi.Problem that solve() has settled. Board independent.
check(pr): exact clearances. netgaps(pr): smallest gap per net. fatten(pr): widest allowed step for every connected run, geometry unchanged.
dejog(pr): slides small mid-run steps to an end of the run when nothing gets too close. chamfer(T,V,nets): 45 degree cut on plain 90 degree corners of a track list."""
import math,time,collections
import shapely as sh
from shapely.geometry import Point,Polygon,LineString
def check(pr):
    """exact clearance check -> list of (gap, a, b)"""
    it=[]
    for q in pr.S: a,b=pr.P[q['a']],pr.P[q['b']]; it.append((q['l'],q['net'],(LineString([a,b]) if math.dist(a,b)>1e-6 else Point(a)).buffer(q['w']/2,quad_segs=8)))
    for v in pr.V:
        for l in v['ls']: it.append((l,v['net'],Point(pr.P[v['p']]).buffer(v['r'],quad_segs=8)))
    n=len(it)
    for o in pr.O: it.append((o['l'],o['net'],Polygon(o['v'])))
    T=sh.STRtree([x[2] for x in it]); bad=[]
    for i in range(n):
        for j in T.query(it[i][2].buffer(pr.gap)):
            if (j<n and j<=i) or it[i][0]!=it[j][0] or it[i][1]==it[j][1]: continue
            d=it[i][2].distance(it[j][2])
            if d<.0995+(max(0,pr.O[j-n]['gap']-pr.gap)*.82 if j>=n else 0): bad.append((round(float(d),3),it[i][1],('' if j<n else '|')+str(it[j][1]),it[i][0],tuple(round(c,2) for c in it[i][2].centroid.coords[0])))
    return sorted(bad)
def netgaps(pr):
    """smallest copper gap of every net's tracks to foreign copper"""
    it=[]
    for q in pr.S: a,b=pr.P[q['a']],pr.P[q['b']]; it.append((q['l'],q['net'],(LineString([a,b]) if math.dist(a,b)>1e-6 else Point(a)).buffer(q['w']/2,quad_segs=8),bool(q.get('stub'))))
    n=len(it)
    for v in pr.V:
        for l in v['ls']: it.append((l,v['net'],Point(pr.P[v['p']]).buffer(v['r'],quad_segs=8),True))
    for o in pr.O: it.append((o['l'],o['net'],Polygon(o['v']),True))
    T=sh.STRtree([x[2] for x in it]); g={}
    for i in range(n):
        if it[i][3]: continue
        for j in T.query(it[i][2].buffer(.3)):
            if it[i][0]==it[j][0] and it[i][1]!=it[j][1]: g[it[i][1]]=min(g.get(it[i][1],9),it[i][2].distance(it[j][2]))
    return g
def fatten(pr,big=.25,pbig=.4):
    """geometry stays; every connected run on one layer gets the widest step that still clears everything"""
    it=[]
    ls=lambda q:LineString([pr.P[q['a']],pr.P[q['b']]]) if math.dist(pr.P[q['a']],pr.P[q['b']])>1e-6 else Point(pr.P[q['a']])
    E=Polygon(pr.edge).exterior if pr.edge is not None else None
    par={}
    def fd(x):
        while par.setdefault(x,x)!=x: x=par[x]
        return x
    vp={v['p'] for v in pr.V}; main=[i for i,q in enumerate(pr.S) if not q.get('stub')]; at={}
    for i in main:
        q=pr.S[i]
        for p in(q['a'],q['b']):
            k=(q['net'],q['l'],tuple(round(c,3) for c in pr.P[p]))
            if k in at: par[fd(i)]=fd(at[k])
            else: at[k]=i
    G={}
    for i in main: G.setdefault(fd(i),[]).append(i)
    done=0
    for ids in sorted(G.values(),key=lambda z:(pr.S[z[0]]['net'] in('GND','+5V'),len(z))):
        net,l=pr.S[ids[0]]['net'],pr.S[ids[0]]['l']; g=sh.union_all([ls(pr.S[i]) for i in ids]); w0=max(pr.S[i]['w'] for i in ids); m=9
        for q in pr.S:
            if q['l']==l and q['net']!=net: m=min(m,g.distance(ls(q))-q['w']/2-.1005)
        for v in pr.V:
            if l in v['ls'] and v['net']!=net: m=min(m,g.distance(Point(pr.P[v['p']]))-v['r']-.1005)
        for o in pr.O:
            if o['l']==l and o['net']!=net: m=min(m,g.distance(Polygon(o['v']))-(o['gap']-.0055))
        if E is not None: m=min(m,g.distance(E)-.3)
        w=max([x for x in(.15,.2,.25,.3,.35,.4) if x/2<=m and x<=(pbig if net in('GND','+5V') else big)] or [0])
        if w>w0+1e-6:
            done+=1
            for i in ids: pr.S[i]['w']=w
    L={}
    for q in pr.S: L[q['w']]=L.get(q['w'],0)+math.dist(pr.P[q['a']],pr.P[q['b']])
    print('fatten',done,'runs; length by width',{k:round(v,1) for k,v in sorted(L.items())}); return check(pr)
def dejog(pr,verbose=True,limit=150):
    """small steps in the middle of a run: slide each one to an end of its run (or away) when nothing gets too close"""
    t0=time.time(); ln=lambda q:math.dist(pr.P[q['a']],pr.P[q['b']]); vp={v['p'] for v in pr.V}
    def adj():
        A={}
        for i,q in enumerate(pr.S):
            for p in(q['a'],q['b']): A.setdefault(p,[]).append(i)
        return A
    A=adj(); base=len(check(pr)); ok=bad=0; fixed=set()
    def other(i,p): q=pr.S[i]; return q['b'] if q['a']==p else q['a']
    def walk(i,p):
        """next non-zero segment of the same run beyond point p of segment i"""
        while True:
            z=[k for k in A[p] if k!=i]
            if len(z)!=1 or pr.S[z[0]]['l']!=pr.S[i]['l'] or p in vp: return None,p
            i=z[0]; p2=other(i,p)
            if ln(pr.S[i])>.012: return i,p
            p=p2
    def cands():
        o=[]
        for i,q in enumerate(pr.S):
            L=ln(q)
            if L<.012 or L>.9 or q.get('stub'): continue
            (na,pa),(nb,pb)=walk(i,q['a']),walk(i,q['b'])
            if na is None or nb is None or pr.S[na]['k']%4!=pr.S[nb]['k']%4 or (pr.S[na]['k']-q['k'])%4==0: continue
            o.append((i,na,nb))
        return o
    todo=cands(); n0=len(todo)
    for i,na,nb in todo:
        if time.time()-t0>limit: break
        for k,far in sorted(((na,nb),(nb,na)),key=lambda z:ln(pr.S[z[0]])):
            q=pr.S[k]
            if q.get('stub') or q.get('lmin',0)>.13 or ln(pr.S[i])<.012: continue
            # the step must not turn 90 degrees into what follows the piece that disappears
            e=[p for p in(q['a'],q['b'])]; A_=A; nxt=None
            for p in e:
                if p in(pr.S[i]['a'],pr.S[i]['b']): continue
                z,_=walk(k,p); nxt=z
            if nxt is not None and (pr.S[nxt]['k']-pr.S[i]['k'])%4==2: continue
            P0=[list(x) for x in pr.P]; q['wx']=15.; tot0=sum(map(ln,pr.S)); pr.solve(iters=3,step=max(.35,min(2.,ln(q)*1.05)))
            b=check(pr)
            if ln(q)<.012 and len(b)<=base and sum(map(ln,pr.S))<tot0+.6: ok+=1; break
            q.pop('wx'); pr.P=P0
        else: bad+=1
    if verbose: print('dejog',n0,'steps, moved to an end',ok,'kept',bad,'left',len(cands()),round(time.time()-t0),'s')
def chamfer(T,V,nets,cmax=.2):
    """45 degree cut on every plain 90 degree corner of a signal track"""
    for _ in range(40):
        N=collections.defaultdict(list)
        for i,t in enumerate(T):
            if math.hypot(t[0]-t[2],t[1]-t[3])<.003: continue
            N[(t[5],t[4],round(t[0],2),round(t[1],2))].append((i,0)); N[(t[5],t[4],round(t[2],2),round(t[3],2))].append((i,2))
        for (n,l,x,y),q in N.items():
            if n not in nets or len(q)!=2 or any(v[2]==n and math.hypot(v[0]-x,v[1]-y)<.03 for v in V): continue
            u=[]
            for i,e in q: t=T[i]; o=2-e; L=math.hypot(t[o]-t[e],t[o+1]-t[e+1]); u.append(((t[o]-t[e])/L,(t[o+1]-t[e+1])/L,L))
            if abs(u[0][0]*u[1][0]+u[0][1]*u[1][1])>.05: continue
            c=min(cmax,.5*min(u[0][2],u[1][2])); w=min(T[i][6] for i,e in q); P=[]
            for (i,e),d in zip(q,u): p=(round(T[i][e]+c*d[0],4),round(T[i][e+1]+c*d[1],4)); T[i][e],T[i][e+1]=p; P+=p
            T.append([*P,l,n,w]); print('chamfer',n,x,y,round(c,3)); break
        else: return
