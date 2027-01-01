"""Two-layer negotiated router core (numba). Layers 0=B 1=In2. Node = l*H*W + j*W + i"""
import numpy as np, numba as nb
DX=np.array([1,1,0,-1,-1,-1,0,1]); DY=np.array([0,1,1,1,0,-1,-1,-1])
@nb.njit(cache=True)
def push(hk,hv,n,k,v):
    i=n
    while i>0:
        p=(i-1)>>1
        if hk[p]<=k: break
        hk[i]=hk[p]; hv[i]=hv[p]; i=p
    hk[i]=k; hv[i]=v; return n+1
@nb.njit(cache=True)
def pop(hk,hv,n):
    k0=hk[0]; v0=hv[0]; n-=1; k=hk[n]; v=hv[n]; i=0
    while True:
        c=2*i+1
        if c>=n: break
        if c+1<n and hk[c+1]<hk[c]: c+=1
        if hk[c]>=k: break
        hk[i]=hk[c]; hv[i]=hv[c]; i=c
    hk[i]=k; hv[i]=v; return k0,v0,n
@nb.njit(cache=True)
def search(H,W,legal,vlegal,base,hist,occ,occv,pres,src,tgt,viac,bend,thru,hk,hv,dist,par,pdir):
    """legal[l,j,i] track ok; vlegal[j,i] microvia ok; base[l,j,i] cost/step; occ = other nets' blocking count for track,
    occv for via; thru[j,i]: own through via joins the layers for free; tgt[node]>0 target. returns end node"""
    N=2*H*W; dist[:]=1e18; par[:]=-1; pdir[:]=-1; n=0
    for s in src:
        dist[s]=0.; n=push(hk,hv,n,0.,s)
    A=H*W
    while n>0:
        k,u,n=pop(hk,hv,n)
        if k>dist[u]+1e-9: continue
        if tgt[u]>0: return u,k
        l=u//A; r=u-l*A; j=r//W; i=r-j*W
        for d in range(8):
            a=i+DX[d]; b=j+DY[d]
            if a<0 or b<0 or a>=W or b>=H: continue
            if not legal[l,b,a]: continue
            v=l*A+b*W+a
            c=(1.41421 if d&1 else 1.)*base[l,b,a]*(1+hist[l,b,a])*(1+pres*occ[l,b,a])
            p=pdir[u]
            if p>=0 and p<8 and p!=d:
                t=abs(p-d); t=min(t,8-t); c+=bend*(1 if t==1 else 4 if t==2 else 30)
            nd=k+c
            if nd<dist[v]-1e-9:
                dist[v]=nd; par[v]=u; pdir[v]=d
                if n<len(hk)-1: n=push(hk,hv,n,nd,v)
        o=1-l; v=o*A+r
        if thru[j,i]: c=0.01
        elif vlegal[j,i] : c=viac*(1+hist[0,j,i])*(1+pres*occv[j,i])
        else: continue
        nd=k+c
        if nd<dist[v]-1e-9:
            dist[v]=nd; par[v]=u; pdir[v]=8
            if n<len(hk)-1: n=push(hk,hv,n,nd,v)
    return -1,1e18
@nb.njit(cache=True)
def stamp(occ,occv,mark,markv,mid,H,W,tl,vl,pa,pv,r2,rv2,rvv2,sgn):
    """add sgn to occ/occv over the union of discs round track nodes tl (node ids), via nodes vl, plus pad index lists pa,pv"""
    A=H*W
    def R(x): return int(np.sqrt(x))+1
    kt,kv,kw=R(r2),R(rv2),R(rvv2)
    for u in tl:
        l=u//A; r=u-l*A; j=r//W; i=r-j*W
        for b in range(max(0,j-kv),min(H,j+kv+1)):
            for a in range(max(0,i-kv),min(W,i+kv+1)):
                d=(a-i)**2+(b-j)**2
                if d<r2 and mark[l,b,a]!=mid: mark[l,b,a]=mid; occ[l,b,a]+=sgn
                if d<rv2 and markv[b,a]!=mid: markv[b,a]=mid; occv[b,a]+=sgn
    for u in vl:
        r=u%A; j=r//W; i=r-j*W
        for b in range(max(0,j-kw),min(H,j+kw+1)):
            for a in range(max(0,i-kw),min(W,i+kw+1)):
                d=(a-i)**2+(b-j)**2
                if d<rv2:
                    for l in range(2):
                        if mark[l,b,a]!=mid: mark[l,b,a]=mid; occ[l,b,a]+=sgn
                if d<rvv2 and markv[b,a]!=mid: markv[b,a]=mid; occv[b,a]+=sgn
    for u in pa:
        j=u//W; i=u-j*W
        if mark[0,j,i]!=mid: mark[0,j,i]=mid; occ[0,j,i]+=sgn
    for u in pv:
        j=u//W; i=u-j*W
        if markv[j,i]!=mid: markv[j,i]=mid; occv[j,i]+=sgn
