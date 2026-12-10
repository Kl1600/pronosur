# Contexte du projet : bot de pronostics foot « PronoSur IA »

> Document à donner à une nouvelle session Claude pour reprendre le projet.
> Dernière mise à jour : 1er décembre 2026.

---

## 1. L'utilisateur et l'objectif

- Utilisateur francophone, sur **Mac (Apple Silicon)**, débutant en code. Il préfère des **étapes simples et des fichiers à double-cliquer** (`.command`) plutôt que des commandes à taper.
- Objectif : un bot de pronostics football qui combine un **modèle statistique**, les **cotes du marché**, l'**actualité foot** (presse, sites de pronos), une **IA** (Claude via API) et **ses propres pronos et ceux de ses amis**, puis publie les analyses dans un **canal Telegram**.
- Il espérait au départ 70-80 % de réussite. On lui a expliqué, chiffres à l'appui, que le plafond réaliste sur le 1/N/2 est d'environ **50-55 %** et qu'aucun service vérifiable ne fait mieux sur la durée. Le bot est donc en **mode « analyse »** : il publie des probabilités, sans promesse de gain.
- Ligne à garder : rester honnête (« aucun pari n'est sûr »), déconseiller de miser de l'argent sur ces pronos tant qu'aucun avantage réel n'est prouvé, et ne jamais présenter un prono comme « sûr ».

## 2. Telegram

- Bot : **@pronosuria_bot**, nom affiché « PronoSur IA », créé via BotFather.
- Canal : **« PronoSur »** (privé). Le bot y est administrateur et y publie. L'ID du canal est dans `canal.txt`.
- L'utilisateur est enregistré comme **administrateur du bot** (premier `/start` en privé). Son ID est dans `etat.json` → `admins`.
- ⚠️ Le premier token avait été collé dans le chat. On lui a demandé de faire `/revoke` et de mettre le nouveau dans `token.txt`. **Claude ne doit jamais saisir ni afficher le token ou la clé API** : c'est l'utilisateur qui les colle lui-même dans les fichiers.

## 3. Emplacement et fichiers

Dossier : **`~/Documents/bot-pronos/`** (connecté à Claude via le pont desktop ; le shell distant le voit sous `$HOME/mnt/Documents/bot-pronos`).

### Bot en production
| Fichier | Rôle |
|---|---|
| `bot.py` | Programme principal (boucle, Telegram, publication, commandes, IA) |
| `moteur.py` | Données, modèle Dixon-Coles, combinaison des signaux, apprentissage des poids |
| `actu.py` | Actualité via flux RSS (Google Actualités + flux directs) |
| `prono_texte.py` | Comprend les pronos écrits en français libre |
| `config.json` | Réglages (voir §6) |
| `token.txt` | Token du bot Telegram (secret) |
| `canal.txt` | ID du canal Telegram |
| `cle_ia.txt` | Clé API Anthropic (secret). **Pas encore renseignée** : elle contient encore le texte `COLLE_TA_CLE...`, donc la partie IA est désactivée |
| `etat.json` | Mémoire du bot : matchs, pronos, historique, poids, admins… (voir §7) |
| `bot.log` | Journal |
| `venv/` | Environnement Python avec numpy, scipy et pandas |
| `data/` | CSV football-data.co.uk (`F1_1819.csv` … `F1_2627.csv`, autres ligues, `fixtures.csv`) |

### Lanceurs (double-clic)
- `installer.command` : crée `venv` et installe numpy, scipy et pandas (**déjà fait**).
- `demarrer_bot.command` : lance `caffeinate -i ./venv/bin/python bot.py` (la fenêtre doit rester ouverte, le Mac ne dort pas).
- `tester_actu.command` : teste les sources d'actu (exemple PSG – Monaco).
- `lancer.command` + `test_bot.py` : test d'envoi Telegram (historique).
- `telecharger*.command` : téléchargements de données (historique).

### Recherche / backtests (pas utilisés par le bot)
`modele.py` (Dixon-Coles v1, buts), `modele_tirs.py` (v2, buts + tirs cadrés), `evaluer.py`, `comparer.py`, `test_multi_ligues.py`, `backtest.csv`, `backtest_v2_tirs.csv`.

### Environnement
- Le Python du Mac est le **Python 3.9 d'Xcode**. Le code doit rester compatible 3.9 : pas d'opérateur `|` entre dictionnaires, pas de `match`, pas de types `X | None`.
- **Limites réseau de Claude** : le conteneur cloud et la VM `device_bash` **ne peuvent pas joindre** football-data.co.uk, Understat, Telegram ni Google News. Tout ce qui touche au réseau doit tourner **sur le Mac** : Claude écrit un script et un `.command`, l'utilisateur double-clique, puis Claude récupère les fichiers avec `device_stage_files` pour les analyser dans le conteneur.
- Le navigateur intégré (Claude_Browser) a aussi été utilisé ponctuellement pour inspecter des sites.

## 4. Données

- **football-data.co.uk** : `https://www.football-data.co.uk/mmz4281/{saison}/{code}.csv` (saison au format `2627`), avec résultats, tirs (HS/AS), tirs cadrés (HST/AST) et cotes (B365, Avg, Max, Pinnacle PSH/PSCH selon les saisons). Pinnacle est absent de la saison 2026-27.
- **Calendrier à venir + cotes** : `https://www.football-data.co.uk/fixtures.csv`. Il ne se remplit qu'en milieu de semaine pour la journée suivante. L'heure est **anglaise** : elle est convertie en heure de Paris dans `moteur.charger_fixtures`.
- Ligues téléchargées : F1 (Ligue 1, en production), et pour les tests F2, E1, I2, D2, SP2, N1, P1, B1 (2018-2027).
- **Understat (xG)** : le site affichait « We will come back soon » le 30/11/2026. On s'est rabattu sur les tirs cadrés. Le script `telecharger_xg.py` est prêt (deux méthodes : `getLeagueData` et `datesData`) pour un nouvel essai.

## 5. Le modèle et les résultats des tests (importants)

**Modèle** : Dixon-Coles (Poisson amélioré). Il estime les forces d'attaque et de défense par équipe et l'avantage du terrain, avec ρ fixé à -0,08. Les matchs sont pondérés dans le temps (demi-vie de 365 jours, fenêtre de 4 ans). La v2 s'entraîne sur des « buts ajustés » = 0,5 × buts + 0,5 × k × tirs cadrés. Le backtest est walk-forward : le modèle est réentraîné chaque semaine sur le passé seulement.

**Ligue 1 (2021 → nov. 2026, environ 1 500-1 800 matchs)** :
| | Réussite 1/N/2 | Log-loss |
|---|---|---|
| Toujours domicile | 43,6 % | — |
| v1 (buts) | 51,7 % | 1,0039 |
| v2 (buts + tirs cadrés) | 51,5 % | 1,0028 |
| Pinnacle clôture | 52,7 % | 0,9829 |
| Saison 2026-27 (107 matchs) | modèle 56,1 % / marché 55,1 % | |

- Paris « value » : **ROI de -7 % à -10 %**, avec une cote obtenue moins bonne que la cote de clôture (CLV de -3 à -4 %). Les « value » trouvées sont surtout des outsiders surestimés.
- Mélanger le modèle aux cotes d'ouverture de Pinnacle **dégrade** le log-loss : le modèle n'apporte pas d'information que le marché n'a pas déjà.

**8 autres ligues (environ 13 000 matchs)** : le modèle est moins bon que Pinnacle **partout**, avec une CLV négative partout (-2,5 à -8 %) et des ROI de -0,7 % à -28 %.

**Conclusion à retenir** : un modèle fondé seulement sur les résultats, les tirs et les cotes publiques ne bat pas le marché. Les seules pistes crédibles sont l'**information rapide** (compos officielles avant que les cotes bougent) ou un **usage en outil d'analyse**. C'est pour ça que, dans le bot, le poids initial du marché est élevé (0,8).

## 6. Fonctionnement du bot (`bot.py`)

**Boucle principale** : long polling Telegram `getUpdates` (timeout de 25 s), puis :
- toutes les `maj_toutes_les_minutes` (60) : `maj_complete()` télécharge la saison en cours et `fixtures.csv`, **réentraîne** le modèle s'il y a de nouveaux résultats, **règle** les matchs terminés (résultat et score final passent dans `historique`), recharge les matchs à venir (probas du modèle, du marché et cotes moyennes), associe les pronos en attente, supprime les matchs vieux de plus de 10 jours, puis **réapprend les poids** ;
- à partir de `heure_publication` (11:00) : `publier_jour()` publie dans le canal les matchs du jour pas encore commencés et pas encore publiés. Il récupère d'abord l'actu, puis l'analyse IA si une clé est présente ;
- à partir de `heure_bilan` (09:30) : `bilan_veille()` publie le bilan des matchs publiés et réglés, avec les stats ;
- `maj_avant_match()` : `minutes_avant_match_ia` (60) avant chaque match publié, si une clé IA est présente, il relance l'actu et l'IA (compos officielles) et publie une mise à jour si l'estimation bouge d'au moins 3 points.

**Combinaison** (`moteur.combiner`) :
1. base = (1 − w_marché) × p_modèle + w_marché × p_marché
2. \+ ajustement IA (en points de %, entre -8 et 8, somme nulle) × poids_ia
3. mélange vers l'issue majoritaire des pronostiqueurs (presse ou sites) avec le poids `presse`
4. mélange vers vos pronos avec la force = poids_humain × min(Σ(confiance × nb_avis) / 5, 1)

**Apprentissage** (`moteur.apprendre_poids`) : à partir de 20 matchs réglés, une descente coordonnée (3 passes) minimise le log-loss sur l'historique. Le poids humain n'est appris qu'avec au moins 15 matchs avec pronos humains, et de même pour l'IA et la presse. Testé : un signal aléatoire reçoit un poids de 0, un signal fiable gagne du poids.
Poids par défaut : `{"marche": 0.8, "humain": 0.15, "ia": 0.5, "presse": 0.05}`.

**IA** (`analyse_ia`) : API Anthropic Messages (`x-api-key`, `anthropic-version: 2023-06-01`), modèle défini dans `config.json` (`claude-sonnet-5-5`), outil `web_search_20250305` (3 recherches max), gestion de `pause_turn`. Le prompt contient les titres d'actu récupérés. L'IA renvoie un JSON `{resume, ajustement[3], consensus_pronostiqueurs, nb_pronostiqueurs}`. **Jamais testée en réel** (pas de clé).

**Actualité** (`actu.py`) : pour chaque équipe, Google Actualités RSS (`news.google.com/rss/search?q="<équipe>" football when:3d&hl=fr&gl=FR&ceid=FR:fr`) plus les flux directs L'Équipe, RMC Sport, Foot Mercato et Le Parisien Sport (Maxifoot et So Foot retirés : erreur HTTP). Les articles de pronostics viennent d'une recherche « pronostic A B », en ne gardant que ceux qui citent **les deux** équipes. Les titres sont filtrés par mots-clés et alias (`ALIAS`), avec un cache d'une heure. Testé en réel sur le Mac : fonctionne.

**Message publié** : 📊 modèle (+ buts attendus), 🏦 marché, 🧠 vos pronos, 📰 actu (2 titres par équipe), 🗞️ nombre d'articles de pronos, 🗳️ avis des pronostiqueurs (si IA), 🤖 résumé de l'IA, ➡️ estimation finale, 💡 value si l'écart avec la **cote moyenne** dépasse `seuil_value` (5 %), et le pied de message « Aucun pari n'est sûr ».

## 7. Commandes Telegram (en **privé** au bot, admin ou membres seulement)

- `/start` : le premier utilisateur devient admin ; ensuite, affiche l'aide.
- `/prono <texte libre>` : par exemple « je pense avec deux amis que le PSG gagne 2-0 avec Dembélé buteur ». `prono_texte.py` en extrait l'équipe (avec surnoms : PSG, OM, OL, ASSE, LOSC…), le sens (gagne, perd ou nul), le score, le buteur, la confiance (« sûr » = 5, « peut-être » = 2, 3 par défaut, ou « confiance N ») et le nombre d'avis (« deux amis » = 3, « on est 3 »). Si le match n'est pas encore au calendrier, le prono part dans `en_attente` et sera associé automatiquement, avec un message à l'utilisateur.
- `/prono 12 1 4` : forme courte (match n°12, issue 1/N/2, confiance 4).
- `/annuler N°`, `/mespronos`, `/matchs`, `/match N°`, `/actu N°`, `/sources`, `/stats` (réussite et log-loss du modèle, du marché et de l'estimation finale, réussite de vos pronos et des pronostiqueurs, scores exacts, poids appris), `/maj`, `/publier`, `/autoriser ID` (admin), `/id`.

**`etat.json`** : `ids` (clé match → numéro), `next_id`, `a_venir`, `historique`, `admins`, `membres`, `poids`, `offset`, `n_resultats`, `publie`, `maj_ia`, `bilans`, `en_attente`, `derniere_maj`.
Clé d'un match : `"F1|AAAA-MM-JJ|Domicile|Exterieur"` (noms football-data, par exemple « Paris SG », « St Etienne »).

## 8. État au 1er décembre 2026, 12h40

- Installation faite, bot démarré le 30/11. Dernière mise à jour des données dans `etat.json` : **30/11 à 17h30**. Le bot ne tourne probablement plus (Mac éteint, en veille ou fenêtre fermée) : à relancer avec `demarrer_bot.command`.
- 0 match à venir : le calendrier de la prochaine journée n'était pas encore publié par football-data. 9 matchs (le week-end du 27-29/11) sont réglés dans l'historique. Aucun prono en attente.
- ⚠️ Il faut **relancer le bot** pour que la version avec `/prono` en texte libre soit active (fichiers déjà copiés sur le Mac).
- Clé IA non fournie : la partie IA est inactive.
- `config.json` : `ligues: ["F1"]`, publication à 11:00, bilan à 09:30, mise à jour toutes les 60 min.

## 9. Problèmes connus / à faire

1. **`socket.timeout` dans `bot.log`** : `tg()` n'intercepte que `HTTPError`. Un timeout réseau remonte jusqu'à la boucle principale (capturé, journalisé, puis pause de 30 s). À corriger : intercepter `socket.timeout` et `URLError` dans `tg()` et renvoyer `{"ok": False}`.
2. **Bot dépendant du Mac allumé** avec une fenêtre ouverte. Piste : un LaunchAgent pour le démarrage automatique. Attention, macOS protège `~/Documents` pour les processus lancés par launchd : il faudrait alors déplacer le bot hors de Documents, par exemple dans `~/pronosuria-bot`. Autre piste : un petit serveur.
3. Le buteur est enregistré mais **non vérifié** (pas de buteurs dans football-data). Il faudrait une autre source.
4. Ajouter d'autres ligues : modifier `config.json` → `ligues` (codes football-data, par exemple F2, E0, SP1, I1, D1), puis vérifier `SURNOMS` et `ALIAS` pour les nouvelles équipes.
5. Réessayer Understat (xG) quand le site sera de retour.
6. Tester la partie IA dès que l'utilisateur aura mis une clé dans `cle_ia.txt` (vérifier le nom du modèle et la version de l'outil web search dans la doc Anthropic).
7. Un seul processus du bot à la fois : deux instances se gênent sur `getUpdates`.

## 10. Règles pour la prochaine session Claude

- Parler en **français**, simplement, avec des étapes numérotées et des fichiers `.command` à double-cliquer.
- Ne jamais taper, demander ni réafficher le token Telegram ou la clé API. L'utilisateur les colle lui-même dans `token.txt` et `cle_ia.txt`.
- Rester honnête sur les performances : pas de promesse de gains, rappeler que les tests montrent que le marché est plus précis que le modèle.
- Après chaque modification du code : copier les fichiers dans `~/Documents/bot-pronos/` (avec `device_commit_files`), faire `chmod +x` sur les nouveaux `.command`, puis demander à l'utilisateur de **redémarrer** le bot (Ctrl+C, puis `demarrer_bot.command`).
- Tester les changements en simulation dans le conteneur (copie des CSV, `moteur.maj_donnees` et `bot.envoyer` remplacés par des simulations) avant de les livrer.
