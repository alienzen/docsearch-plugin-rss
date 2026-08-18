# docsearch-plugin-rss

Indexe des **flux RSS et Atom** dans DocSearch, livré comme module
complémentaire : son propre dépôt, sa propre image, sa propre unité
systemd. Voir
[HOWTO-creer-module-complementaire.md](../docsearch-infra/HOWTO-creer-module-complementaire.md)
pour le guide, celui-ci pour le code qui tourne.

Il complète les deux modules existants sur l'axe qui leur manquait :
[docsearch-plugin-annuaire](../docsearch-plugin-annuaire) pousse une
source unique, [docsearch-plugin-assistant](../docsearch-plugin-assistant)
n'en pousse aucune. Celui-ci en alimente **plusieurs**, avec **plusieurs
flux chacune**, depuis un seul conteneur.

## Ce qu'il montre

| | |
|---|---|
| **Plusieurs sources par module** | le manifeste en déclare autant qu'il veut, elles lui appartiennent toutes |
| **Plusieurs flux par source** | agrégés, et distingués à l'écran par la facette « Flux » |
| **Découverte par l'environnement** | une variable `DOCSEARCH_OPT_FLUX_<SOURCE>` par source : aucune source codée en dur |
| **Mode archive** | aucun `run_end`, donc aucune suppression — voir ci-dessous |
| **Requête conditionnelle** | `ETag` / `Last-Modified` : un flux inchangé ne coûte rien |
| **Vignette d'article** | l'image du flux, affichée dans la liste et le détail — voir ci-dessous |

## Le choix de conception : mode ARCHIVE

**Ce module n'envoie jamais de `run_end`**, et c'est délibéré.

Un flux RSS ne porte que ses derniers articles. Envoyer `run_end`
déclencherait la réconciliation, qui supprime tout ce qui ne porte pas le
`run_id` de la passe : à chaque passage, tout ce qui a défilé hors du flux
disparaîtrait de la recherche. Un moteur de recherche documentaire qui
oublie la semaine dernière n'a guère d'intérêt.

Sans `run_end`, rien n'est jamais réconcilié, donc rien n'est jamais
supprimé : les documents s'accumulent. Ce n'est pas un oubli —
`plugin_worker` vide son tampon **sur délai**, indépendamment de
`run_end`, donc les documents sont bien indexés. Le `run_id` reste
obligatoire dans l'enveloppe et devient ici un horodatage de passe.

Trois conséquences à connaître :

- **un flux retiré de la liste laisse ses articles indexés.** Il faut les
  retirer à la main ; `remove-plugin-source` ne supprime pas l'index ;
- **un flux en panne est sans gravité**, contrairement au module d'exemple
  où une lecture ratée doit faire abandonner la passe entière. Ici rien ne
  supprime : les autres flux continuent ;
- **la requête conditionnelle devient sûre.** Un 304 ne rend aucun
  article ; en fenêtre glissante, ce silence aurait fait supprimer tout ce
  que le flux avait publié.

## Ce qu'il ne fait pas

**Il ne suit pas les liens des articles.** Ce qui est indexé est ce que le
flux contient — titre, résumé, ou `content:encoded` quand il est présent.
Aller chercher la page liée reviendrait à réécrire un explorateur web,
alors qu'il existe déjà un **type de source web** dans le produit, avec le
sien.

**Il ne parle ni à Elasticsearch, ni à Redis.** Il n'a que Kafka, et le
réseau des modules ne lui donne rien d'autre. Il ne choisit ni son index
ni l'ACL de ses documents : ce sont les sources déclarées à son manifeste
qui les portent.

## L'image d'un article

Depuis la 0.3.0, chaque article porte l'URL de son illustration dans le
champ supplémentaire **`image`**, déclaré par les deux sources. L'interface
en fait une vignette sur la carte de résultat et dans la fiche détail.

Un flux la range à quatre endroits selon son éditeur, lus dans cet ordre
de fiabilité décroissante :

| Emplacement | Ce qui le distingue |
|---|---|
| `media:content` | l'image est DÉCLARÉE — mais Media RSS sert aussi la vidéo, d'où le contrôle de `medium` / du type MIME |
| `media:thumbnail` | une vignette par définition, rien à vérifier |
| `enclosure` | annoncée par son type MIME (`image/*`) ; le même élément sert le son et la vidéo |
| le corps de l'article | l'image y est seulement CONTENUE, au milieu des logos et des mouchards |

Le premier candidat exploitable gagne : les flux qui en portent plusieurs
mettent l'illustration principale en tête, et comparer les tailles
supposerait de télécharger les images — ce que ce module ne fait jamais.

