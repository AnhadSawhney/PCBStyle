import json,math,re,sys
from collections import defaultdict
from shapely.geometry import Polygon,LineString,Point,box
from shapely.ops import unary_union
from shapely.strtree import STRtree
P=r'C:\Users\Anhad\Documents-Unsynced\LEDJacket\scratch\reports_and_nets\mz_work'
d=json.load(open(P+r'\mz0.json')); drc=json.load(open(P+r'\audit\mz_drc.json'))
CL=0.127
tr=d['tracks'];vs=d['vias'];pads=d['pads'];zs=d['zones']
cells=defaultdict(list)
for p in pads:
    m=re.match(r'U(\d+)\.(\w+)$',p[1])
    if m and 25<=int(m.group(1))<=80: cells[int(m.group(1))].append(p)
def pg(p): return Polygon(p[3]).buffer(0)
tgeo=[LineString([(t[1],t[2]),(t[3],t[4])]).buffer(t[5]/2,cap_style=1) for t in tr]
ttree=STRtree(tgeo)
vgeo=[Point(v[0],v[1]).buffer(v[2]/2) for v in vs]; vtree=STRtree(vgeo)
zgeo=[(z[0],z[1],Polygon(z[3]).buffer(0)) for z in zs]
allpg=[(p,pg(p)) for p in pads if not p[4]]
padtree=STRtree([g for _,g in allpg])
POW=('GND','+5V','+3V3','+12V','VBAT')
def isbad(n): return n.startswith('unconnected-')
def nn(n): return n.lstrip('/')
drcpts=[]
for v in drc['violations']:
    for it in v['items'][:1]:
        drcpts.append((it['pos']['x'],it['pos']['y'],v['type'],v['severity']))
par={}
def fd(x):
    while par.setdefault(x,x)!=x:
        par[x]=par[par[x]]; x=par[x]
    return x
def un(a,b): par[fd(a)]=fd(b)
for i,t in enumerate(tr):
    for j in ttree.query(tgeo[i]):
        if j>i and tr[j][0]==t[0] and tr[j][6]==t[6] and tgeo[i].intersects(tgeo[j]): un(('t',i),('t',j))
    for j in vtree.query(tgeo[i]):
        if vs[j][3]==t[6] and vgeo[j].intersects(tgeo[i]): un(('t',i),('v',j))
    for j in padtree.query(tgeo[i]):
        p,g=allpg[j]
        if p[0]==t[0] and p[2]==t[6] and g.intersects(tgeo[i]): un(('t',i),('p',p[1]))
for j,v in enumerate(vs):
    for k in padtree.query(vgeo[j]):
        p,g=allpg[k]
        if p[2]==v[3] and g.intersects(vgeo[j]): un(('v',j),('p',p[1]))
