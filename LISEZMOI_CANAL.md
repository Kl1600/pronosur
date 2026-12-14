# Bot du canal @rlpronoofficiel

C'est ton bot prono, converti en bot simple de gestion du canal. Il n'a besoin que de Python 3
(aucune bibliothèque à installer).

## Mise en route (5 minutes)

1. **Copie** `bot_canal.py` et `BotCanal.command` dans ton dossier `bot-pronos`
   (c'est déjà fait si tu lis ce fichier sur ton Mac). Le bot lit le token dans `token.txt`,
   le même fichier que l'ancien bot prono. S'il n'existe plus, crée `token.txt` dans ce dossier
   et colles-y le token donné par @BotFather (déjà protégé par `.gitignore`).
   Le token n'est écrit nulle part dans le code.
   (Autre option : variable d'environnement `TELEGRAM_TOKEN`.)
2. **Ajoute le bot comme administrateur du canal** : Telegram → canal @rlpronoofficiel →
   Gérer le canal → Administrateurs → Ajouter un administrateur → cherche ton bot →
   coche **Publier des messages**, **Modifier les messages des autres** et **Supprimer les messages des autres**.
3. **Lance** `BotCanal.command` (double-clic). Il arrête l'ancien `bot.py` s'il tourne,
   car deux programmes ne peuvent pas utiliser le même bot en même temps.
4. Dans Telegram, écris **/start** au bot en privé, puis **/verifier** : tu dois voir trois ✅.

Le canal par défaut est `@rlpronoofficiel`. Pour en changer : fichier `canal_public.txt` ou variable `TELEGRAM_CANAL` (l'ancien `canal.txt` n'est pas utilisé).
Seuls les administrateurs du canal peuvent piloter le bot.

## Utilisation (en message privé au bot)

| Tu envoies | Le bot fait |
|---|---|
| n'importe quel message, photo, vidéo | aperçu + bouton **Publier** |
| `/prono PSG - OM \| Victoire PSG \| 1.85 \| 4` | fiche prono (match, pari, cote, confiance ⭐) |
| `/programmer 18:30 texte` ou `/programmer 14/12 18:30 /prono …` | publie à l'heure voulue |
| `/gagne 123` `/perdu 123` `/rembourse 123` | ajoute ✅ / ❌ / ↩️ sous le prono n° 123 |
| `/bilan` ou `/bilan 7` | aperçu du bilan (réussite, bénéfice en unités) à publier |
| `/derniers` | derniers messages publiés avec leur N° |
| `/modifier 123 texte`, `/supprimer 123`, `/epingler 123` | gère les messages du canal |

Rien n'est publié sans que tu appuies sur **✅ Publier** (sauf les publications programmées).

## Pronos du jour : suivi automatique et annonces (/pronoajd)

Vous publiez vos pronos vous-mêmes, comme vous voulez. Ensuite, en privé au bot :

1. `/pronoajd` ouvre le **panneau des pronos d'aujourd'hui** (le même pour les deux associés).
2. **➕ Ajouter**, puis envoie un prono par ligne : `PSG - OM | Victoire PSG | 1.85` (cote facultative).
   On peut aussi taper directement `/pronoajd PSG - OM | Victoire PSG`.
3. Le bot retrouve chaque match sur ESPN (gratuit, sans clé) et affiche ce qu'il a compris
   (« compris : victoire Paris Saint-Germain »).
4. Il vérifie les matchs toutes les 90 secondes. Quand un match est terminé, il publie une annonce dans le canal,
   avec un texte différent à chaque fois (« 💥 BOOM ! … un de bon pour le moment, on continue la soirée
   pour les suivants 🔥 », « 😤 Malheureusement celui-ci n'est pas passé, mais c'est pas fini… »).
   L'annonce est accompagnée d'une **carte du score** (image : compétition, logos, score final, le pari,
   GAGNÉ / PERDU). Après le dernier prono de la soirée : le bilan de la soirée.
5. Boutons ✅ ❌ ↩️ 🗑 sur chaque ligne : pour un pari que le bot ne comprend pas (score exact, combiné de
   plusieurs matchs…) ou pour corriger. L'annonce part aussi dans ce cas.

Paris compris : victoire, nul, double chance (« PSG ou nul », « 1N »), plus / moins de N,5 buts (match ou
équipe), les deux équipes marquent (oui / non), « PSG marque », écart (« PSG -1.5 »), buteur (« Mbappé buteur »),
et les combinés d'un même match avec « et ». Les paris se jugent sur 90 minutes.

`/auto off` coupe les annonces dans le canal (le suivi continue dans le panneau), `/auto on` les remet.
Pour changer les textes : crée `messages_canal.json` à côté de `bot_canal.py` avec une ou plusieurs de ces
clés (listes de textes ; `{match}`, `{pari}`, `{cote}` sont remplacés) : `gagne_suite`, `gagne_fin`,
`perdu_suite`, `perdu_fin`, `rembourse`.