@nb.njit(cache=True)
def over(occ,occv,hist,H,W,tl,vl,add):
    A=H*W; n=0
    for u in tl:
        l=u//A; r=u-l*A; j=r//W; i=r-j*W
        if occ[l,j,i]>1:
            n+=1; hist[l,j,i]+=add
    for u in vl:
        r=u%A; j=r//W; i=r-j*W
        if occv[j,i]>1: n+=1; hist[0,j,i]+=add
    return n

@nb.njit(cache=True)
def near(H,W,tl,y,x):
    A=H*W; b=1e9
    for u in tl:
        r=u%A; j=r//W; i=r-j*W; d=(i-x)**2+(j-y)**2
        if d<b: b=d
    return np.sqrt(b)+1
@nb.njit(cache=True)
def pcost(H,W,base,seq,viac,bend,thru):
    """geometric cost (no conflicts) of concatenated paths, each led by -1"""
    A=H*W; c=0.; p=-1; u=-1
    for v in seq:
        if v<0: u=-1; p=-1; continue
        if u>=0:
            l=v//A; r=v-l*A; j=r//W; i=r-j*W; l0=u//A; r0=u-l0*A; j0=r0//W; i0=r0-j0*W
            if l!=l0:
                c+=0.01 if thru[j,i] else viac
                p=-1
            else:
                dx=i-i0; dy=j-j0; d=0
                for k in range(8):
                    if DX[k]==dx and DY[k]==dy: d=k
                c+=(1.41421 if d&1 else 1.)*base[l,j,i]
                if p>=0 and p!=d:
                    t=abs(p-d); t=min(t,8-t); c+=bend*(1 if t==1 else 4 if t==2 else 30)
                p=d
        u=v
    return c

@nb.njit(cache=True)
def confl(occ,occv,H,W,tl,vl):
    A=H*W; o=np.empty(len(tl)+len(vl),np.int64); n=0
    for u in tl:
        r=u%A
        if occ[u//A,r//W,r%W]>1: o[n]=r; n+=1
    for r in vl:
        if occv[r//W,r%W]>1: o[n]=r; n+=1
    return o[:n]
@nb.njit(cache=True,fastmath=True)
def astar(H,W,legal,vlegal,base,hist,occ,occv,pres,src,tl,tgt,viac,bend,thru,hk,hv,dist,par,pdir,ver,vid,hw):
    """A* version of search(); tl = list of target nodes (tgt is set and cleared here); ver/vid = lazy reset stamps"""
    A=H*W; n=0; i0=W;i1=0;j0=H;j1=0
    for t in tl:
        tgt[t]=1; r=t%A; j=r//W; i=r-j*W; i0=min(i0,i); i1=max(i1,i); j0=min(j0,j); j1=max(j1,j)
    def h(i,j):
        dx=max(0,i0-i,i-i1); dy=max(0,j0-j,j-j1); return hw*(max(dx,dy)+.41421*min(dx,dy))
    for s in src:
        ver[s]=vid; dist[s]=0.; par[s]=-1; pdir[s]=-1; r=s%A; n=push(hk,hv,n,h(r%W,r//W),s)
    end=-1; cost=1e18; done=vid+1
    while n>0:
        k,u,n=pop(hk,hv,n)
        if ver[u]==done: continue
        ver[u]=done; g=dist[u]
        if tgt[u]>0: end=u; cost=g; break
        l=u//A; r=u-l*A; j=r//W; i=r-j*W; p=pdir[u]
        for d in range(8):
            a=i+DX[d]; b=j+DY[d]
            if a<0 or b<0 or a>=W or b>=H: continue
            if not legal[l,b,a]: continue
            v=l*A+b*W+a
            if ver[v]==done: continue
            c=(1.41421 if d&1 else 1.)*base[l,b,a]*(1+hist[l,b,a])*(1+pres*occ[l,b,a])
            if p>=0 and p<8 and p!=d:
                t=abs(p-d); t=min(t,8-t); c+=bend*(1 if t==1 else 4 if t==2 else 30)
            nd=g+c
            if ver[v]!=vid or nd<dist[v]-1e-9:
                ver[v]=vid; dist[v]=nd; par[v]=u; pdir[v]=d
                if n<len(hk)-1: n=push(hk,hv,n,nd+h(a,b),v)
        v=(1-l)*A+r
        if ver[v]==done: continue
        if thru[j,i]: c=0.01
        elif vlegal[j,i] : c=viac*(1+hist[0,j,i])*(1+pres*occv[j,i])
        else: continue
        nd=g+c
        if ver[v]!=vid or nd<dist[v]-1e-9:
            ver[v]=vid; dist[v]=nd; par[v]=u; pdir[v]=8
            if n<len(hk)-1: n=push(hk,hv,n,nd+h(i,j),v)
    for t in tl: tgt[t]=0
    return end,cost
