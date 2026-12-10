import type { Match, Poids } from "./types";
import { score } from "./outils";

export default function Stats({ hist, poids }: { hist: Match[]; poids: Poids }) {
  const H = hist.filter((h) => h.p_finale);
  const sources = [
    { nom: "Estimation finale", s: score(H, "p_finale") },
    { nom: "Modèle seul", s: score(H, "p_modele") },
    { nom: "Marché (cotes)", s: score(H, "p_marche") },
  ];
  const hum = H.flatMap((h) => Object.values(h.humains_detail || {}).map((v) => v.issue === h.resultat));
  const presse = H.filter((h) => h.presse != null).map((h) => h.presse === h.resultat);
  const taux = (xs: boolean[]) => xs.filter(Boolean).length / xs.length;

  return (
    <div className="stats">
      <p className="intro">
        Suivi sur <b>{H.length}</b> match{H.length > 1 ? "s" : ""} terminé{H.length > 1 ? "s" : ""}.
        {H.length < 50 && " C'est encore trop peu pour conclure : il faut plusieurs centaines de matchs pour que ces chiffres veuillent dire quelque chose."}
      </p>

      <div className="tuiles">
        {sources.map(({ nom, s }) => (
          <div className="tuile" key={nom}>
            <div className="tuile-titre">{nom}</div>
            {s ? (
              <>
                <div className="tuile-valeur">{Math.round(s.reussite * 100)} %</div>
                <div className="tuile-sous">de bons résultats · log-loss {s.logloss.toFixed(3)}</div>
              </>
            ) : (
              <div className="tuile-sous">pas de données</div>
            )}
          </div>
        ))}
        <div className="tuile">
          <div className="tuile-titre">Vos pronos</div>
          {hum.length ? (
            <>
              <div className="tuile-valeur">{Math.round(taux(hum) * 100)} %</div>
              <div className="tuile-sous">de réussite sur {hum.length} prono{hum.length > 1 ? "s" : ""}</div>
            </>
          ) : (
            <div className="tuile-sous">aucun prono sur un match terminé</div>
          )}
        </div>
        {presse.length > 0 && (
          <div className="tuile">
            <div className="tuile-titre">Pronostiqueurs (presse)</div>
            <div className="tuile-valeur">{Math.round(taux(presse) * 100)} %</div>
            <div className="tuile-sous">de réussite sur {presse.length}</div>
          </div>
        )}
      </div>

      <h3>Poids appris par le bot</h3>
      <table className="tableau petit">
        <tbody>
          <tr>
            <td>Marché (face au modèle)</td>
            <td>{Math.round(poids.marche * 100)} %</td>
          </tr>
          <tr>
            <td>Vos pronos</td>
            <td>{Math.round(poids.humain * 100)} %</td>
          </tr>
          <tr>
            <td>Pronostiqueurs (presse, sites)</td>
            <td>{Math.round((poids.presse ?? 0.05) * 100)} %</td>
          </tr>
          <tr>
            <td>Ajustement IA</td>
            <td>× {poids.ia.toFixed(2)}</td>
          </tr>
        </tbody>
      </table>

      <h3>Comment lire ces chiffres</h3>
      <ul className="explications">
        <li>
          <b>Bons résultats</b> : part des matchs où l'issue jugée la plus probable s'est produite. Sur le 1/N/2, le plafond réaliste est d'environ
          50 à 55 %.
        </li>
        <li>
          <b>Log-loss</b> : mesure la qualité des probabilités. Plus c'est bas, mieux c'est.
        </li>
        <li>
          Sur 5 saisons de Ligue 1 testées, le modèle fait 51,7 % contre 52,7 % pour les cotes Pinnacle, et parier sur ses « value » a perdu de 7
          à 10 %. Le marché reste plus précis que le modèle.
        </li>
      </ul>
    </div>
  );
}
