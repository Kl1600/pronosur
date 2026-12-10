import type { Match } from "./types";
import { ISSUES, dateCourte, favori, heure } from "./outils";

export default function Historique({ hist }: { hist: Match[] }) {
  if (!hist.length) return <p className="vide-grand">Aucun match terminé pour l'instant.</p>;
  const tries = [...hist].sort((a, b) => b.coup_envoi.localeCompare(a.coup_envoi));
  return (
    <div className="tableau-boite">
      <table className="tableau">
        <thead>
          <tr>
            <th>Date</th>
            <th>Match</th>
            <th>Résultat</th>
            <th>Plus probable (estimation)</th>
            <th title="Probabilité que l'estimation finale donnait au résultat réel">Proba donnée au résultat</th>
            <th>Vos pronos</th>
          </tr>
        </thead>
        <tbody>
          {tries.map((h) => {
            const f = h.p_finale ? favori(h.p_finale) : null;
            const bon = f !== null && f === h.resultat;
            const pronos = Object.values(h.humains_detail || {});
            return (
              <tr key={h.cle}>
                <td>
                  {dateCourte(h.coup_envoi)} <span className="discret">{heure(h.coup_envoi)}</span>
                </td>
                <td>
                  {h.dom} – {h.ext}
                </td>
                <td>
                  <b>{h.resultat !== undefined ? ISSUES[h.resultat] : "?"}</b>
                </td>
                <td>
                  {f !== null ? (
                    <span className={bon ? "bon" : "rate"}>
                      {bon ? "✓" : "✗"} {ISSUES[f]} ({Math.round(h.p_finale![f] * 100)} %)
                    </span>
                  ) : (
                    "—"
                  )}
                </td>
                <td>{h.p_finale && h.resultat !== undefined ? `${Math.round(h.p_finale[h.resultat] * 100)} %` : "—"}</td>
                <td>
                  {pronos.length
                    ? pronos.map((p, i) => (
                        <span key={i} className={p.issue === h.resultat ? "bon" : "rate"}>
                          {p.nom} {ISSUES[p.issue]} {p.issue === h.resultat ? "✓" : "✗"}{" "}
                        </span>
                      ))
                    : "—"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
