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