comp=defaultdict(list)
for p,g in allpg: comp[fd(('p',p[1]))].append(p)
pinfo={p[1]:p for p,g in allpg}
res={}
for u,ps in sorted(cells.items()):
    layer=ps[0][0]; U=unary_union([pg(p) for p in ps]); cx,cy=U.centroid.x,U.centroid.y
    reg=Point(cx,cy).buffer(4.0)
    pr=[]
    cellnets={p[2] for p in ps}-{'GND','+5V',''}
    # items in region
    ti=[i for i in ttree.query(reg) if tgeo[i].intersects(reg)]
    vi=[i for i in vtree.query(reg) if vgeo[i].intersects(reg)]
    # 1 clearance
    cf=set()
    for a in ti:
        ta=tr[a]
        for b in ttree.query(tgeo[a].buffer(CL)):
            if b<=a or b not in ti: continue
            tb=tr[b]
            if ta[0]!=tb[0] or ta[6]==tb[6]: continue
            dd=tgeo[a].distance(tgeo[b])
            if dd<CL: cf.add(('X' if dd==0 else 'clr',nn(ta[6]),nn(tb[6]),ta[0],round(dd,3),round((tgeo[a].intersection(tgeo[b].buffer(CL)).centroid.x if True else 0),2),round(tgeo[a].centroid.y,2)))
        for b in vi:
            vb=vs[b]
            if ta[6]==vb[3]: continue
            dd=tgeo[a].distance(vgeo[b])
            if dd<CL: cf.add(('trk-via',nn(ta[6]),nn(vb[3]),ta[0],round(dd,3),round(vb[0],2),round(vb[1],2)))
        for j in padtree.query(tgeo[a].buffer(CL)):
            p,g=allpg[j]
            if p[0]!=ta[0] or p[2]==ta[6] or isbad(p[2]): continue
            dd=tgeo[a].distance(g)
            if dd<CL: cf.add(('trk-pad',nn(ta[6]),p[1]+':'+nn(p[2]),ta[0],round(dd,3),round(g.centroid.x,2),round(g.centroid.y,2)))
    for a in vi:
        for b in vi:
            if b<=a or vs[a][3]==vs[b][3]: continue
            dd=vgeo[a].distance(vgeo[b])
            if dd<CL: cf.add(('via-via',nn(vs[a][3]),nn(vs[b][3]),'all',round(dd,3),round(vs[a][0],2),round(vs[a][1],2)))
        for j in padtree.query(vgeo[a].buffer(CL)):
            p,g=allpg[j]
            if p[2]==vs[a][3] or isbad(p[2]): continue
            dd=vgeo[a].distance(g)
            if dd<CL: cf.add(('via-pad',nn(vs[a][3]),p[1]+':'+nn(p[2]),p[0],round(dd,3),round(vs[a][0],2),round(vs[a][1],2)))
    # 2 via in pad
    vip=[]
    for p in ps:
        g=pg(p)
        for b in vi:
            if vgeo[b].intersects(g):
                vip.append((p[1].split('.')[1],nn(vs[b][3]),vs[b][2]))
    # 3 missing connection
    miss=[]
    for p in ps:
        if not p[2] or isbad(p[2]): continue
        g=pg(p); ok=False
        for i in ttree.query(g):
            if tr[i][0]==p[0] and tr[i][6]==p[2] and tgeo[i].intersects(g): ok=True;break
        if not ok:
            for i in vtree.query(g):
                if vs[i][3]==p[2] and vgeo[i].intersects(g): ok=True;break
        if not ok:
            for l,n,zg in zgeo:
                if l==p[0] and n==p[2] and zg.contains(g.centroid): ok=True;break
        if not ok: miss.append(p[1].split('.')[1]+':'+nn(p[2]))
    # 4 corners/angles
    ends=defaultdict(list); bad45=[]
    for i in ti:
        t=tr[i]
        dx,dy=t[3]-t[1],t[4]-t[2]
        if math.hypot(dx,dy)<1e-6: continue
        ang=math.degrees(math.atan2(dy,dx))%180
        if min(abs(ang-k) for k in (0,45,90,135,180))>0.5: bad45.append((nn(t[6]),t[0],round(ang,1),round(t[1],2),round(t[2],2)))
        ends[(t[0],t[6],round(t[1],3),round(t[2],3))].append((dx,dy))
        ends[(t[0],t[6],round(t[3],3),round(t[4],3))].append((-dx,-dy))
    sharp=[]
    for k,v in ends.items():
        if len(v)==2:
            a=math.degrees(math.atan2(*v[0][::-1])); b=math.degrees(math.atan2(*v[1][::-1]))
            ia=abs((a-b+180)%360-180)
            if ia<=90.5: sharp.append((nn(k[1]),k[0],round(ia),k[2],k[3]))
    # 5 thin
    thin=sorted({(nn(tr[i][6]),tr[i][5]) for i in ti if tr[i][5]<0.2 and tr[i][6] not in POW and tr[i][6]!=''})
    iso=[]
    for p in ps:
        if not p[2] or isbad(p[2]) or p[2] in ('GND','+5V'): continue
        refs={q[1].split('.')[0] for q in comp[fd(('p',p[1]))]}-{p[1].split('.')[0]}
        if not refs: iso.append(p[1].split('.')[1]+':'+nn(p[2])+' (no other pad reached)')
    dang=[(v['type'],v['items'][0]['description'][:40]) for v in drc['violations'] if v['type'] in('via_dangling','track_dangling') and math.hypot(v['items'][0]['pos']['x']-cx,v['items'][0]['pos']['y']-cy)<=4]
    unc=[' | '.join(i['description'][:42] for i in v['items']) for v in drc['unconnected_items'] if any(math.hypot(i['pos']['x']-cx,i['pos']['y']-cy)<=4 and (re.search(r'\[/(A|B|DI|RE_N)_%d\]'%u,i['description']) or ('of U%d '%u in i['description'])) for i in v['items'])]
    near=[x for x in drcpts if math.hypot(x[0]-cx,x[1]-cy)<=4]
    from collections import Counter
    dc=Counter((x[2],x[3]) for x in near)
    res[u]=dict(layer=layer,cx=round(cx,2),cy=round(cy,2),clr=sorted(cf),vip=vip,miss=miss,sharp=sharp,bad45=bad45,thin=thin,drc=dc,iso=iso,dang=dang,unc=unc)
