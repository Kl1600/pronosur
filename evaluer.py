import numpy as np
import pandas as pd

b = pd.read_csv("backtest.csv")
b["Saison"] = b.Saison.astype(str)
b["res"] = b.FTR.map({"H": 0, "D": 1, "A": 2})
P = b[["pH", "pD", "pA"]].values
y = b.res.values


def marche(cols):
    o = b[cols].values
    imp = 1 / o
    return imp / imp.sum(1, keepdims=True), o


def scores(P, mask):
    Pm, ym = P[mask], y[mask]
    acc = (Pm.argmax(1) == ym).mean()
    ll = -np.log(Pm[np.arange(len(ym)), ym]).mean()
    oh = np.eye(3)[ym]
    brier = ((Pm - oh) ** 2).sum(1).mean()
    return acc, ll, brier


# ---- 1. Qualité des probabilités : modèle vs marché (Pinnacle clôture, sinon moyenne clôture)
ref_cols = ["PSCH", "PSCD", "PSCA"]
mask = b[ref_cols].notna().all(1).values
Pmk, _ = marche(ref_cols)
print("=== Qualité des probabilités (matchs avec cotes Pinnacle de clôture) ===")
print(f"n = {mask.sum()}")
for nom, PP in [("Modèle", P), ("Pinnacle clôture", Pmk)]:
    acc, ll, br = scores(PP, mask)
    print(f"{nom:18s} réussite {acc:.1%} | log-loss {ll:.4f} | Brier {br:.4f}")
print(f"{'Toujours domicile':18s} réussite {(y[mask]==0).mean():.1%}")

# par saison
print("\nRéussite par saison (modèle / Pinnacle):")
for s, g in b[mask].groupby("Saison"):
    m2 = mask & (b.Saison == s).values
    print(s, f"{scores(P, m2)[0]:.1%} / {scores(Pmk, m2)[0]:.1%}  (n={m2.sum()})")

# ---- 2. Paris à value
def value_bets(cols_cote, seuil, nom, close_cols=None):
    o = b[cols_cote].values
    ok = ~np.isnan(o).any(1)
    ev = P * o - 1
    paris = []
    for i in np.where(ok)[0]:
        k = ev[i].argmax()
        if ev[i, k] > seuil:
            gain = o[i, k] - 1 if y[i] == k else -1
            clv = np.nan
            if close_cols is not None and not np.isnan(b.loc[i, close_cols]).any():
                c = b.loc[i, close_cols].values.astype(float)
                pc = (1 / c) / (1 / c).sum()
                clv = o[i, k] * pc[k] - 1  # >0 = on a battu la cote de clôture
            paris.append((b.Saison[i], k, o[i, k], gain, clv))
    p = pd.DataFrame(paris, columns=["saison", "issue", "cote", "gain", "clv"])
    if len(p) == 0:
        print(nom, "aucun pari"); return
    roi = p.gain.mean()
    se = p.gain.std() / np.sqrt(len(p))
    print(f"{nom:40s} paris {len(p):4d} | réussite {(p.gain>0).mean():.1%} | cote moy {p.cote.mean():.2f} "
          f"| ROI {roi:+.1%} (±{1.96*se:.1%}) | CLV moy {p.clv.mean():+.1%}")
    return p


print("\n=== Paris à value (mise fixe, meilleure issue si EV > seuil) ===")
for seuil in [0.0, 0.05, 0.10]:
    value_bets(["PSH", "PSD", "PSA"], seuil, f"Pinnacle ouverture, seuil {seuil:.0%}", ["PSCH", "PSCD", "PSCA"])
for seuil in [0.0, 0.05, 0.10]:
    value_bets(["B365H", "B365D", "B365A"], seuil, f"Bet365, seuil {seuil:.0%}", ["PSCH", "PSCD", "PSCA"])
for seuil in [0.05, 0.10]:
    value_bets(["MaxH", "MaxD", "MaxA"], seuil, f"Meilleure cote marché, seuil {seuil:.0%}", ["PSCH", "PSCD", "PSCA"])

# référence : parier aveuglément le favori du modèle à Bet365
o = b[["B365H", "B365D", "B365A"]].values
k = P.argmax(1)
g = np.where(k == y, o[np.arange(len(y)), k] - 1, -1)
print(f"\nParier le favori du modèle à chaque match (Bet365) : {len(g)} paris, réussite {(g>0).mean():.1%}, ROI {np.nanmean(g):+.1%}")

# saison en cours 2026-27
c = b.Saison == "2627"
print(f"\nSaison 2026-27 : {c.sum()} matchs, réussite modèle {(P[c].argmax(1)==y[c]).mean():.1%}")
