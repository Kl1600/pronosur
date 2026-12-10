import { useMemo, useState } from "react";
import type { Match, Veille } from "./types";
import { ISSUES, classerPronos, dateCourte, heure, jourLong, pct } from "./outils";

interface Props {
  matchs: Match[]; // matchs du bot + autres compétitions
  veille: Veille | null;
  filtre: (m: Match) => boolean;
}

function depuis(date?: string) {
  if (!date) return "";
  const min = Math.round((Date.now() - new Date(date.replace(" ", "T")).getTime()) / 60000);
  if (min < 1) return "à l'instant";
  if (min < 60) return `il y a ${min} min`;
  if (min < 48 * 60) return `il y a ${Math.round(min / 60)} h`;
  return `le ${dateCourte(date)}`;
}

function Fiab({ f }: { f: { taux: number; n: number } | null }) {
  if (!f) return null;
  return (
    <span className="fiab" title="Part des pronos de cette source qui se sont révélés justes, mesurée par le site">
      fiabilité mesurée {Math.round(f.taux * 100)} % sur {f.n}
    </span>
  );
}

export default function Pronos({ matchs, veille, filtre }: Props) {
  const [mode, setMode] = useState<"match" | "fil">("match");

  const avecPronos = useMemo(() => {
    const vm = veille?.matchs || {};
    return matchs
      .filter(filtre)
      .map((m) => ({ m, v: vm[m.cle], classes: classerPronos(m, vm[m.cle]?.pronos || [], veille) }))
      .filter((x) => x.classes.length > 0 || (x.v?.compos?.length ?? 0) > 0)
      .sort((a, b) => a.m.coup_envoi.localeCompare(b.m.coup_envoi));
  }, [matchs, veille, filtre]);

  const fil = useMemo(
    () =>
      avecPronos
        .flatMap(({ m, classes }) => classes.filter((p) => p.type === "article").map((p) => ({ m, p })))
        .sort((a, b) => (b.p.date || "").localeCompare(a.p.date || ""))
        .slice(0, 80),
    [avecPronos],
  );

  return (
    <div className="pronos-onglet">
      <div className="bandeau-pronos">
        <div>
          <b>Pronostics publiés sur Internet</b> (presse, sites de pronos, en français et en anglais) et vos pronos, pour les matchs des 48
          prochaines heures. Mise à jour automatique : toutes les 30 min avant un match, moins souvent avant.
          <br />
          <span className="discret">
            Classement : du résultat le plus probable au moins probable selon notre estimation (qui suit surtout les cotes du marché). Un prono bien
            classé n'est pas un prono sûr.
            {veille?.maj && ` Dernière recherche ${depuis(veille.maj)}.`} {veille && veille.statut !== "active" && `Veille : ${veille.statut}.`}
          </span>
        </div>
        <div className="bascule">
          <button className={mode === "match" ? "actif" : ""} onClick={() => setMode("match")}>
            Par match
          </button>
          <button className={mode === "fil" ? "actif" : ""} onClick={() => setMode("fil")}>
            Derniers sortis
          </button>
        </div>
      </div>

      {!veille && <p className="vide-grand">Chargement des pronostics…</p>}
      {veille && avecPronos.length === 0 && (
        <p className="vide-grand">
          Aucun prono trouvé pour l'instant. La recherche tourne en continu tant que la fenêtre « lancer_site » est ouverte : les premiers résultats
          arrivent en quelques minutes.
        </p>
      )}

      {mode === "fil" && fil.length > 0 && (
        <div className="fil">
          {fil.map(({ m, p }, i) => (
            <a key={i} className="fil-ligne" href={p.lien} target="_blank" rel="noreferrer">
              <span className="fil-quand">{depuis(p.date)}</span>
              <span className="fil-match">
                {m.dom} – {m.ext}
                <small>
                  {m.ligue} · {dateCourte(m.coup_envoi)} {heure(m.coup_envoi)}
                </small>
              </span>
              <span className="fil-titre">
                {p.choix !== null && <span className={`choix-badge c${p.choix}`}>{ISSUES[p.choix]}</span>}
                {p.titre}
                <small>
                  {p.source} <Fiab f={p.fiab} />
                </small>
              </span>
            </a>
          ))}
        </div>
      )}

      {mode === "match" &&
        avecPronos.map(({ m, v, classes }) => (
          <section key={m.cle} className="carte prono-match">
            <header className="carte-tete">
              <div>
                <div className="affiche">
                  {m.dom} <span className="contre">–</span> {m.ext}
                </div>
                <div className="meta">
                  {m.ligue} · {jourLong(m.coup_envoi)} à {heure(m.coup_envoi)}
                  {v?.maj && ` · recherché ${depuis(v.maj)}`}
                </div>
              </div>
              {m.p_finale ? (
                <div className="pastille">
                  Estimation : 1 <b>{pct(m.p_finale[0])}</b> · N <b>{pct(m.p_finale[1])}</b> · 2 <b>{pct(m.p_finale[2])}</b>
                </div>
              ) : (
                <div className="pastille">pas d'estimation (compétition hors modèle)</div>
              )}
            </header>

            {classes.length > 0 && (
              <ol className="classement">
                {classes.map((p, i) => (
                  <li key={i} className={p.choix === null ? "sans-choix" : ""}>
                    <span className="rang">{p.choix === null ? "•" : i + 1}</span>
                    <div className="prono-corps">
                      <div className="prono-ligne1">
                        {p.choix !== null ? (
                          <span className={`choix-badge c${p.choix}`}>
                            {ISSUES[p.choix]} · {p.libelle}
                          </span>
                        ) : p.libelle ? (
                          <span className="choix-badge autre">{p.libelle}</span>
                        ) : (
                          <span className="choix-badge autre">prono à lire dans l'article</span>
                        )}
                        {p.proba !== null && <span className="proba">notre estimation : {pct(p.proba)}</span>}
                      </div>
                      {p.lien ? (
                        <a href={p.lien} target="_blank" rel="noreferrer" className="prono-titre">
                          {p.titre}
                        </a>
                      ) : (
                        <span className="prono-titre">{p.titre}</span>
                      )}
                      <div className="prono-source">
                        {p.source} {p.date && `· ${depuis(p.date)}`} <Fiab f={p.fiab} />
                      </div>
                    </div>
                  </li>
                ))}
              </ol>
            )}

            {v?.compos && v.compos.length > 0 && (
              <details className="compos">
                <summary>Compos et annonces du match ({v.compos.length})</summary>
                <ul>
                  {v.compos.map((c, i) => (
                    <li key={i}>
                      <a href={c.lien} target="_blank" rel="noreferrer">
                        {c.titre}
                      </a>{" "}
                      <span className="discret">
                        {c.source} · {depuis(c.date)}
                      </span>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </section>
        ))}
    </div>
  );
}