Trois précautions, toutes dans `flux.py` :

- **les adresses relatives sont résolues** contre le lien de l'article, à
  défaut celui du flux. feedparser ne les résout que s'il connaît lui-même
  une base, ce qui n'est pas le cas quand on lui passe un contenu déjà
  téléchargé ;
- **les pixels de traçage sont écartés** — un mouchard 1×1 ouvre souvent le
  corps d'un article, et serait sinon « la première image » ;
- **`data:` et les URL démesurées sont refusées.** Le champ est mappé
  `keyword` sans `ignore_above` : un terme de plus de 32 766 octets fait
  échouer l'indexation du DOCUMENT entier, pas seulement du champ.

⚠️ **Rien n'est téléchargé, ni vérifié.** Le document porte une adresse,
c'est le navigateur de l'utilisateur qui va la chercher — d'où la
condition ci-dessous. Une image qui ne répond pas est masquée à
l'affichage, la carte reste lisible.

⚠️ **Les images doivent être servies depuis l'intranet.** La production
n'a pas d'accès à l'internet public : une illustration hébergée sur un
CDN externe ne s'affichera pas, et chaque carte attendra son délai réseau
avant de renoncer. C'est sans conséquence pour les flux internes, qui
servent leurs images depuis le même hôte que leurs articles ; c'est
rédhibitoire pour un flux de presse public, qu'il ne faut de toute façon
pas espérer atteindre depuis la production.

⚠️ **Le mode archive ne rattrape pas le passé** — ici comme pour les
dates. Les articles déjà indexés n'auront de vignette que s'ils figurent
ENCORE dans leur flux à la passe qui suit la mise à jour du module. Les
autres resteront sans, définitivement : la source ne les porte plus.

## Les deux dates d'un article

Chaque article porte **`date_created`** et **`date_modified`**, et les
deux comptent : côté cœur, la facette « Période de modification » filtre
sur `date_modified`, et le tri par date aussi. Un document qui ne le
porte pas est **exclu de toute période cochée, sans message**, et relégué
en fin de tri — c'était le cas avant la 0.1.1, qui ne renseignait que
`date_created`.

| Format | `date_created` | `date_modified` |
|---|---|---|
| RSS 2.0 (`pubDate` seul) | la publication | la même |
| Atom (`updated` seul) | la mise à jour | la même |
| Atom (`published` + `updated`) | la publication | la correction |

Depuis la 0.2.0, les deux sources déclarent `"tri_defaut":
"date_modified"` (contrat 0.8.0) : une recherche restreinte à l'une
d'elles revient du plus récent au plus ancien, sans que l'utilisateur ait
à choisir. C'est ce qui rend `date_modified` doublement nécessaire — un
article qui ne le porterait pas se retrouverait relégué en fin de liste
par le tri même que la source réclame.

Le choix de l'utilisateur prime toujours, « Pertinence » comprise, et le
défaut ne s'applique qu'à une recherche restreinte à ces sources : une
recherche fédérée n'a qu'un seul ordre pour tous ses index, et reste donc
en pertinence.

⚠️ **Le mode archive ne rattrape pas le passé.** La passe qui suit une
mise à jour du module réindexe tout ce que les flux portent ENCORE — l'état
`ETag` vit en mémoire, un redémarrage refait donc un téléchargement
complet. Les articles déjà sortis de leur flux, eux, gardent le document
qu'ils avaient : sans `date_modified`, ils resteront invisibles à tout
filtre de période. Rien dans ce module ne peut les corriger, la source ne
les porte plus.

⚠️ **La facette « Type de fichier » reste affichée, vide, sur une
recherche limitée aux sources RSS.** Elle ne se retire pas d'ici : le
contrat écrit `extension: ""` sur tout document poussé par un module
(`documents.py`), et c'est l'interface qui décide d'afficher la section —
`dimensionsDeLaSource()` dans `docsearch-ui-vue/src/utils/facettes.ts`
n'a pas de cas pour le type `plugin` et retombe sur les cinq facettes
fixes. Même chose pour « Dossier », que le contrat interdit à un module
de renseigner.

## Sources livrées

| Source | Index | ACL | Réglage |
|---|---|---|---|
| `rss_presse` | `rss_presse` | `public` | `DOCSEARCH_OPT_FLUX_RSS_PRESSE` |
| `rss_technique` | `rss_technique` | `public` | `DOCSEARCH_OPT_FLUX_RSS_TECHNIQUE` |

