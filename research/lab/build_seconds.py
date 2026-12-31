# BTCUSDT spot 1s klines -> npz arrays on a full-second grid
import zipfile,glob,numpy as np,pandas as pd
from concurrent.futures import ProcessPoolExecutor
def rd(f):
    z=zipfile.ZipFile(f); n=z.namelist()[0]
    d=pd.read_csv(z.open(n),header=None,usecols=[0,1,2,3,4,5,8,9],names=list('tohlcvxynabk')[:12],dtype=None)
    d.columns=['t','o','h','l','c','v','n','tb'] if len(d.columns)==8 else d.columns
    t=d.t.to_numpy(np.int64); t=np.where(t>10**14,t//10**6,t//10**3)
    return t,d[['c','v','n','tb','h','l']].to_numpy(np.float64)
if __name__=='__main__':
    F=sorted(glob.glob('raw/bn1s/*.zip'))
    with ProcessPoolExecutor(4) as P: R=list(P.map(rd,F))
    t=np.concatenate([r[0] for r in R]); X=np.concatenate([r[1] for r in R]); 
    k=t>=1773705600-86400*2; t,X=t[k],X[k]; o=np.argsort(t); t,X=t[o],X[o]
    g0,g1=t[0],t[-1]; n=g1-g0+1; G=np.full((n,6),np.nan); G[t-g0]=X
    miss=np.isnan(G[:,0]); print('secs',n,'missing',miss.sum())
    idx=np.where(miss,0,np.arange(n)); np.maximum.accumulate(idx,out=idx); c=G[idx,0]
    G[miss,1:4]=0; G[miss,4]=c[miss]; G[miss,5]=c[miss]
    np.save('out/s_c.npy',c); np.save('out/s_v.npy',G[:,1].astype(np.float32)); np.save('out/s_n.npy',G[:,2].astype(np.float32)); np.save('out/s_tb.npy',G[:,3].astype(np.float32)); np.save('out/s_miss.npy',miss); np.save('out/s_h.npy',G[:,4]); np.save('out/s_l.npy',G[:,5]); np.save('out/s_t0.npy',np.array([g0]))
    print(pd.Timestamp(g0,unit='s'),pd.Timestamp(g1,unit='s'))
