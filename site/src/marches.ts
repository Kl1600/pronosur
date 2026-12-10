/**
 * Paris dérivés (deux équipes marquent, nombre de buts, mi-temps, premier but, tirs…).
 *
 * Méthode : on cherche les buts attendus (domicile, extérieur) dont la grille de scores
 * Dixon-Coles redonne l'estimation finale 1/N/2 (qui suit surtout les cotes du marché),
 * en restant proche du total de buts prévu par le modèle. Tous les paris sont ensuite
 * calculés à partir de cette même grille, donc ils sont cohérents entre eux.
 */
import type { Match } from "./types";

const RHO = -0.08;
const MAX = 10;
const PART_1RE_MT = 0.45; // environ 45 % des buts sont marqués en 1re mi-temps

function poisson(l: number): number[] {
  const out = [Math.exp(-l)];
  for (let k = 1; k <= MAX; k++) out.push((out[k - 1] * l) / k);
  return out;
}

export function grille(lh: number, la: number): number[][] {
  const ph = poisson(lh);
  const pa = poisson(la);
  const g = ph.map((x) => pa.map((y) => x * y));
  g[0][0] *= 1 - lh * la * RHO;
  g[0][1] *= 1 + lh * RHO;
  g[1][0] *= 1 + la * RHO;
  g[1][1] *= 1 - RHO;
  const tot = g.flat().reduce((a, b) => a + b, 0);
  return g.map((r) => r.map((x) => x / tot));
}

function unNdeux(g: number[][]): [number, number, number] {
  let h = 0, d = 0, a = 0;
  g.forEach((r, i) => r.forEach((x, j) => (i > j ? (h += x) : i === j ? (d += x) : (a += x))));
  return [h, d, a];
}

function calibrer(cible: number[], total: number): [number, number] {
  const cout = (lh: number, la: number) => {
    const q = unNdeux(grille(lh, la));
    return q.reduce((s, x, i) => s + (x - cible[i]) ** 2, 0) + 0.002 * (lh + la - total) ** 2;
  };
  let best: [number, number] = [1.4, 1.1];
  let bc = Infinity;
  for (let lh = 0.2; lh <= 4; lh += 0.1)
    for (let la = 0.2; la <= 4; la += 0.1) {
      const c = cout(lh, la);
      if (c < bc) [bc, best] = [c, [lh, la]];
    }
  const [h0, a0] = best;
  for (let lh = h0 - 0.1; lh <= h0 + 0.1; lh += 0.01)
    for (let la = a0 - 0.1; la <= a0 + 0.1; la += 0.01) {
      if (lh <= 0.05 || la <= 0.05) continue;
      const c = cout(lh, la);
      if (c < bc) [bc, best] = [c, [lh, la]];
    }
  return best;
}

/** P(total > n + 0,5) pour une loi de Poisson de moyenne l. */
function plusDe(l: number, n: number) {
  const p = poisson(l);
  return 1 - p.slice(0, n + 1).reduce((a, b) => a + b, 0);
}

/** P(Z > z) pour une loi normale centrée réduite (approximation d'Abramowitz-Stegun). */
function queueNormale(z: number) {
  const t = 1 / (1 + 0.2316419 * Math.abs(z));
  const d = 0.3989423 * Math.exp((-z * z) / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))));
  return z > 0 ? p : 1 - p;
}

/** Tirs : loi normale avec une dispersion plus forte qu'une loi de Poisson (variance = 2 × moyenne). */
const plusDeTirs = (moy: number, seuil: number) => queueNormale((seuil - moy) / Math.sqrt(2 * moy));

export interface Pari {
  groupe: string;
  libelle: string;
  p: number;
  suggerable?: boolean; // peut apparaître dans « Propositions du bot »
}

export interface Analyse {
  lh: number;
  la: number;
  paris: Pari[];
  scores: { score: string; p: number }[];
  tirs: { dom: number; ext: number; total: number } | null;
}

const cacheAnalyse = new Map<string, Analyse | null>();

