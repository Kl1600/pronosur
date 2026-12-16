// Sélection de pronos à publier sur Telegram : on coche les pronos (bouton « + » sur chaque prono),
// on appuie sur « Valider la sélection », on corrige si besoin, puis le bot du canal la publie,
// suit les matchs et annonce chaque résultat puis le bilan de la sélection.
(function () {
  const CLE = "avisfoot_selection";
  let items = new Map();
  try { items = new Map(JSON.parse(localStorage.getItem(CLE) || "[]")); } catch (e) { /* vide */ }
  // pronos déjà publiés : ils restent cochés (vert), chez les deux associés
  let envoyes = new Set();
  try { envoyes = new Set(JSON.parse(localStorage.getItem("avisfoot_envoyes") || "[]")); } catch (e) { /* vide */ }
  const chargerEnvoyes = () => fetch("/api/selections", { credentials: "same-origin", cache: "no-store" })
    .then((r) => (r.ok ? r.json() : null)).then((j) => {
      if (!j || !j.envoyes) return;
      envoyes = new Set(j.envoyes);
      try { localStorage.setItem("avisfoot_envoyes", JSON.stringify(j.envoyes)); } catch (e) { /* plein */ }
      prevenir();
    }).catch(() => {});
  const sauver = () => { try { localStorage.setItem(CLE, JSON.stringify([...items])); } catch (e) { /* plein */ } };
  const prevenir = () => { dispatchEvent(new Event("af-sel")); barre(); };

  window.AFsel = {
    a: (k) => items.has(k),
    envoye: (k) => envoyes.has(k),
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
      el("button", { class: "afsel-ok", onclick: fenetre }, "Valider"),
    );
  }

  // ---- fenêtre de validation : le message qui partira sur Telegram, modifiable, puis « Valider »
  function texteMessage() {
    const l = ["⚽🔥 LES PRONOS DU JOUR 🔥⚽", ""];
    for (const x of items.values()) {
      const h = x.coup_envoi ? ` · ${x.coup_envoi.slice(11, 16)}` : "";
      l.push(`🎯 ${x.match}${h}`, `➡️ ${x.pari}${x.cote ? ` · cote ${Number(x.cote).toFixed(2)}` : ""}`, "");
    }
    l.push("On revient après les matchs avec les résultats ✅❌");
    return l.join("\n");
  }

  function fenetre() {
    const fond = el("div", { class: "afsel-fond", onclick: (e) => { if (e.target === fond) fond.remove(); } });
    const zone = el("textarea", { class: "afsel-texte", rows: "14", "aria-label": "Message à publier", maxlength: "3500" });
    zone.value = texteMessage();
    const erreur = el("p", { class: "afsel-erreur" });
    const valider = el("button", { class: "afsel-ok", onclick: async () => {
      erreur.textContent = "";
      const texte = zone.value.trim();
      if (!texte) { erreur.textContent = "Le message est vide."; return; }
      valider.disabled = true; valider.textContent = "Envoi…";
      try {
        const r = await fetch("/api/selection", { method: "POST", credentials: "same-origin",
          headers: { "Content-Type": "application/json" }, body: JSON.stringify({ texte, pronos: [...items.values()] }) });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.erreur || `erreur ${r.status}`);
        fond.remove();
        for (const k of items.keys()) envoyes.add(k);
        try { localStorage.setItem("avisfoot_envoyes", JSON.stringify([...envoyes])); } catch (e) { /* plein */ }
        window.AFsel.vider();
        message("✅ Envoyé : le bot publie le message sur Telegram dans quelques secondes.");
      } catch (e) {
        erreur.textContent = `Envoi impossible : ${e.message}`;
        valider.disabled = false; valider.textContent = "Valider";
      }
    } }, "Valider");
    const boite = el("div", { class: "afsel-boite", role: "dialog", "aria-modal": "true", "aria-label": "Message à publier" },
      el("h2", {}, "Message à publier"),
      el("p", { class: "afsel-aide" }, "Modifie le texte si tu veux, puis valide."),
      zone, erreur,
      el("div", { class: "afsel-actions" }, el("button", { class: "afsel-lien", onclick: () => fond.remove() }, "Annuler"), valider));
    fond.append(boite);
    document.body.append(fond);
    zone.focus();
  }

  function message(t) {
    const m = el("div", { class: "afsel-message", role: "status" }, t);
    document.body.append(m);
    setTimeout(() => m.remove(), 6000);
  }

  const go = () => { prevenir(); chargerEnvoyes(); setInterval(chargerEnvoyes, 60000); };
  document.readyState === "loading" ? addEventListener("DOMContentLoaded", go) : go();
})();
