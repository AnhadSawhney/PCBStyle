import os,sys,math
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','octiroute'))
import octi,polish
def problem(off=.25):
    """two bent lines side by side"""
    p=octi.Problem(gap=.1)
    for dx,net in ((0,'a'),(off,'b')):
        a=p.point(dx,0,True); b=p.point(dx,1); c=p.point(dx+2,3); d=p.point(dx+2,4,True)
        p.seg(a,b,0,net,.2); p.seg(b,c,0,net,.2); p.seg(c,d,0,net,.2)
    return p
def test_solve_spreads_and_stays_octilinear():
    p=problem(.35); assert polish.check(p); p.solve(); assert not polish.check(p)
    for s in p.S:
        a,b=p.P[s['a']],p.P[s['b']]; dx,dy=abs(a[0]-b[0]),abs(a[1]-b[1]); assert min(dx,dy,abs(dx-dy))<1e-3
def test_fatten_keeps_clearance():
    p=problem(.6); polish.fatten(p); assert not polish.check(p); assert max(s['w'] for s in p.S)==.25
def test_chamfer():
    T=[[0,0,1,0,0,'n',.2],[1,0,1,1,0,'n',.2]]; polish.chamfer(T,[],('n',)); assert len(T)==3 and abs(math.hypot(T[2][0]-T[2][2],T[2][1]-T[2][3])-.2*2**.5)<1e-3
if __name__=='__main__':
    for k,f in list(globals().items()):
        if k.startswith('test_'): f(); print(k,'ok')