export function analyser(m: Match): Analyse | null {
  if (!m.p_finale) return null;
  const k = `${m.cle}|${m.p_finale.join(",")}|${m.buts_attendus?.join(",")}|${m.tirs_attendus?.join(",")}`;
  if (cacheAnalyse.has(k)) return cacheAnalyse.get(k)!;

  const total = m.buts_attendus ? m.buts_attendus[0] + m.buts_attendus[1] : 2.7;
  const [lh, la] = calibrer(m.p_finale, total);
  const g = grille(lh, la);
  const [p1, pN, p2] = m.p_finale;
  const D = m.dom, E = m.ext;
  const paris: Pari[] = [];
  const ajout = (groupe: string, libelle: string, p: number, suggerable = true) => paris.push({ groupe, libelle, p, suggerable });

  // Résultat
  const fav = p1 >= p2 ? D : E;
  ajout("Résultat", `Victoire ${D}`, p1);
  ajout("Résultat", "Match nul", pN);
  ajout("Résultat", `Victoire ${E}`, p2);
  ajout("Favori", `${fav} ne perd pas (double chance)`, p1 >= p2 ? p1 + pN : p2 + pN);
  ajout("Favori", `Un des deux gagne (pas de nul)`, p1 + p2);
  ajout("Favori", `${p1 >= p2 ? E : D} ne perd pas (double chance)`, p1 >= p2 ? p2 + pN : p1 + pN);

  // Les deux équipes marquent
  let btts = 0;
  g.forEach((r, i) => r.forEach((x, j) => i > 0 && j > 0 && (btts += x)));
  ajout("Les deux équipes marquent", "Oui", btts);
  ajout("Les deux équipes marquent", "Non", 1 - btts);

  // Nombre de buts
  const parTotal = new Array(2 * MAX + 1).fill(0);
  g.forEach((r, i) => r.forEach((x, j) => (parTotal[i + j] += x)));
  for (const n of [1, 2, 3, 4]) {
    const plus = parTotal.slice(n + 1).reduce((a, b) => a + b, 0);
    ajout("Nombre de buts", `Plus de ${n},5 buts`, plus);
    ajout("Nombre de buts", `Moins de ${n},5 buts`, 1 - plus);
  }
  for (const [eq, l] of [[D, lh], [E, la]] as [string, number][]) {
    ajout("Buts par équipe", `${eq} marque au moins 1 but`, 1 - Math.exp(-l));
    ajout("Buts par équipe", `${eq} marque au moins 2 buts`, plusDe(l, 1));
  }

  // Mi-temps
  const t1 = (lh + la) * PART_1RE_MT, t2 = (lh + la) * (1 - PART_1RE_MT);
  ajout("Buts par mi-temps", "But(s) en 1re mi-temps", 1 - Math.exp(-t1));
  ajout("Buts par mi-temps", "Plus de 1,5 but en 1re mi-temps", plusDe(t1, 1));
  ajout("Buts par mi-temps", "But(s) en 2e mi-temps", 1 - Math.exp(-t2));
  ajout("Buts par mi-temps", "Plus de 1,5 but en 2e mi-temps", plusDe(t2, 1));
  const q1 = poisson(t1), q2 = poisson(t2);
  let m1 = 0, eg = 0;
  q1.forEach((x, i) => q2.forEach((y, j) => (i > j ? (m1 += x * y) : i === j ? (eg += x * y) : 0)));
  ajout("Buts par mi-temps", "Plus de buts en 1re mi-temps", m1, false);
  ajout("Buts par mi-temps", "Autant de buts dans les deux mi-temps", eg, false);
  ajout("Buts par mi-temps", "Plus de buts en 2e mi-temps", 1 - m1 - eg, false);

  // Premier but
  const p00 = g[0][0];
  ajout("Premier but", `${D} marque le premier`, ((1 - p00) * lh) / (lh + la));
  ajout("Premier but", `${E} marque le premier`, ((1 - p00) * la) / (lh + la));
  ajout("Premier but", "Aucun but", p00, false);

  // Tirs
  let tirs: Analyse["tirs"] = null;
  if (m.tirs_attendus) {
    const [sd, se] = m.tirs_attendus;
    tirs = { dom: sd, ext: se, total: sd + se };
    const base = Math.round(sd + se);
    for (const s of [base - 4, base, base + 4]) {
      const p = plusDeTirs(sd + se, s + 0.5);
      ajout("Tirs (approximatif)", `Plus de ${s},5 tirs dans le match`, p, false);
    }
    ajout("Tirs (approximatif)", `${sd >= se ? D : E} tire plus que ${sd >= se ? E : D}`, queueNormale(-Math.abs(sd - se) / Math.sqrt(2 * (sd + se))), false);
  }

  const scores = g
    .flatMap((r, i) => r.map((x, j) => ({ score: `${i}-${j}`, p: x })))
    .sort((a, b) => b.p - a.p)
    .slice(0, 5);

  const res = { lh, la, paris, scores, tirs };
  cacheAnalyse.set(k, res);
  return res;
}

/**
 * Résumé : pour chaque question clé, le côté le plus probable
 * (favori, les deux équipes marquent, plus/moins de 2,5 buts, premier but).
 */
export function resume(a: Analyse, m: Match): Pari[] {
  const trouver = (g: string, f: (p: Pari) => boolean) => a.paris.filter((p) => p.groupe === g && f(p));
  const max = (ps: Pari[]) => ps.reduce((x, y) => (y.p > x.p ? y : x));
  const [p1, , p2] = m.p_finale!;
  const fav = p1 >= p2 ? m.dom : m.ext;
  const out: Pari[] = [
    { groupe: "Favori", libelle: `Favori : ${fav}`, p: Math.max(p1, p2) },
    { ...max(trouver("Les deux équipes marquent", () => true)) },
    { ...max(trouver("Nombre de buts", (p) => p.libelle.includes("2,5"))) },
    { ...max(trouver("Premier but", (p) => !p.libelle.startsWith("Aucun"))) },
  ];
  out[1].libelle = `Les deux marquent : ${out[1].libelle.toLowerCase()}`;
  out[3].libelle = `1er but : ${out[3].libelle.replace(" marque le premier", "")}`;
  return out;
}
