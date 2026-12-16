// Mode live (TikTok…) : masque les cotes, les noms de bookmakers et le vocabulaire des paris,
// pour montrer le bot comme un outil d'analyse foot. Bouton en haut à droite ; reste activé au rechargement.
(function () {
  const CLE = "avisfoot_live";
  let actif = false;
  try { actif = localStorage.getItem(CLE) === "1"; } catch (e) { /* pas de stockage */ }

  // remplacements de mots (la casse de la 1re lettre est gardée)
  const REMPLACEMENTS = [
    [/\b(p)arier\b/gi, "$1ronostiquer"],
    [/\b(p)ari(?:ée?s?)(?![\wà-ÿ])/gi, (m, p) => (p === "P" ? "Choisi" : "choisi")],
    [/\b(p)aris(?=[\s-]*(?:audacieux|sûrs|sur|du jour|risqués|$|[\s.,:;!?)]))(?![\s-]+(?:Saint|SG|FC))/gi, "$1ronos"],
    [/\b(p)ari(?![\wà-ÿ'’-])/gi, "$1rono"],
    [/\b(b)ookmakers?\b/gi, "$1ase de données"],
    [/\b(c)otes?\b/gi, "$1hiffres"],
    [/\bBetclic\b/g, ""],
  ];
  const remplacer = (t) => REMPLACEMENTS.reduce((s, [re, par]) => s.replace(re, par), t);

  function traiter(racine) {
    const w = document.createTreeWalker(racine, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.parentElement && !n.parentElement.closest("script,style,textarea,input,.live-bouton")
        ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
    });
    const noeuds = [];
    while (w.nextNode()) noeuds.push(w.currentNode);
    for (const n of noeuds) {
      const v = remplacer(n.nodeValue);
      if (v !== n.nodeValue) n.nodeValue = v;
    }
  }

  let obs = null;
  function activer() {
    document.documentElement.classList.add("mode-live");
    traiter(document.body);
    obs = new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "characterData") {
          const v = remplacer(m.target.nodeValue);
          if (v !== m.target.nodeValue) m.target.nodeValue = v;
        } else {
          for (const n of m.addedNodes) n.nodeType === 3 ? traiter(n.parentNode || document.body) : n.nodeType === 1 && traiter(n);
        }
      }
    });
    obs.observe(document.body, { subtree: true, childList: true, characterData: true });
    titre.textContent = remplacer(titre.textContent);
  }

  const titre = document.querySelector("title") || document.createElement("title");
  const bouton = document.createElement("button");
  bouton.className = "live-bouton";
  bouton.type = "button";
  const majBouton = () => {
    bouton.textContent = actif ? "● LIVE" : "🎥 Mode live";
    bouton.title = actif ? "Quitter le mode live (la page se recharge)" : "Mode live : cache les cotes et le vocabulaire des paris";
    bouton.setAttribute("aria-pressed", String(actif));
    bouton.classList.toggle("on", actif);
  };
  bouton.addEventListener("click", () => {
    actif = !actif;
    try { localStorage.setItem(CLE, actif ? "1" : "0"); } catch (e) { /* pas de stockage */ }
    majBouton();
    if (actif) activer(); else location.reload(); // en quittant : on recharge pour retrouver tous les textes
  });

  const go = () => {
    majBouton();
    document.body.append(bouton);
    if (actif) activer();
  };
  document.readyState === "loading" ? addEventListener("DOMContentLoaded", go) : go();
})();
