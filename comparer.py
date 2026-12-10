import numpy as np, pandas as pd, sys, warnings
warnings.filterwarnings("ignore")
fichiers = {"v1 buts (Dixon-Coles)": "backtest.csv"} | {f"v2 a={a}": f"backtest_a{a}.csv" for a in ["1.0","0.5","0.3","0.0"]}
bases = {k: pd.read_csv(v) for k, v in fichiers.items()}
key = lambda d: d.Date.astype(str) + d.HomeTeam
commun = set.intersection(*[set(key(d)) for d in bases.values()])
def ana(b, nom):
    b = b[key(b).isin(commun)].sort_values(["Date","HomeTeam"]).reset_index(drop=True)
    y = b.FTR.map({"H":0,"D":1,"A":2}).values; P = b[["pH","pD","pA"]].values
    m = b[["PSCH","PSCD","PSCA"]].notna().all(1).values
    c = b[["PSCH","PSCD","PSCA"]].values; pc = (1/c)/(1/c).sum(1,keepdims=True)
    acc = (P[m].argmax(1)==y[m]).mean(); ll = -np.log(P[m][np.arange(m.sum()),y[m]]).mean()
    res = [nom, f"{acc:.1%}", f"{ll:.4f}"]
    for cols in (["PSH","PSD","PSA"], ["B365H","B365D","B365A"]):
        o = b[cols].values; ev = P*o-1; k = ev.argmax(1)
        sel = (ev.max(1)>0.05) & m & (o[np.arange(len(y)),k] < 3.5)
        g = np.where(k[sel]==y[sel], o[sel,k[sel]]-1, -1)
        clv = (o[sel,k[sel]]*pc[sel,k[sel]]-1).mean()
        res += [f"{sel.sum()} paris ROI {g.mean():+.1%} ±{1.96*g.std()/np.sqrt(len(g)):.1%} CLV {clv:+.1%}"]
    ref = [ "Pinnacle clôture", f"{(pc[m].argmax(1)==y[m]).mean():.1%}", f"{-np.log(pc[m][np.arange(m.sum()),y[m]]).mean():.4f}"]
    return res, ref
print("modèle | réussite | log-loss | value Pinnacle ouverture (EV>5%, cote<3.5) | value Bet365")
for nom, b in bases.items():
    r, ref = ana(b, nom); print(" | ".join(r))
print(" | ".join(ref))
