# Contribuer à R.U.B.A.I

Merci de vouloir faire avancer R.U.B.A.I ! Ce guide explique comment proposer une modification, du fork jusqu'au merge. Les contributions en anglais sont aussi les bienvenues (*English contributions are welcome too*).

## Sommaire

- [Avant de commencer](#avant-de-commencer)
- [Le workflow en bref](#le-workflow-en-bref)
- [Nommer ses branches](#nommer-ses-branches)
- [Écrire ses commits (Conventional Commits)](#écrire-ses-commits-conventional-commits)
- [Ouvrir une Pull Request](#ouvrir-une-pull-request)
- [Versions et releases](#versions-et-releases)
- [Signaler un bug ou proposer une idée](#signaler-un-bug-ou-proposer-une-idée)

## Avant de commencer

- Lis le [Code de conduite](CODE_OF_CONDUCT.md) : il s'applique à tous les échanges du projet.
- Pour un changement important (nouvelle fonctionnalité, refonte), **ouvre d'abord une issue** pour en discuter. Ça évite de coder quelque chose qui ne sera pas accepté.
- Une faille de sécurité ne se signale **jamais** dans une issue publique : voir [SECURITY.md](SECURITY.md).
- Ne committe jamais de clé d'API, de token ou de fichier `.env`. Utilise `.env.example` pour documenter les variables attendues.

## Le workflow en bref

`main` est toujours stable : on n'y pousse jamais directement. Tout passe par une branche et une Pull Request.

```bash
# 1. Fork le repo sur GitHub (contributeurs externes), puis clone ton fork
git clone https://github.com/<ton-pseudo>/R.U.B.A.I.git
cd R.U.B.A.I
git remote add upstream https://github.com/RubanTome/R.U.B.A.I.git

# 2. Pars d'un main à jour et crée une branche par fonctionnalité
git switch main
git pull upstream main
git switch -c feat/reconnaissance-vocale

# 3. Un commit par modification logique
git add <fichiers>
git commit -m "feat(voix): ajoute la détection du mot d'activation"

# 4. Pousse ta branche et ouvre une Pull Request vers main
git push -u origin feat/reconnaissance-vocale
```

Le mainteneur (ou toi, si tu as les droits) relit la PR. Quand la CI est verte et la PR approuvée, elle est fusionnée dans `main`.

## Nommer ses branches

Format : `<type>/<description-courte-en-kebab-case>`

| Préfixe     | Usage                                   | Exemple                        |
|-------------|-----------------------------------------|--------------------------------|
| `feat/`     | Nouvelle fonctionnalité                 | `feat/integration-notion`      |
| `fix/`      | Correction de bug                       | `fix/micro-coupe-au-demarrage` |
| `docs/`     | Documentation uniquement                | `docs/guide-installation`      |
| `refactor/` | Restructuration sans changer le comportement | `refactor/module-webcam`  |
| `test/`     | Ajout ou correction de tests            | `test/parseur-mails`           |
| `chore/`    | Outillage, dépendances, CI              | `chore/maj-dependances`        |

## Écrire ses commits (Conventional Commits)

Le projet suit la convention [Conventional Commits](https://www.conventionalcommits.org/fr/v1.0.0/). C'est elle qui permet de **calculer automatiquement le numéro de version** et de générer le [CHANGELOG](CHANGELOG.md).

```
<type>(<portée optionnelle>): <description à l'impératif>

[corps optionnel : le pourquoi du changement]

[pied optionnel : BREAKING CHANGE: ..., Closes #12]
```

| Type       | Quand l'utiliser                              | Effet sur la version |
|------------|-----------------------------------------------|----------------------|
| `feat`     | Nouvelle fonctionnalité                       | version mineure (`0.1.0` → `0.2.0`) |
| `fix`      | Correction de bug                             | correctif (`0.1.0` → `0.1.1`)       |
| `perf`     | Amélioration de performance                   | correctif            |
| `docs`     | Documentation                                 | aucun                |
| `style`    | Formatage, sans changement de logique         | aucun                |
| `refactor` | Restructuration du code                       | aucun                |
| `test`     | Tests                                         | aucun                |
| `build`    | Système de build, dépendances                 | aucun                |
| `ci`       | Workflows GitHub Actions                      | aucun                |
| `chore`    | Maintenance diverse                           | aucun                |
| `revert`   | Annulation d'un commit précédent              | correctif            |

Un changement **incompatible** (qui casse l'existant) se signale avec un `!` après le type ou un pied `BREAKING CHANGE:` :

```
feat(api)!: remplace la config YAML par un fichier TOML

BREAKING CHANGE: le fichier config.yaml n'est plus lu.
```

Exemples de bons commits :

```
feat(mails): résume les mails non lus du jour
fix(webcam): corrige le crash quand aucune caméra n'est branchée
docs: ajoute la section installation au README
```

Règles simples : un commit = une modification logique, description courte (moins de 72 caractères), en minuscules, sans point final.

## Ouvrir une Pull Request

1. **Le titre de la PR doit lui aussi suivre Conventional Commits** (ex. `feat(voix): ajoute le mot d'activation`). Un check automatique le vérifie, car c'est ce titre qui devient le message du commit dans `main`.
2. Remplis le modèle de PR : quoi, pourquoi, comment tester.
3. Lie l'issue concernée avec `Closes #numéro`.
4. Vérifie que la CI passe (lint + tests). Lance-les en local avant de pousser si possible.
5. Garde la PR petite et centrée sur un seul sujet : elle sera relue plus vite.
6. Réponds aux commentaires de relecture en ajoutant des commits sur la même branche.

Les PR sont fusionnées en **« Squash and merge »** : tous les commits de la branche deviennent un seul commit propre dans `main`, avec le titre de la PR comme message. L'historique détaillé reste visible dans la PR.

## Versions et releases

Le projet suit le [versionnage sémantique (SemVer)](https://semver.org/lang/fr/) : `MAJEUR.MINEUR.CORRECTIF`.

- **CORRECTIF** (`0.1.0` → `0.1.1`) : corrections de bugs, rien ne casse.
- **MINEUR** (`0.1.0` → `0.2.0`) : nouvelles fonctionnalités compatibles.
- **MAJEUR** (`1.0.0` → `2.0.0`) : changement incompatible.
- Tant que la version est en `0.x`, le projet est en développement actif ; `1.0.0` marquera la première version stable.

Les contributeurs **n'ont rien à faire à la main** : à chaque merge dans `main`, l'outil [release-please](https://github.com/googleapis/release-please) tient à jour une PR « chore(main): release x.y.z » qui contient le CHANGELOG et la nouvelle version. Quand le mainteneur fusionne cette PR, le tag Git et la release GitHub sont créés automatiquement.

## Signaler un bug ou proposer une idée

Utilise les modèles disponibles dans l'onglet [Issues](https://github.com/RubanTome/R.U.B.A.I/issues/new/choose). Plus le rapport est précis (étapes pour reproduire, OS, logs), plus il sera traité vite.

Merci pour ta contribution !
