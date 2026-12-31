"""ETH 15-minute quote at the decision minute of each listed window (public Kalshi data). python eth.py LIST.json OUT.json"""
import json,sys,time,threading,urllib.request,urllib.error,random
from concurrent.futures import ThreadPoolExecutor
L=json.load(open(sys.argv[1])); B='https://api.elections.kalshi.com/trade-api/v2'; CUT=1795564800
try: O=json.load(open(sys.argv[2]))
except Exception: O={}
lk=threading.Lock(); nx=[time.time()]; ag=[0]
def ask(u):
    for k in range(8):
        with lk: t=max(time.time(),nx[0]); nx[0]=t+1/18
        time.sleep(max(0,t-time.time()))
        try:
            with urllib.request.urlopen(urllib.request.Request(B+u,headers={'User-Agent':'candles'}),timeout=20) as r: return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code==404: return None
            ag[0]+=1; time.sleep(1+k*random.random())
        except Exception: ag[0]+=1; time.sleep(1+k)
def one(j):
    tk,T=j; e=tk.replace('KXBTC15M','KXETH15M'); T=int(T)//60*60; a=f'start_ts={T}&end_ts={T}&period_interval=1'
    d=ask(f'/historical/markets/{e}/candlesticks?{a}') if T<CUT else ask(f'/markets/candlesticks?market_tickers={e}&{a}')
    c=(d or {}).get('candlesticks') or ((d or {}).get('markets') or [{}])[0].get('candlesticks') or []
    f=lambda x,s: float(x[s].get('close_dollars') or x[s].get('close')) if x.get(s) and (x[s].get('close_dollars') or x[s].get('close')) is not None else None
    return tk,([f(c[-1],'yes_bid'),f(c[-1],'yes_ask')] if c else None)
t0=time.time(); W=[j for j in L if j[0] not in O]
with ThreadPoolExecutor(14) as X:
    for k,(t,v) in enumerate(X.map(one,W)):
        O[t]=v
        if k%500==499: print(k+1,len(W),round(time.time()-t0),'again',ag,sum(v is None for v in O.values()),flush=True); json.dump(O,open(sys.argv[2],'w'))
json.dump(O,open(sys.argv[2],'w')); print('DONE',len(O),'missing',sum(v is None for v in O.values()),round(time.time()-t0),ag,flush=True)
