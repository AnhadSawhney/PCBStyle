"""Where can a new through via go?  via_ok(R, net, owns) -> bool mask of grid cells where a via of net clears every copper
layer (R = nrt.NR router; owns = points whose copper clusters belong to the net).  candidates(R, ok, pad) -> nearest sites."""
import numpy as np, math
from scipy import ndimage
import rt
def via_ok(R, net, owns, via_d=None):
    ok=None; via_d = via_d or getattr(R, 'via_d', 0.6)
    for L in R.d['layers']:
        R.build_layer(L); R.ctx_net=net
        R.ctx_cids={R.cid_at(p,L) for p in owns}-{None}
        f=~R.blocked(L,[])
        ok = f if ok is None else (ok & f)
    # the free mask is for a track centre line; a via is wider: erode by (via_d - track_w) / 2
    rad=(via_d-R.w)/2/rt.G; n=int(math.ceil(rad)); st=np.zeros((2*n+1,2*n+1),bool)
    for i in range(2*n+1):
        for j in range(2*n+1):
            if math.hypot(i-n,j-n)<=rad+1e-9: st[j,i]=True
    return ndimage.binary_erosion(ok, structure=st)
def free_mask(R, layer, net, owns):
    R.build_layer(layer); R.ctx_net=net
    R.ctx_cids={R.cid_at(p,layer) for p in owns}-{None}
    return ~R.blocked(layer,[])
def candidates(R, ok, pad, rmax=4.0):
    i0,j0=R.ij(pad); n=int(rmax/rt.G); c=[]
    for j in range(max(0,j0-n),j0+n+1):
        for i in range(max(0,i0-n),i0+n+1):
            if ok[j,i]:
                dd=math.hypot(i-i0,j-j0)*rt.G
                if dd<=rmax: c.append((dd,R.xy(i,j)))
    c.sort(); return c
