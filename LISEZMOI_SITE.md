# PronoSur IA : bot + site

## Lancer
Double-clique sur **`PronoSur.command`** : il lance le bot ET le site dans une seule fenêtre,
et ouvre le site dans ton navigateur (http://localhost:8777). Ctrl+C pour tout arrêter.
(Les anciens `demarrer_bot.command` et `lancer_site.command` ne sont plus nécessaires.)

## Ce que le bot analyse
- Championnats : Angleterre, Espagne, Italie, Allemagne, France, Turquie, Portugal, Pays-Bas, Belgique,
  Arabie saoudite, MLS (États-Unis), Brésil.
- Leurs coupes nationales : seulement les matchs avec au moins une équipe de 1re ou 2e division du pays.
- Coupes d'Europe (Ligue des champions, Europa League, Conférence) et matchs des sélections.
- Calendrier : football-data.co.uk + ESPN (8 jours à l'avance). Cotes : football-data, ou ESPN (DraftKings) pour les coupes.
- Entre championnats différents, le niveau de chaque championnat est estimé grossièrement : probabilités moins fiables.
- Les 2es divisions (Championship, Liga 2, Serie B, 2. Bundesliga, Ligue 2) servent seulement à connaître la force
  des équipes en coupe : leurs matchs de championnat ne sont pas affichés.
- Telegram : seulement les ligues de `ligues_publiees` dans `config.json` (Ligue 1).

## Onglets du site
Matchs à venir (avec favori, les deux équipes marquent, buts, mi-temps, premier but, tirs),
Pronos (pronostics publiés sur Internet, classés), Historique, Statistiques.

## Tester les sources
Double-clique sur `tester_sources.command` : le résultat est écrit dans `test_sources.txt`.

## Modifier le site (facultatif)
Il faut Node.js (https://nodejs.org), puis : `cd ~/Documents/bot-pronos/site && npm install && npm run build`

Aucun pari n'est sûr.
