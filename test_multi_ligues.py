import glob, os, sys, warnings
import pandas as pd
warnings.filterwarnings("ignore")
from modele_tirs import backtest_v2
code = sys.argv[1]
D = "/mnt/user-data/uploads/Documents/bot-pronos/data"
fr = []
for f in sorted(glob.glob(f"{D}/{code}_*.csv")):
    d = pd.read_csv(f, encoding="latin1", on_bad_lines="skip"); d["Saison"] = os.path.basename(f).split("_")[1][:4]; fr.append(d)
df = pd.concat(fr, ignore_index=True).dropna(subset=["HomeTeam","AwayTeam","FTHG","FTAG"])
df["Date"] = pd.to_datetime(df.Date, dayfirst=True, format="mixed")
df = df.sort_values("Date").reset_index(drop=True)
backtest_v2(df, 0.5).to_csv(f"bt_{code}.csv", index=False)
print("ok", code)
