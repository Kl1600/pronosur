import type { Etat, Veille } from "./types";

export async function chargerEtat(): Promise<Etat> {
  const r = await fetch("/api/etat", { cache: "no-store" });
  if (r.status === 401) window.location.href = "/connexion?suite=" + encodeURIComponent(location.pathname + location.hash);
  if (!r.ok) throw new Error(`Erreur ${r.status}`);
  return r.json();
}

async function envoyer(chemin: string, corps: unknown): Promise<string> {
  const r = await fetch(chemin, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(corps),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.erreur || `Erreur ${r.status}`);
  return j.message || "OK";
}

export const envoyerProno = (id: number, issue: number, confiance: number, nom: string) =>
  envoyer("/api/prono", { id, issue, confiance, nom });

export const annulerProno = (id: number, nom: string) => envoyer("/api/annuler", { id, nom });

export async function chargerVeille(): Promise<Veille> {
  const r = await fetch("/api/veille", { cache: "no-store" });
  if (!r.ok) throw new Error(`Erreur ${r.status}`);
  return r.json();
}
