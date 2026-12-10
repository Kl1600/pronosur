import type { Match } from "./types";
import { analyser, resume } from "./marches";
import { pct } from "./outils";

export default function ParisMatch({ m }: { m: Match }) {
  const a = analyser(m);
  if (!a) return null;
  const props = resume(a, m);
  const groupes = [...new Set(a.paris.map((p) => p.groupe))];

  return (
    <div className="paris">
      {props.length > 0 && (
        <div className="propositions">
          
          {props.map((p, i) => (
            <span key={i} className={`prop${p.p >= 0.65 ? " fort" : ""}`} title={`Cote « juste » : ${(1 / p.p).toFixed(2)}`}>
              {p.libelle} <b>{pct(p.p)}</b>
            </span>
          ))}
        </div>
      )}
      <details>
        <summary>Tous les paris calculés (buts, mi-temps, premier but, tirs, scores)</summary>
        <div className="paris-grille">
          {groupes.map((g) => (
            <div key={g} className="paris-groupe">
              <div className="paris-titre">{g}</div>
              {a.paris
                .filter((p) => p.groupe === g)
                .map((p, i) => (
                  <div key={i} className="paris-ligne">
                    <span>{p.libelle}</span>
                    <span className="paris-p">
                      <span className="mini-barre" style={{ width: `${Math.round(p.p * 100)}%` }} />
                      {pct(p.p)}
                    </span>
                  </div>
                ))}
            </div>
          ))}
          <div className="paris-groupe">
            <div className="paris-titre">Scores les plus probables</div>
            {a.scores.map((s) => (
              <div key={s.score} className="paris-ligne">
                <span>
                  {m.dom} {s.score} {m.ext}
                </span>
                <span className="paris-p">{pct(s.p)}</span>
              </div>
            ))}
          </div>
          <div className="paris-groupe">
            <div className="paris-titre">Joueurs (buteur, passeur, duel de buteurs)</div>
            <p className="discret">
              Pas encore disponible : les données utilisées par le bot n'ont pas les buteurs ni les passeurs. Il faut une source de statistiques par
              joueur ; on ne proposera un joueur que si sa probabilité est vraiment haute.
            </p>
          </div>
        </div>
        <p className="discret">
          Buts attendus utilisés : {m.dom} {a.lh.toFixed(2)} – {a.la.toFixed(2)} {m.ext}
          {a.tirs && ` · tirs attendus ${a.tirs.dom} – ${a.tirs.ext}`}. Calculs déduits de l'estimation finale (surtout les cotes du marché) et du
          modèle ; les tirs et les mi-temps sont des approximations. Aucun pari n'est sûr.
        </p>
      </details>
    </div>
  );
}
