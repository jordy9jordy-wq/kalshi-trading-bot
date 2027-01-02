import urllib.request,os
from concurrent.futures import ThreadPoolExecutor
B='https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/data/'
import datetime as D
J=[]
for m in range(3,12):
    J.append((f'spot/monthly/klines/BTCUSDT/1s/BTCUSDT-1s-2026-{m:02d}.zip','bn1s'))
    J.append((f'futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2026-{m:02d}.zip','um'))
    J.append((f'futures/um/monthly/premiumIndexKlines/BTCUSDT/1m/BTCUSDT-1m-2026-{m:02d}.zip','um/prem'))
d=D.date(2026,3,18)
while d<=D.date(2026,12,30):
    if d.month==12:
        J.append((f'spot/daily/klines/BTCUSDT/1s/BTCUSDT-1s-{d}.zip','bn1s'))
        J.append((f'futures/um/daily/premiumIndexKlines/BTCUSDT/1m/BTCUSDT-1m-{d}.zip','um/prem'))
    J.append((f'futures/um/daily/metrics/BTCUSDT/BTCUSDT-metrics-{d}.zip','um/metrics'))
    d+=D.timedelta(1)
def g(j):
    u,k=j; p=f'raw/{k}/{os.path.basename(u)}'; os.makedirs(os.path.dirname(p),exist_ok=True)
    if os.path.exists(p): return
    for i in range(4):
        try:
            b=urllib.request.urlopen(B+u,timeout=120).read(); open(p+'.t','wb').write(b); os.rename(p+'.t',p); return
        except Exception as e: err=e
    print('FAIL',u,err,flush=True)
with ThreadPoolExecutor(8) as P: list(P.map(g,J))
print('done',len(J))