import pickle;pickle.dump(res,open(P+r'\audit\mz_res.pkl','wb'))
def sc(r): return len(r['clr'])*3+len([v for v in r['vip'] if v[0]!='9'])*2+len(r['miss'])*3+len(r['iso'])*3+len(r['unc'])*2+len([x for x in r['dang'] if x[0]=='via_dangling'])*0.5+len(r['sharp'])+len(r['bad45'])+len(r['thin'])+sum(r['drc'].values())*0.2
L=['# Mezzanine RS485 cell audit','','Source: mz0.json + kicad-cli DRC. Clearance threshold 0.127 mm; region = 4 mm radius around cell centre (includes R_TERM, C, J); DRC counted within 4 mm of cell centre.','',
'| Ref | Side | Centre | Short/clr conflicts | Via-in-pad | Missing conn | Sharp corners | Non-45 | Thin sig | Isolated sig | DRC unconn items | Dangling | DRC<4mm | Score |','|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
for u,r in sorted(res.items()):
    L.append('| U%d | %s | (%.2f, %.2f) | %d | %s | %s | %d | %d | %s | %d | %d | %d | %d | %.1f |'%(u,r['layer'],r['cx'],r['cy'],len(r['clr']),','.join('p%s'%v[0]+('(%s)'%v[1]) for v in r['vip']) or '-',','.join(r['miss']) or '-',len(r['sharp']),len(r['bad45']),','.join('%s@%s'%x for x in r['thin']) or '-',len(r['iso']),len(r['unc']),len(r['dang']),sum(r['drc'].values()),sc(r)))
L+=['','## Details per cell','']
for u,r in sorted(res.items()):
    L.append('### U%d (%s, %.2f, %.2f)'%(u,r['layer'],r['cx'],r['cy']))
    for c in r['clr']: L.append('- clearance: %s'%(c,))
    for c in r['sharp']: L.append('- sharp corner: %s'%(c,))
    for c in r['bad45']: L.append('- non-45 seg: %s'%(c,))
    for c in r['iso']: L.append('- isolated: %s'%c)
    for c in r['unc']: L.append('- DRC unconnected: %s'%c)
    for c in r['dang']: L.append('- dangling: %s'%(c,))
    L.append('- DRC: %s'%dict(r['drc']));L.append('')
rank=sorted(res,key=lambda u:-sc(res[u]))
L+=['## Worst cells (score)','']+['%d. U%d %s %.1f'%(i+1,u,res[u]['layer'],sc(res[u])) for i,u in enumerate(rank[:15])]
# patterns
L+=['','## Patterns','']
for side in ('F.Cu','B.Cu'):
    us=[u for u in res if res[u]['layer']==side]
    L.append('### %s (%d cells)'%(side,len(us)))
    for name,f in (('via-in-pad',lambda r:[ 'p'+v[0] for v in r['vip']]),('missing',lambda r:[m.split(':')[0]+':'+m.split(':')[1] for m in r['miss']]),('clr kinds',lambda r:[(c[0],c[1],c[2]) for c in r['clr']]),('isolated',lambda r:[x.split(' ')[0] for x in r['iso']]),('unconn',lambda r:[re.search(r'\[(/?\w+)\]',u).group(1) if re.search(r'\[(/?\w+)\]',u) else u[:20] for u in r['unc']]),('dangling',lambda r:[x[0] for x in r['dang']]),('sharp',lambda r:[s[0] for s in r['sharp']]),('thin',lambda r:[str(x) for x in r['thin']])):
        c=Counter(x for u in us for x in f(res[u])); L.append('- %s: %s'%(name,dict(c.most_common(12))))
    clean=[u for u in us if sc(res[u])==0]
    L.append('- zero-score template candidates: %s'%['U%d'%u for u in clean]);
    L.append('- best 5 by score: %s'%[('U%d'%u,sc(res[u])) for u in sorted(us,key=lambda u:sc(res[u]))[:5]]);L.append('')
open(P+r'\audit\mz_cell_audit.md','w').write('\n'.join(L))
print('\n'.join(L[:70])); print('\n'.join(L[-30:]))