Ajouter une source, c'est ajouter une entrée `sources` **et** le réglage
`flux_<nom>` correspondant, puis republier le module. Aucun code à
toucher : le module découvre ses sources dans son environnement.

⚠️ **Les noms de source de ce module sont en underscore, jamais en
tiret.** Les clés de réglage n'admettent pas le tiret
(`^[a-z][a-z0-9_]*$`) là où les noms de source l'admettent : une source
`rss-presse` ne pourrait pas avoir de réglage `flux_rss-presse`, et la
convention casserait. Un test vérifie la correspondance dans les deux
sens.

## Configuration

| Variable | Défaut | Origine |
|---|---|---|
| `KAFKA_BOOTSTRAP` | `kafka:9092` | l'unité |
| `DOCSEARCH_TOPIC` | `documents-ready` | l'unité |
| `DOCSEARCH_PLUGIN` | `rss` | l'unité |
| `DOCSEARCH_OPT_FLUX_<SOURCE>` | — | panneau d'administration |
| `DOCSEARCH_OPT_INTERVALLE` | `900` | panneau d'administration |
| `RSS_DELAI_RESEAU` | `20` | délai réseau, en secondes |

Chaque flux se déclare sous la forme **`Libellé|https://…`**, les entrées
séparées par des virgules. Le libellé devient la valeur de la facette
« Flux » ; sans lui, l'hôte est employé. On le laisse à l'administrateur
plutôt que de prendre le titre du flux : celui-ci change quand l'éditeur
renomme sa rubrique, et en mode archive un titre changé dédoublerait la
facette pour toujours.

⚠️ **Six à huit flux par source**, pas davantage : un réglage est plafonné
à 500 caractères par le contrat. Au-delà, c'est `LONGUEUR_MAX_VALEUR`
qu'il faut relever, pas la peine de contourner par `flux_presse_1` /
`flux_presse_2`.

⚠️ Ces réglages sont lus **au démarrage**. Les changer depuis le panneau
ne prend effet qu'après `sudo ./manage.sh plugin appliquer rss`, qui
réécrit l'unité et redémarre le module — le panneau le signale.

## Production hors ligne

La production est sur intranet **sans accès internet** : ce module n'y
verra que des flux internes, sauf à lui passer un mandataire (feedparser
passe par `urllib`, qui respecte `https_proxy`). Les flux publics servent
au développement et à la recette.

## Construire et installer

```bash
# MODULE_VERSION alimente l'étiquette OCI de l'image. Sans lui, le
# Dockerfile retombe sur « inconnu » et l'image ne dit plus quelle
# version elle porte — seul son tag le dirait, et un tag se retague.
podman build --build-arg MODULE_VERSION=0.3.0 -t localhost/docsearch/plugin-rss:0.3.0 .
# ⚠️ Supprimer l'archive AVANT : le transport docker-archive de podman ne
# sait pas écrire dans une archive existante et s'arrête sur « Error:
# docker-archive doesn't support modifying existing images ». Il n'a pas
# d'option de forçage — vérifié sur podman 5.7.
rm -f image.tar
podman save -o image.tar localhost/docsearch/plugin-rss:0.3.0
tar -cf rss-0.3.0.tar manifeste.json image.tar

cd ../docsearch-infra
sudo ./manage.sh plugin install ../docsearch-plugin-rss/rss-0.3.0.tar
sudo ./manage.sh plugin enable rss
```

Le module s'arrête au démarrage si aucun flux n'est configuré : renseigner
les réglages dans le panneau d'administration, puis
`sudo ./manage.sh plugin appliquer rss`.

## Tests

```bash
python -m pytest
```

43 tests, aucun service ni réseau requis. Les échantillons sont de vrais
documents RSS 2.0 et Atom 1.0, passés au vrai feedparser, et les messages
produits au **vrai validateur du contrat**.

Les trois qui comptent :

- `test_aucun_run_end_n_est_jamais_envoye` — le mode archive, dont tout le
  reste découle ;
- `test_le_meme_article_dans_deux_flux_donne_deux_documents` — l'URL du
  flux entre dans l'empreinte de l'identifiant, sans quoi un article
  syndiqué dans deux flux s'écraserait lui-même et changerait
  d'attribution à chaque passe ;
- `test_les_reglages_et_les_sources_se_correspondent_exactement` — la
  jointure que rien d'autre ne vérifie : un réglage sans source produit
  des messages refusés par le worker, une source sans réglage reste vide à
  jamais, et ni l'un ni l'autre ne se voit avant l'exécution.
