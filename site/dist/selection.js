// Sélection de pronos à publier sur Telegram : on coche les pronos (bouton « + » sur chaque prono),
// on appuie sur « Valider la sélection », on corrige si besoin, puis le bot du canal la publie,
// suit les matchs et annonce chaque résultat puis le bilan de la sélection.
(function () {
  const CLE = "avisfoot_selection";
  let items = new Map();
  try { items = new Map(JSON.parse(localStorage.getItem(CLE) || "[]")); } catch (e) { /* vide */ }
  const sauver = () => { try { localStorage.setItem(CLE, JSON.stringify([...items])); } catch (e) { /* plein */ } };
  const prevenir = () => { dispatchEvent(new Event("af-sel")); barre(); };

  window.AFsel = {
    a: (k) => items.has(k),
    basculer(k, donnees) { items.has(k) ? items.delete(k) : items.set(k, donnees); sauver(); prevenir(); },
    vider() { items.clear(); sauver(); prevenir(); },
  };

  const el = (tag, attrs = {}, ...enfants) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) k.startsWith("on") ? n.addEventListener(k.slice(2), v) : n.setAttribute(k, v);
    for (const x of enfants) n.append(x);
    return n;
  };

  // ---- barre flottante
  let b = null;
  function barre() {
    if (!b) {
      b = el("div", { class: "afsel-barre", role: "region", "aria-label": "Sélection de pronos" });
      document.body.append(b);
    }
    b.replaceChildren();
    if (!items.size) { b.hidden = true; return; }
    b.hidden = false;
    b.append(
      el("span", {}, `📋 ${items.size} prono${items.size > 1 ? "s" : ""} sélectionné${items.size > 1 ? "s" : ""}`),
      el("button", { class: "afsel-lien", onclick: () => window.AFsel.vider() }, "Vider"),
      el("button", { class: "afsel-ok", onclick: fenetre }, "Valider la sélection"),
    );
  }

  // ---- fenêtre de validation : chaque prono est modifiable avant l'envoi
  function fenetre() {
    const fond = el("div", { class: "afsel-fond", onclick: (e) => { if (e.target === fond) fond.remove(); } });
    const titre = el("input", { class: "afsel-titre", placeholder: "LES PRONOS DU JOUR", maxlength: "80", "aria-label": "Titre du message" });
    const liste = el("div", { class: "afsel-liste" });
    const lignes = [];
    for (const [k, x] of items) {
      const match = el("input", { value: x.match, "aria-label": "Match", maxlength: "120" });
      const pari = el("input", { value: x.pari, "aria-label": "Pari", maxlength: "200" });
      const cote = el("input", { value: x.cote ? Number(x.cote).toFixed(2) : "", placeholder: "cote", inputmode: "decimal", "aria-label": "Cote", class: "afsel-cote" });
      const ligne = el("div", { class: "afsel-ligne" }, match, pari, cote);
      const suppr = el("button", { class: "afsel-suppr", title: "Retirer", "aria-label": "Retirer ce prono",
        onclick: () => { ligne.remove(); lignes.splice(lignes.findIndex((l) => l.k === k), 1); } }, "✕");
      ligne.append(suppr);
      lignes.push({ k, x, match, pari, cote });
      liste.append(ligne);
    }
    const erreur = el("p", { class: "afsel-erreur" });
    const envoyer = el("button", { class: "afsel-ok", onclick: async () => {
      erreur.textContent = "";
      const pronos = lignes.map((l) => ({ match: l.match.value.trim(), pari: l.pari.value.trim(), cote: l.cote.value.trim(),
        coup_envoi: l.x.coup_envoi, competition: l.x.competition })).filter((p) => p.match && p.pari);
      if (!pronos.length) { erreur.textContent = "La sélection est vide."; return; }
      envoyer.disabled = true; envoyer.textContent = "Envoi…";
      try {
        const r = await fetch("/api/selection", { method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ titre: titre.value.trim(), pronos }) });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.erreur || `erreur ${r.status}`);
        fond.remove();
        window.AFsel.vider();
        message(`✅ Sélection envoyée : le bot la publie sur Telegram dans quelques secondes (${pronos.length} prono${pronos.length > 1 ? "s" : ""}).`);
      } catch (e) {
        erreur.textContent = `Envoi impossible : ${e.message}`;
        envoyer.disabled = false; envoyer.textContent = "Publier sur Telegram";
      }
    } }, "Publier sur Telegram");
    const boite = el("div", { class: "afsel-boite", role: "dialog", "aria-modal": "true", "aria-label": "Valider la sélection" },
      el("h2", {}, "Valider la sélection"),
      el("p", { class: "afsel-aide" }, "Corrige les pronos si besoin (texte du pari, cote), puis publie. Le bot suivra chaque match, annoncera les résultats et le bilan quand tout sera fini."),
      el("label", {}, "Titre du message (facultatif)", titre),
      el("div", { class: "afsel-entete" }, el("span", {}, "Match"), el("span", {}, "Pari"), el("span", {}, "Cote")),
      liste, erreur,
      el("div", { class: "afsel-actions" }, el("button", { class: "afsel-lien", onclick: () => fond.remove() }, "Annuler"), envoyer));
    fond.append(boite);
    document.body.append(fond);
    titre.focus();
  }

  function message(t) {
    const m = el("div", { class: "afsel-message", role: "status" }, t);
    document.body.append(m);
    setTimeout(() => m.remove(), 6000);
  }

  const go = () => prevenir();
  document.readyState === "loading" ? addEventListener("DOMContentLoaded", go) : go();
})();
