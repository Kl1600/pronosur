// Format des données produites par le bot Python (etat.json), telles que renvoyées par serveur_site.py.

export type Proba = [number, number, number]; // [1, N, 2]

export interface PronoHumain {
  issue: 0 | 1 | 2;
  confiance: number;
  nom: string;
}

export interface AnalyseIA {
  resume?: string;
  ajustement?: number[];
  consensus?: number | null;
  nb_pronostiqueurs?: number | null;
}

export interface Match {
  cle: string;
  id: number;
  ligue: string;
  dom: string;
  ext: string;
  coup_envoi: string; // "AAAA-MM-JJ HH:MM", heure de Paris
  p_modele?: Proba | null;
  p_marche?: Proba | null;
  p_finale?: Proba | null;
  buts_attendus?: [number, number] | null;
  tirs_attendus?: [number, number] | null;
  cotes?: Proba | null;
  humains_detail?: Record<string, PronoHumain>;
  ia?: AnalyseIA | null;
  presse?: number | null;
  resultat?: 0 | 1 | 2;
  regle_le?: string;
  hors_modele?: boolean; // pas de probabilités (équipes absentes des données)
  inter_ligues?: boolean; // équipes de championnats différents : estimation approximative
  neutre?: boolean;
}

export interface Poids {
  marche: number;
  humain: number;
  ia: number;
  presse?: number;
}

export interface DemandeSite {
  action: "prono" | "annuler";
  id: number;
  issue?: 0 | 1 | 2;
  confiance?: number;
  nom: string;
  quand: string;
}

export interface Etat {
  a_venir: Match[];
  historique: Match[];
  poids: Poids;
  derniere_maj: string | null;
  bot_actif: boolean;
  etat_modifie_il_y_a_s: number | null;
  seuil_value: number;
  ligues: string[];
  en_attente_site: DemandeSite[];
  autres_matchs: Match[];
  competitions?: Competition[];
}

export interface Competition {
  nom: string;
  type: "ligue" | "coupe" | "europe" | "inter";
  jours: number | null;
  ok: boolean;
  non_disponible?: boolean;
}

export interface ArticleProno {
  titre: string;
  source: string;
  lien: string;
  date: string;
  langue: string;
  choix: 0 | 1 | 2 | null;
  marche: "1N2" | "buts" | null;
  libelle: string;
}

export interface Article {
  titre: string;
  source: string;
  lien: string;
  date: string;
}

export interface VeilleMatch {
  pronos: ArticleProno[];
  compos: Article[];
  maj: string;
  coup_envoi: string;
  dom: string;
  ext: string;
  ligue?: string;
  resultat?: number;
}

export interface Veille {
  matchs: Record<string, VeilleMatch>;
  maj: string | null;
  statut: string;
  fiabilite: Record<string, { n: number; ok: number }>;
  sources_calendrier?: Record<string, string>;
  sources_actu?: Record<string, string>;
}
