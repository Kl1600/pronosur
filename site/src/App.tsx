import { useCallback, useEffect, useMemo, useState } from "react";
import type { Competition, Etat, Match, Veille } from "./types";
import { chargerEtat, chargerVeille } from "./api";
import { jourLong, normaliser } from "./outils";
import CarteMatch from "./CarteMatch";
import Historique from "./Historique";
import Pronos from "./Pronos";
import Stats from "./Stats";

type Onglet = "matchs" | "pronos" | "historique" | "stats";

function grouperParJour(ms: Match[]) {
  const g = new Map<string, Match[]>();
  for (const m of [...ms].sort((a, b) => a.coup_envoi.localeCompare(b.coup_envoi) || a.ligue.localeCompare(b.ligue))) {
    const j = m.coup_envoi.slice(0, 10);
    g.set(j, [...(g.get(j) || []), m]);
  }
  return [...g.values()];
}

export default function App() {
  const [etat, setEtat] = useState<Etat | null>(null);
  const [veille, setVeille] = useState<Veille | null>(null);
  const [erreur, setErreur] = useState<string | null>(null);
  const [onglet, setOnglet] = useState<Onglet>(() => {
    const h = window.location.hash.slice(1);
    return (["matchs", "pronos", "historique", "stats"].includes(h) ? h : "matchs") as Onglet;
  });
  useEffect(() => {
    window.location.hash = onglet;
  }, [onglet]);
  const [nom, setNom] = useState(() => localStorage.getItem("pronosur-nom") || "");
  const [ligue, setLigue] = useState(() => localStorage.getItem("pronosur-ligue") || "");
  const [recherche, setRecherche] = useState("");

  const rafraichir = useCallback(() => {
    chargerEtat()
      .then((e) => {
        setEtat(e);
        setErreur(null);
      })
      .catch(() => setErreur("Impossible de lire les données pour le moment. Le serveur se met à jour : réessaie dans une minute."));
    chargerVeille()
      .then(setVeille)
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    rafraichir();
    const t = setInterval(rafraichir, 30000);
    return () => clearInterval(t);
  }, [rafraichir]);

  useEffect(() => localStorage.setItem("pronosur-nom", nom), [nom]);
  useEffect(() => localStorage.setItem("pronosur-ligue", ligue), [ligue]);

  const tous = useMemo(() => (etat ? [...etat.a_venir, ...(etat.autres_matchs || [])] : []), [etat]);
  const groupes = useMemo(() => {
    const compte = (nom: string) => tous.filter((m) => m.ligue === nom).length;
    const comps = [...(etat?.competitions || [])];
    for (const nom of new Set(tous.map((m) => m.ligue)))
      if (!comps.some((c) => c.nom === nom)) comps.push({ nom, type: "coupe", jours: null, ok: true });
    const titres: [Competition["type"], string][] = [
      ["ligue", "Championnats"],
      ["coupe", "Coupes nationales"],
      ["europe", "Coupes d'Europe"],
      ["inter", "Sélections nationales"],
    ];
    return titres.map(([t, titre]) => ({
      titre,
      comps: comps
        .filter((c) => c.type === t)
        .map((c) => ({ ...c, n: compte(c.nom) }))
        .sort((a, b) => b.n - a.n || a.nom.localeCompare(b.nom, "fr")),
    }));
  }, [tous, etat]);

  const filtre = useCallback(
    (m: Match) => {
      if (ligue && m.ligue !== ligue) return false;
      const q = normaliser(recherche.trim());
      return !q || normaliser(`${m.dom} ${m.ext} ${m.ligue}`).includes(q);
    },
    [ligue, recherche],
  );
  const visibles = useMemo(() => tous.filter(filtre), [tous, filtre]);
  const nbPronos = useMemo(() => Object.values(veille?.matchs || {}).reduce((n, v) => n + v.pronos.length, 0), [veille]);

  return (
    <div className="page">
      <header className="entete">
        <div className="marque">
          <span className="logo">⚽</span>
          <div>
            <h1>PronoSur IA</h1>
            <p>Probabilités foot : modèle, marché, pronostics publiés et vos pronos</p>
          </div>
        </div>
        {etat && (
          <div className={`statut ${etat.bot_actif ? "actif" : "arrete"}`}>
            <span className="point" aria-hidden />
            <span>
              {etat.bot_actif ? "Bot en marche" : "Bot arrêté"}
              {etat.derniere_maj && (
                <small>
                  Données du {etat.derniere_maj.slice(8, 10)}/{etat.derniere_maj.slice(5, 7)} à {etat.derniere_maj.slice(11, 16)}
                </small>
              )}
            </span>
          </div>
        )}
      </header>

      <div className="avertissement">
        Ce sont des probabilités, pas des certitudes. <b>Aucun pari n'est sûr.</b> Les tests montrent que les cotes du marché sont plus précises que le
        modèle : ne mise pas d'argent sur ces pronos.
      </div>

      <nav className="onglets">
        {(
          [
            ["matchs", `Matchs à venir${etat ? ` (${tous.length})` : ""}`],
            ["pronos", `Pronos${veille ? ` (${nbPronos})` : ""}`],
            ["historique", `Historique${etat ? ` (${etat.historique.length})` : ""}`],
            ["stats", "Statistiques"],
          ] as [Onglet, string][]
        ).map(([k, t]) => (
          <button key={k} className={onglet === k ? "actif" : ""} onClick={() => setOnglet(k)}>
            {t}
          </button>
        ))}
        <label className="prenom">
          Ton prénom
          <input value={nom} onChange={(e) => setNom(e.target.value)} placeholder="ex : Mayol" maxLength={30} />
        </label>
      </nav>

      {(onglet === "matchs" || onglet === "pronos") && etat && (
        <div className="filtres">
          <select value={ligue} onChange={(e) => setLigue(e.target.value)}>
            <option value="">Toutes les compétitions ({tous.length} matchs)</option>
            {groupes.map((g) => (
              <optgroup key={g.titre} label={g.titre}>
                {g.comps.map((c) => (
                  <option key={c.nom} value={c.nom} disabled={c.n === 0}>
                    {c.nom} :{" "}
                    {c.non_disponible
                      ? "non disponible (aucune source gratuite)"
                      : c.n > 0
                        ? `${c.n} match${c.n > 1 ? "s" : ""}`
                        : !c.ok
                          ? "source indisponible"
                          : `pas de match${c.jours ? ` dans les ${c.jours} jours` : ""}`}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
          <input value={recherche} onChange={(e) => setRecherche(e.target.value)} placeholder="Chercher une équipe…" />
        </div>
      )}

      {erreur && <p className="msg-err bloc">{erreur}</p>}
      {!etat && !erreur && <p className="vide-grand">Chargement…</p>}

      {etat && !etat.bot_actif && (
        <p className="info bloc">
          Le bot ne tourne pas : les matchs et les cotes ne se mettent plus à jour, et les pronos saisis ici attendent qu'il redémarre. Double-clique
          sur <code>demarrer_bot.command</code> pour le relancer.
        </p>
      )}

      {etat && onglet === "matchs" && (
        <main>
          {visibles.length === 0 ? (
            <p className="vide-grand">
              {tous.length === 0
                ? "Aucun match à venir pour l'instant. Les calendriers se remplissent en semaine : le bot et le site les ajoutent tout seuls."
                : "Aucun match ne correspond à ta recherche."}
            </p>
          ) : (
            grouperParJour(visibles).map((jour) => (
              <section key={jour[0].coup_envoi.slice(0, 10)}>
                <h2 className="jour">
                  {jourLong(jour[0].coup_envoi)} <span className="discret">· {jour.length} match{jour.length > 1 ? "s" : ""}</span>
                </h2>
                <div className="grille">
                  {jour.map((m) => (
                    <CarteMatch
                      key={m.cle}
                      m={m}
                      seuil={etat.seuil_value}
                      nom={nom}
                      enAttente={etat.en_attente_site}
                      apresEnvoi={rafraichir}
                      nbPronosWeb={veille?.matchs[m.cle]?.pronos.length ?? 0}
                      voirPronos={() => {
                        setRecherche(m.dom);
                        setOnglet("pronos");
                      }}
                    />
                  ))}
                </div>
              </section>
            ))
          )}
        </main>
      )}
      {etat && onglet === "pronos" && <Pronos matchs={tous} veille={veille} filtre={filtre} />}
      {etat && onglet === "historique" && <Historique hist={etat.historique} />}
      {etat && onglet === "stats" && <Stats hist={etat.historique} poids={etat.poids} />}

      <footer className="pied">
        Probabilités, pas des certitudes. Aucun pari n'est sûr : joue avec modération. En cas de besoin, joueurs-info-service.fr ou 09 74 75 13 13.
      </footer>
    </div>
  );
}
