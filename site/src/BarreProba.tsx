import type { Proba } from "./types";
import { ISSUES } from "./outils";

/** Barre empilée 1 / N / 2. Chaque segment porte son libellé : la couleur n'est jamais seule. */
export default function BarreProba({ titre, p, fort }: { titre: string; p?: Proba | null; fort?: boolean }) {
  return (
    <div className={`barre-ligne${fort ? " fort" : ""}`}>
      <span className="barre-titre">{titre}</span>
      {p ? (
        <div className="barre" role="img" aria-label={`${titre} : ${ISSUES.map((s, i) => `${s} ${Math.round(p[i] * 100)} %`).join(", ")}`}>
          {p.map((x, i) => (
            <div key={i} className={`seg seg-${i}`} style={{ flexGrow: Math.max(x, 0.0001) }} title={`${ISSUES[i]} : ${(x * 100).toFixed(1)} %`}>
              {x >= 0.12 && (
                <span>
                  {ISSUES[i]} {Math.round(x * 100)}%
                </span>
              )}
            </div>
          ))}
        </div>
      ) : (
        <span className="vide">indisponible</span>
      )}
    </div>
  );
}
