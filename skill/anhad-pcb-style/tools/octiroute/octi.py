"""Octilinear geometry refinement by linear programming.
Topology (which side of what, which layer, segment directions) stays fixed; vertices, free microvias and T junctions slide so that every segment stays
at 0/45/90/135 degrees, endpoints sit exactly on their pads/vias, clearances hold and the spare room is shared out evenly.
Problem: add points, segments, vias, obstacles; solve(iters)."""
import math,numpy as np
from scipy.sparse import coo_matrix
from scipy.optimize import linprog
DIR=[(math.cos(k*math.pi/4),math.sin(k*math.pi/4)) for k in range(8)]
SEP=np.array([(math.cos(k*math.pi/16),math.sin(k*math.pi/16)) for k in range(32)])
class Problem:
    def __init__(s,gap=.1,edge=None,edge_gap=.3,ymin=None,ymax=None):
        s.P=[];s.fix=[];s.S=[];s.V=[];s.O=[];s.C=[];s.gap=gap;s.edge=edge;s.eg=edge_gap;s.ymin=ymin;s.ymax=ymax
    def point(s,x,y,fixed=False,on=None,box=None):
        """on=(x0,y0,x1,y1): slides on that line piece; box=(x0,y0,x1,y1)"""
        s.P.append([x,y]);s.fix.append((fixed,on,box));return len(s.P)-1
    def seg(s,a,b,layer,net,w,k=None,jog=False):
        """k: direction index 0..7 from a to b"""
        if k is None: k=round(math.atan2(s.P[b][1]-s.P[a][1],s.P[b][0]-s.P[a][0])/(math.pi/4))%8
        s.S.append(dict(a=a,b=b,l=layer,net=net,w=w,k=k,jog=jog));return len(s.S)-1
    def via(s,p,net,r=.15,layers=(0,1)): s.V.append(dict(p=p,net=net,r=r,ls=layers))
    def tee(s,p,si): s.C.append((p,si))
    def obst(s,poly,layer,net,gap=None): s.O.append(dict(v=np.array(poly,float),l=layer,net=net,gap=s.gap if gap is None else gap))
    def items(s):
        """every copper item as (point ids, layer, net, half width)"""
        o=[((q['a'],q['b']),q['l'],q['net'],q['w']/2,'s') for q in s.S]
        for v in s.V:
            for l in v['ls']: o.append(((v['p'],),l,v['net'],v['r'],'v'))
        return o
    def solve(s,iters=5,step=.35,wgap=.35,extra=.15,wlen=1.,wslack=200.,wjog=.3,near=1.1,lmin=.12,verbose=False,i2w=1.15):
        for it in range(iters):
            if it>=3: step*=.6
            P=np.array(s.P); n=len(P); I=s.items(); rows=[];cols=[];vals=[];lo=[] # rows: >= lo
            er=[];ec=[];ev=[];eb=[]; c=np.zeros(2*n); nv=2*n; ub=[];lb=[]
            for k in range(n):
                f,on,bx=s.fix[k]
                for z in(0,1):
                    a,b=P[k][z]-step,P[k][z]+step
                    if f: a=b=P[k][z]
                    if on: a=max(a,min(on[z],on[z+2])); b=min(b,max(on[z],on[z+2])); a=min(a,b)
                    if bx: a=max(a,bx[z]); b=min(b,bx[z+2]); a,b=(a,b) if a<=b else (bx[z],bx[z+2])
                    lb.append(a);ub.append(b)
            m=0;me=0
            def ge(t,rhs):
                nonlocal m
                for j,v in t: rows.append(m);cols.append(j);vals.append(v)
                lo.append(rhs);m+=1
            def eq(t,rhs):
                nonlocal me
                for j,v in t: er.append(me);ec.append(j);ev.append(v)
                eb.append(rhs);me+=1
            cost=[]
            def newvar(l,u,w):
                nonlocal nv
                lb.append(l);ub.append(u);cost.append(w);nv+=1;return nv-1
            for q in s.S:
                u=DIR[q['k']];nn=(-u[1],u[0]);a,b=q['a'],q['b']
                e=newvar(0,None,1e3);e2=newvar(0,None,1e3)
                eq([(2*b,nn[0]),(2*b+1,nn[1]),(2*a,-nn[0]),(2*a+1,-nn[1]),(e,1),(e2,-1)],0)
                L=[(2*b,u[0]),(2*b+1,u[1]),(2*a,-u[0]),(2*a+1,-u[1])]; sl=newvar(0,None,20.)
                ge(L+[(sl,1)],0 if q['jog'] or q.get('wx') else q.get('lmin',lmin))
                w=wlen*(i2w if q['l'] else 1)+(wjog if q['jog'] else 0)+q.get('wx',0)
                for j,v in L: c[j]+=w*v
            for p,si in s.C:
                q=s.S[si];u=DIR[q['k']];nn=(-u[1],u[0]);a,b=q['a'],q['b']
                e=newvar(0,None,1e3);e2=newvar(0,None,1e3)
                eq([(2*p,nn[0]),(2*p+1,nn[1]),(2*a,-nn[0]),(2*a+1,-nn[1]),(e,1),(e2,-1)],0)
                ge([(2*p,u[0]),(2*p+1,u[1]),(2*a,-u[0]),(2*a+1,-u[1])],0);ge([(2*b,u[0]),(2*b+1,u[1]),(2*p,-u[0]),(2*p+1,-u[1])],0)
            # edge (convex polygon, inside) and flex limit
            if s.edge is not None:
                E=np.array(s.edge);ctr=E.mean(0)
                for a,b in zip(E,np.roll(E,-1,0)):
                    t=b-a;L=np.hypot(*t)
                    if L<1e-6: continue
                    nn=np.array([-t[1],t[0]])/L; nn=nn if nn@(ctr-a)>0 else -nn
                    for ids,l,net,h,ty in I:
                        for p in ids:
                            if s.fix[p][0]: continue
                            if nn@(P[p]-a)<1.2+h:
                                sl=newvar(0,None,wslack);ge([(2*p,nn[0]),(2*p+1,nn[1]),(sl,1)],nn@a+s.eg+h)
            for ids,l,net,h,ty in I:
                for p in ids:
                    if s.fix[p][0]: continue
                    if s.ymin is not None: sl=newvar(0,None,wslack);ge([(2*p+1,1),(sl,1)],s.ymin+h)
                    if s.ymax is not None: sl=newvar(0,None,wslack);ge([(2*p+1,-1),(sl,1)],-s.ymax+h)
            bb=np.array([[*P[list(i[0])].min(0),*P[list(i[0])].max(0)] for i in I]); lay=np.array([i[1] for i in I]); hh=np.array([i[3] for i in I])
            s.viol=[]; s.ngap=[]
            def sepcon(A,B,ia,ib,req,tag):
                """A,B: point arrays; ia/ib ids (None for constants)"""
                pa=SEP@A.T; pb=SEP@B.T; d=pa.min(1)-pb.max(1)
                # prefer the direction normal to long parallel runs: small bonus for true normals
                k=int(np.argmax(d)); 
                if d[k]>req+near*.5: return
                if d[k]<req-1e-3: s.viol.append((round(float(req-d[k]),3),tag))
                s.ngap.append(float(d[k]-req))
                u=SEP[k]; sl=newvar(0,None,wslack); g1=newvar(0,extra/3,-wgap*1.6);g2=newvar(0,extra/3,-wgap);g3=newvar(0,extra/3,-wgap*.5)
                if ib is None:
                    M=pb[k].max()
                    for i in ia: ge([(2*i,u[0]),(2*i+1,u[1]),(sl,1),(g1,-1),(g2,-1),(g3,-1)],M+req)
                else:
                    for i in ia:
                        for j in ib: ge([(2*i,u[0]),(2*i+1,u[1]),(2*j,-u[0]),(2*j+1,-u[1]),(sl,1),(g1,-1),(g2,-1),(g3,-1)],req)
            for a in range(len(I)):
                ia,la,na,ha,ta=I[a]
                dx=np.maximum(bb[a+1:,0]-bb[a,2],bb[a,0]-bb[a+1:,2]);dy=np.maximum(bb[a+1:,1]-bb[a,3],bb[a,1]-bb[a+1:,3])
                for b in np.nonzero((np.maximum(dx,dy)<.95)&(lay[a+1:]==la))[0]+a+1:
                    ib,lb_,nb_,hb,tb=I[b]
                    if nb_==na:
                        continue
                    if all(s.fix[i][0] for i in ia+ib): continue
                    sepcon(P[list(ia)],P[list(ib)],ia,ib,ha+hb+s.gap,(na,nb_,la))
                for o in s.O:
                    if o['l']!=la or o['net']==na: continue
                    v=o['v']
                    if max(v[:,0].min()-bb[a,2],bb[a,0]-v[:,0].max(),v[:,1].min()-bb[a,3],bb[a,1]-v[:,1].max())>.9: continue
                    if all(s.fix[i][0] for i in ia): continue
                    sepcon(P[list(ia)],v,ia,None,ha+o['gap'],(na,'|'+str(o['net']),la))
            cc=np.concatenate([c,np.array(cost)])
            A=-coo_matrix((vals,(rows,cols)),shape=(m,nv)).tocsr();Ae=coo_matrix((ev,(er,ec)),shape=(me,nv)).tocsr()
            r=linprog(cc,A_ub=A,b_ub=-np.array(lo),A_eq=Ae,b_eq=eb,bounds=list(zip(lb,ub)),method='highs')
            if r.x is None: print('LP fail',r.message);break
            X=r.x[:2*n].reshape(-1,2);mv=np.abs(X-P).max();s.P=[list(q) for q in X]
            if verbose: print(it,'obj',round(r.fun,2),'move',round(float(mv),3),'viol before',len(s.viol),round(sum(v[0] for v in s.viol),2))
            if mv<2e-3: break
        return s
