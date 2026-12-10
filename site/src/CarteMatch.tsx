import { useState } from "react";
import type { DemandeSite, Match } from "./types";
import BarreProba from "./BarreProba";
import ParisMatch from "./ParisMatch";
import { ISSUES, heure, libelleIssue, meilleurEcart, versDate } from "./outils";
import { annulerProno, envoyerProno } from "./api";

interface Props {
  m: Match;
  seuil: number;
  nom: string;
  enAttente: DemandeSite[];
  apresEnvoi: () => void;
  nbPronosWeb: number;
  voirPronos: () => void;
}

export default function CarteMatch({ m, seuil, nom, enAttente, apresEnvoi, nbPronosWeb, voirPronos }: Props) {
  const [issue, setIssue] = useState<number | null>(null);
  const [confiance, setConfiance] = useState(3);
  const [msg, setMsg] = useState<{ ok: boolean; texte: string } | null>(null);
  const [envoi, setEnvoi] = useState(false);

  const commence = versDate(m.coup_envoi) <= new Date();
  const ecart = meilleurEcart(m);
  const pronos = Object.values(m.humains_detail || {});
  const miens = enAttente.filter((d) => d.id === m.id);

  async function valider() {
    if (issue === null) return;
    if (!nom.trim()) {
      setMsg({ ok: false, texte: "Indique ton prénom en haut de la page." });
      return;
    }
    setEnvoi(true);
    try {
      setMsg({ ok: true, texte: await envoyerProno(m.id, issue, confiance, nom.trim()) });
      setIssue(null);
      apresEnvoi();
    } catch (e) {
      setMsg({ ok: false, texte: (e as Error).message });
    } finally {
      setEnvoi(false);
    }
  }

  async function annuler() {
    try {
      setMsg({ ok: true, texte: await annulerProno(m.id, nom.trim()) });
      apresEnvoi();
    } catch (e) {
      setMsg({ ok: false, texte: (e as Error).message });
    }
  }

  return (
    <article className="carte">
      <header className="carte-tete">
        <div>
          <div className="affiche">
            {m.dom} <span className="contre">–</span> {m.ext}
          </div>
          <div className="meta">
            {m.id ? `#${m.id} · ` : ""}{m.ligue} · {heure(m.coup_envoi)}
            {m.buts_attendus && ` · buts attendus ${m.buts_attendus[0]} – ${m.buts_attendus[1]}`}
          </div>
        </div>
        {m.p_finale && (
          <div className="pastille" title="Issue la plus probable selon l'estimation finale (ce n'est pas une certitude)">
            plus probable : <b>{ISSUES[m.p_finale.indexOf(Math.max(...m.p_finale))]}</b>
          </div>
        )}
      </header>

      {m.hors_modele ? (
        <p className="hors-modele">
          Pas de probabilités pour ce match : au moins une des deux équipes joue dans un championnat que le bot ne suit pas. Les pronostics publiés
          sont dans l'onglet Pronos.
        </p>
      ) : (
        <>
          {m.inter_ligues && (
            <p className="note-inter">
              ⚠️ Équipes de championnats différents : le niveau de chaque championnat est estimé grossièrement, ces probabilités sont moins fiables.
            </p>
          )}
          <BarreProba titre="Modèle" p={m.p_modele} />
          <BarreProba titre="Marché" p={m.p_marche} />
          <BarreProba titre="Estimation finale" p={m.p_finale} fort />
          <ParisMatch m={m} />
        </>
      )}

      <div className="details">
        {m.cotes && (
          <span>
            Cotes moyennes : 1 <b>{m.cotes[0].toFixed(2)}</b> · N <b>{m.cotes[1].toFixed(2)}</b> · 2 <b>{m.cotes[2].toFixed(2)}</b>
          </span>
        )}
        {ecart &&
          (ecart.ecart > seuil ? (
            <span className="note-ecart">
              Écart avec la cote : {ISSUES[ecart.issue]} à {ecart.cote.toFixed(2)} (cote « juste » {ecart.coteJuste.toFixed(2)},{" "}
              {ecart.ecart > 0 ? "+" : ""}
              {Math.round(ecart.ecart * 100)} %). Les tests montrent que ces écarts ne sont pas rentables sur la durée.
            </span>
          ) : (
            <span>Pas d'écart notable avec les cotes.</span>
          ))}
      </div>

      {m.ia?.resume && <p className="ia">🤖 {m.ia.resume}</p>}

      {(pronos.length > 0 || miens.length > 0) && (
        <div className="pronos">
          <b>Vos pronos :</b>{" "}
          {pronos.map((p, i) => (
            <span key={i} className="tag">
              {p.nom || "?"} → {ISSUES[p.issue]} ({p.confiance}/5)
            </span>
          ))}
          {miens.map((d, i) => (
            <span key={`a${i}`} className="tag attente" title="Le bot doit tourner pour prendre en compte ce prono">
              {d.nom} → {d.action === "annuler" ? "annulation" : `${ISSUES[d.issue ?? 0]} (${d.confiance}/5)`} · en attente du bot
            </span>
          ))}
        </div>
      )}

      {nbPronosWeb > 0 && (
        <button className="lien gauche" onClick={voirPronos}>
          📰 {nbPronosWeb} prono{nbPronosWeb > 1 ? "s" : ""} publié{nbPronosWeb > 1 ? "s" : ""} sur Internet : voir le classement
        </button>
      )}

      {!m.id ? null : commence ? (
        <p className="ferme">Le match a commencé : les pronos sont fermés.</p>
      ) : (
        <div className="saisie">
          <span className="saisie-titre">Ton prono :</span>
          <div className="choix">
            {[0, 1, 2].map((i) => (
              <button key={i} className={issue === i ? "actif" : ""} onClick={() => setIssue(i)} title={libelleIssue(i, m)}>
                {ISSUES[i]}
              </button>
            ))}
          </div>
          <label className="confiance">
            Confiance {confiance}/5
            <input type="range" min={1} max={5} value={confiance} onChange={(e) => setConfiance(+e.target.value)} />
          </label>
          <button className="principal" disabled={issue === null || envoi} onClick={valider}>
            {envoi ? "Envoi…" : "Enregistrer"}
          </button>
          {nom.trim() && pronos.some((p) => p.nom.toLowerCase() === nom.trim().toLowerCase()) && (
            <button className="lien" onClick={annuler}>
              Retirer mon prono
            </button>
          )}
        </div>
      )}
      {issue !== null && !commence && <p className="aide">Tu choisis : {libelleIssue(issue, m)}, confiance {confiance}/5.</p>}
      {msg && <p className={msg.ok ? "msg-ok" : "msg-err"}>{msg.texte}</p>}
    </article>
  );
}
