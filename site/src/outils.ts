import type { ArticleProno, Match, Proba, Veille } from "./types";

export const ISSUES = ["1", "N", "2"] as const;

export const pct = (x: number) => `${Math.round(x * 100)} %`;

export const favori = (p: Proba) => p.indexOf(Math.max(...p)) as 0 | 1 | 2;

export function libelleIssue(i: number, m: Pick<Match, "dom" | "ext">) {
  return i === 0 ? `Victoire ${m.dom}` : i === 1 ? "Match nul" : `Victoire ${m.ext}`;
}

const JOURS = ["dimanche", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi"];
const MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"];

export function versDate(coupEnvoi: string) {
  return new Date(coupEnvoi.replace(" ", "T"));
}

export function jourLong(coupEnvoi: string) {
  const d = versDate(coupEnvoi);
  return `${JOURS[d.getDay()]} ${d.getDate()} ${MOIS[d.getMonth()]}`;
}

export const heure = (coupEnvoi: string) => coupEnvoi.slice(11, 16);
export const dateCourte = (coupEnvoi: string) => `${coupEnvoi.slice(8, 10)}/${coupEnvoi.slice(5, 7)}`;

/** Écart entre l'estimation et la cote : p × cote − 1 (même calcul que le bot). */
export function meilleurEcart(m: Match) {
  if (!m.p_finale || !m.cotes) return null;
  const ev = [0, 1, 2].map((i) => m.p_finale![i] * m.cotes![i] - 1);
  const i = ev.indexOf(Math.max(...ev));
  return { issue: i, ecart: ev[i], cote: m.cotes[i], coteJuste: 1 / m.p_finale[i] };
}

export interface Score {
  n: number;
  reussite: number;
  logloss: number;
}

/** Réussite (favori = résultat) et log-loss d'une source de probabilités sur l'historique. */
export function score(hist: Match[], cle: "p_finale" | "p_modele" | "p_marche"): Score | null {
  const hs = hist.filter((h) => h[cle] && h.resultat !== undefined);
  if (!hs.length) return null;
  let ok = 0;
  let ll = 0;
  for (const h of hs) {
    const p = h[cle]!;
    if (favori(p) === h.resultat) ok++;
    ll += -Math.log(Math.max(p[h.resultat!], 1e-6));
  }
  return { n: hs.length, reussite: ok / hs.length, logloss: ll / hs.length };
}

export const MIN_FIABILITE = 10; // nombre de pronos notés avant d'afficher la fiabilité d'une source

export function fiabiliteSource(v: Veille | null, source: string) {
  const f = v?.fiabilite?.[source];
  return f && f.n >= MIN_FIABILITE ? { taux: f.ok / f.n, n: f.n } : null;
}

export interface PronoClasse {
  type: "article" | "ami";
  titre: string;
  source: string;
  lien?: string;
  date?: string;
  choix: number | null;
  libelle: string;
  proba: number | null; // probabilité que notre estimation donne à ce résultat
  fiab: { taux: number; n: number } | null;
}

/**
 * Classe les pronos d'un match du plus probable au moins probable :
 * 1) pronos avec un résultat 1/N/2 lisible, triés par la probabilité que notre estimation donne à ce résultat
 *    (à défaut d'estimation, par la fiabilité mesurée de la source) ;
 * 2) puis les articles sans résultat lisible dans le titre, du plus récent au plus ancien.
 */
export function classerPronos(m: Pick<Match, "dom" | "ext" | "p_finale" | "humains_detail">, articles: ArticleProno[], v: Veille | null): PronoClasse[] {
  const noms = (i: number) => libelleIssue(i, m);
  const liste: PronoClasse[] = articles.map((a) => ({
    type: "article",
    titre: a.titre,
    source: a.source,
    lien: a.lien,
    date: a.date,
    choix: a.choix,
    libelle: a.libelle,
    proba: a.choix !== null && m.p_finale ? m.p_finale[a.choix] : null,
    fiab: fiabiliteSource(v, a.source),
  }));
  for (const h of Object.values(m.humains_detail || {})) {
    liste.push({
      type: "ami",
      titre: `${h.nom || "Un ami"} : ${noms(h.issue)} (confiance ${h.confiance}/5)`,
      source: "Vos pronos",
      choix: h.issue,
      libelle: noms(h.issue),
      proba: m.p_finale ? m.p_finale[h.issue] : null,
      fiab: null,
    });
  }
  const cle = (p: PronoClasse) => (p.choix === null ? -1 : p.proba ?? p.fiab?.taux ?? 0.33);
  return liste.sort((a, b) => cle(b) - cle(a) || (b.date || "").localeCompare(a.date || ""));
}

export const normaliser = (s: string) =>
  s
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
