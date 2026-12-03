# Atelier AV

Prototype web du portail avant-vente, version 0.1.0. Le lot couvre une famille de prestations de déploiement sur site, depuis l’ouverture d’une affaire jusqu’au PDF client. L’administration, les habilitations et le calcul fonctionnent côté serveur. Les exemples utilisent des montants fictifs.

## Démarrer sur Ubuntu Server

Depuis ta session SSH sur Ubuntu, avec un compte qui accède au dépôt privé, exécuter ces commandes. L’installateur travaille dans le clone et utilise `sudo` lorsque l’installation de paquets ou l’accès au moteur Docker le demandent.

```bash
git clone https://github.com/Pewee136177/portail-avant-vente.git
cd portail-avant-vente
bash installer.sh
```

**Sur un serveur neuf où Git manque**, télécharger le fichier `installer.sh` depuis ce dépôt, le copier sur le serveur et lancer `bash installer.sh`. Il installe aussi Git et clone le projet dans `./portail-avant-vente` avec les droits du compte qui a lancé le script. Pour utiliser une clé SSH GitHub déjà configurée, lancer `bash installer.sh --ssh`. Avec un dossier de destination personnalisé, utiliser `--dossier /chemin/atelier-av`. Une archive du projet déjà décompressée convient également.

| Étape | Comportement |
|---|---|
| Diagnostic | `bash installer.sh --verifier` contrôle Ubuntu, Git, Python 3, les certificats, Docker Engine, Compose et Buildx. Il affiche les paquets manquants et l’accès au moteur. Le code de sortie vaut `0` si les prérequis sont prêts, `1` sinon. |
| Prérequis manquants | Installation via APT. Un hôte neuf utilise les paquets Ubuntu et le composant `universe` si nécessaire. Une installation Docker CE conserve sa famille de paquets et utilise son dépôt APT configuré. Le script peut démarrer le service Docker local. |
| Déploiement | Génération d’un fichier `.env` privé, contrôle du port, construction de l’image, démarrage de PostgreSQL, migrations, contrôle de `/sante/` depuis l’hôte et création du premier administrateur dans le terminal. |
| Catalogue initial | L’installation ordinaire ajoute la prestation de démonstration et ses montants fictifs. Pour initialiser uniquement l’équipe, lancer `bash installer.sh --vide`. Utiliser à nouveau cette option lors des relances si le catalogue doit rester vide. |
| Relance | Relancer la même commande dans le même dossier conserve les comptes, le volume PostgreSQL et les secrets. Si le volume existe et que `.env` manque, le script demande de restaurer le fichier d’origine. Un port occupé est signalé avant de démarrer la pile. |

Le premier lancement demande une connexion aux dépôts de paquets, au registre d’images et aux dépendances Python. Prévoir un terminal interactif pour la création de l’administrateur. Son mot de passe est choisi sur le serveur. L’adresse de clonage SSH est `git@github.com:Pewee136177/portail-avant-vente.git`. [Paquets Compose pour Ubuntu](https://packages.ubuntu.com/noble/docker-compose-v2) · [Dépôt officiel Docker CE](https://docs.docker.com/engine/install/ubuntu/)

**Ouvrir le portail depuis son PC.** Par défaut, le port 8080 écoute sur la boucle locale du serveur. Depuis le PC, ouvrir une seconde console et remplacer les deux valeurs dans la commande suivante par l’utilisateur SSH et le nom ou l’adresse du serveur.

```bash
ssh -N -L 8080:127.0.0.1:8080 utilisateur@serveur
```

Laisser la connexion ouverte puis ouvrir **http://localhost:8080** dans le navigateur du PC. Si son port 8080 est occupé, choisir par exemple `-L 8081:127.0.0.1:8080` et ouvrir **http://localhost:8081**. Le serveur ne requiert aucun environnement graphique.

**Variante légère.** Pour un essai individuel sans Docker, utiliser Python 3.12 ou 3.13 avec son module venv, puis lancer `bash demarrer-local.sh` dans le même dossier. Ce mode utilise Gunicorn au premier plan et le fichier SQLite `essai.sqlite3`. Garder le terminal ouvert. L’accès depuis un autre poste se fait avec le même tunnel SSH. Chaque mode utilise sa propre base. Les comptes créés dans l’un sont indépendants de ceux de l’autre. Les essais multiutilisateurs et les écritures concurrentes sont destinés au mode PostgreSQL.

## Première connexion et administration

Le premier compte arrive sur **Administration**. Ce compte gère la configuration. Les écrans d’affaires s’ouvrent avec un compte métier. La console permet de créer des équipes et des utilisateurs, modifier leurs droits, désactiver ou réactiver un compte, renouveler son mot de passe, gérer les prestations, publier des tarifs et consulter le journal des changements.

1. Ouvrir **Nouveau compte**, choisir un identifiant et un mot de passe, le profil **Commercial** et l’**Équipe pilote**. Garder cochée l’activation du compte.
2. Pour tester une demande d’appui, créer de la même façon un **Avant-vente** et un **Manager AV** dans cette équipe. Pour vérifier le pilotage, créer également un compte **Direction**.
3. Sur le compte du manager, activer séparément **Consulter les coûts détaillés** et **Consulter la marge** pour contrôler les calculs. Le droit **Gérer le catalogue et les barèmes** ouvre les coûts unitaires du référentiel.
4. Dans **Catalogue et barèmes**, publier une grille de prix ou un taux métier avec date d’effet et source. La copie d’un tarif prépare une nouvelle publication. À date d’effet égale, la publication la plus récente l’emporte pour un nouveau calcul. Une offre déjà remise conserve son instantané et son PDF.
5. Pour changer de rôle pendant l’essai, utiliser une fenêtre de navigation privée ou un profil de navigateur distinct. Changer les droits d’un compte invalide ses sessions existantes.

| Profil | Périmètre du prototype |
|---|---|
| Administrateur | Comptes et équipes de l’instance, journal d’administration. L’administrateur initial peut aussi gérer le catalogue. Les dossiers commerciaux sont accessibles via les profils métier. |
| Commercial | Ses propres affaires dans son équipe, simulations, remises, demandes d’appui, issue commerciale et PDF client. |
| Avant-vente | Demandes de son équipe à qualifier et dossiers qui lui ont été affectés. Modification et saisie du temps sur ses études actives. |
| Manager AV | Dossiers de son équipe, affectations, suivi des études, temps déclaré, reste à faire par personne et par affaire, chiffrage et remises. |
| Direction | Consultation des affaires, indicateurs, demandes et documents de son équipe. Les coûts et la marge exigent leurs habilitations respectives. |

## Chiffrer une affaire témoin

Le commercial peut aussi partir du **Catalogue**. Rechercher la référence, la désignation ou un terme utilisé par le client. Si la fiche contient des questions de préparation, ouvrir **À demander au client**. **Chiffrer cette prestation** permet de choisir une affaire ouverte ou d’en créer une. Le questionnaire reprend le brouillon en cours si l’affaire en possède un. La prestation du catalogue est présélectionnée à l’ouverture d’un nouveau brouillon.

Dans **Catalogue et barèmes**, un référent habilité peut modifier une prestation et renseigner ses mots-clés et ses questions de préparation. Ces textes sont visibles par les utilisateurs du catalogue. Les quantités, options et calculs de prix proviennent du questionnaire de déploiement.

Depuis l’accueil du commercial, choisir **Chiffrer une prestation**, puis une affaire ouverte ou **Nouvelle affaire**. Dans **Besoin**, sélectionner **DEP-POSTE**. Compléter **Intervention** et **Conditions**. Le prix HT se recalcule à chaque modification. Dans **Synthèse**, vérifier les réponses puis choisir **Enregistrer le chiffrage** pour créer ou actualiser le brouillon. Sans JavaScript, toutes les questions sont affichées et le bouton **Simuler** calcule le prix.

| Question | Réponse du cas témoin |
|---|---|
| Équipements à déployer, dont sous-traités | 12, dont 4 sous-traités |
| Sites et visites | 2 sites, 2 visites |
| Pilotage | Équipe interne, 2 heures |
| Consommables | Notre entreprise |
| Déplacements | Compris dans le forfait |
| Horaires et recette | Standard, recette par notre équipe |

Avec les tarifs fictifs initiaux, le prix client est de **1 000,00 € HT**. Les huit poses internes valent 360 €, le pilotage interne 90 €, la pose sous-traitée 240 € et les fournitures 60 €. Le coût direct est de **750 €**. Les frais métier portent sur **450 €**. La convention fictive de reconstitution donne **50 €** de frais, un coût de revient de **800 €** et une marge de **200 €**. Les prestations de sous-traitance, le pilotage facturé par un partenaire, les achats, les déplacements et le temps de préparation AV sont exclus de l’assiette métier.

L’administrateur peut aussi publier une **majoration simple**. Pour une base interne de 450 € à 10 %, cette autre convention donne 45 €. Le mécanisme de production reste à arbitrer par Finance. Les calculs utilisent des décimaux et arrondissent au centime à la ligne et pour chaque total de frais par métier, selon la convention de test du prototype.

**Vérifier l’effet d’une hausse partenaire.** Enregistrer la remise du premier devis et télécharger son PDF. Dans l’administration, copier le tarif de la prestation et passer le coût de la pose sous-traitée de 60 € à 90 €. Publier avec une date d’effet au plus tard égale à la date du nouveau calcul. Depuis la fiche affaire du commercial, rouvrir le chiffrage et enregistrer une deuxième version. Le prix client reste à 1 000 €, les frais métier à 50 €, le coût passe à 920 € et la marge à 80 €. Le premier PDF est toujours disponible à l’identique. La simulation commerciale, sa réponse JSON et le PDF client contiennent uniquement les données destinées à cette audience.

## Tester le travail avant-vente

Pour essayer le passage de relais, choisir la prestation et la date du barème, puis laisser le nombre d’équipements vide. **Garder en brouillon** conserve les réponses pour une reprise ultérieure. Le montant HT dépend des données manquantes et l’écran affiche **À établir**.

1. Depuis n’importe quelle étape, le commercial choisit **Préparer une demande d’appui**. Il vérifie la synthèse, précise le livrable et éventuellement la date souhaitée, puis clique sur **Soumettre la demande**. La fiche affaire permet aussi de solliciter un appui sur une affaire sans chiffrage.
2. Le manager ouvre **Demandes AV**, choisit un dossier et affecte un avant-vente de son équipe.
3. L’avant-vente consulte le **Questionnaire transmis** sur la fiche. Il peut rouvrir le chiffrage, confirmer la quantité et enregistrer le prix. Les réponses et les points ouverts transmis avec la demande restent consultables après ses modifications et la livraison de l’étude. Il démarre l’étude, enregistre par exemple **45 minutes** de cadrage, peut mettre la demande en attente avec motif, puis la reprendre et saisir le libellé du livrable.
4. Le commercial enregistre la remise d’une offre complète et télécharge la proposition PDF. Cette action date la remise et conserve le fichier. L’envoi au client reste manuel.
5. La direction retrouve le dossier, le montant de la dernière offre remise et l’activité déclarée. Une seconde remise de la même affaire remplace la première dans le montant consolidé. Les heures de pilotage vendues n’alimentent pas le temps AV réalisé.

Un taux métier manquant pour une base interne positive laisse le coût à compléter et bloque la remise. Un chantier entièrement sous-traité n’a besoin d’aucun taux métier pour produire des frais nuls. Une contrainte hors horaires standard ou une recette indéterminée déclenche un point à qualifier. Le pilote permet de faire l’étude. Les prestations qui restent hors du modèle commercial pris en charge se traitent à part.

## Suivre la charge de l’équipe avant-vente

Depuis la demande d’appui sur la fiche affaire, le pilote ou son manager clique sur **Estimer le reste à faire**. La saisie se fait en minutes. Une estimation de 150 minutes apparaît sous la forme **2 h 30**. Un zéro explicite indique que l’étude ne demande plus de travail prévu. Une estimation manquante apparaît comme **À estimer**. Si le besoin évolue et doit être réévalué, effacer la valeur et enregistrer. Une saisie de temps et une révision du reste à faire sont deux actions distinctes.

Dans **Pilotage AV**, le manager choisit les dates des jours travaillés qu’il veut examiner. Le réalisé de chaque personne additionne ses déclarations sur cette période, y compris celles d’une affaire clôturée. Le reste à faire correspond à l’estimation actuelle des appuis ouverts, rattachée à leur pilote actuel. Les appuis sans pilote apparaissent sous **À affecter**. Le détail par affaire ouvre le dossier correspondant.

## Exploitation de l’essai

| Opération | Commande depuis le dossier du projet |
|---|---|
| État des services | `docker compose ps -a` |
| Diagnostic du lancement | `docker compose logs --tail=80 db migrate web` |
| Santé HTTP | `curl -fsS http://127.0.0.1:8080/sante/` |
| Arrêter, puis redémarrer | `docker compose stop` puis `docker compose up -d web` |
| Réinitialiser un mot de passe au terminal | `docker compose exec web python manage.py changepassword IDENTIFIANT` |
| Vérifier le manifeste | `docker compose config -q` |
| Sauvegarder la base et les PDF | `bash scripts/sauvegarder.sh` |

Si le moteur Docker exige les privilèges administrateur, préfixer les commandes `docker compose` et les scripts de sauvegarde ou de recette par `sudo`.

PostgreSQL utilise le volume nommé `donnees`. Les PDF remis sont conservés dans la base avec la version correspondante. Conserver le fichier `.env` séparément avec accès restreint et copier le dump hors du serveur si l’on veut le protéger d’une panne d’hôte.

**Vérifier un dump sur une base d’essai neuve.** Remplacer le nom du fichier de sauvegarde. Ces commandes restaurent dans une autre base de données du même serveur PostgreSQL.

```bash
docker compose exec -T db createdb -U postgres portail_restauration
docker compose exec -T db pg_restore -U postgres -d portail_restauration --exit-on-error < sauvegardes/NOM_DU_FICHIER.dump
docker compose exec -T db psql -U postgres -d portail_restauration -c "select count(*) from atelier_quote where issued is not null"
```

Pour changer le port du serveur, modifier `AV_PORT` dans `.env` et relancer `docker compose up -d web`. Pour un accès HTTPS permanent via un proxy maîtrisé, configurer le proxy pour joindre le port de boucle locale et réécrire `X-Forwarded-Proto`, ajouter le nom DNS exact dans `AV_ALLOWED_HOSTS`, l’origine HTTPS dans `AV_TRUSTED_ORIGINS`, et passer `AV_HTTPS=1`. Garder `127.0.0.1` dans les hôtes admis pour la sonde de santé. Le mode privé par tunnel permet de tester immédiatement.

## Contenu technique et limites du lot

- **Pile.** Django 5.2, Python 3.13 dans le conteneur, PostgreSQL 17, Gunicorn, HTML rendu côté serveur, JavaScript local pour la simulation, WhiteNoise pour les actifs statiques et ReportLab pour les PDF.
- **Organisation.** `atelier/models.py` et `atelier/migrations/` portent le modèle et les migrations du portail. `pricing.py` est le moteur décimal indépendant. `services.py` résout les publications, `access.py` applique les périmètres, `administration.py` porte la console et `documents.py` produit le fichier client.
- **Cohérence.** La remise vérifie les droits, la version, les tarifs encore applicables et le contenu du brouillon. Une transaction verrouille l’affaire et la version et fige le PDF. Les formulaires refusent une révision périmée. L’historique des remises et le journal ont des audiences distinctes.
- **Périmètre livré.** Questionnaire de déploiement, chiffrage ponctuel en euros HT, offre globale par affaire, un pilote par étude et une équipe par compte. Toutes les prestations configurées utilisent cette famille de questionnaire.
- **Évolutions du cahier des charges.** SSO et MFA d’entreprise, CRM et ERP, imports Excel de masse, catalogue multi-familles avec éditeur de questions, P&L BUILD/RUN pluriannuel, variantes par lot, frais de structure, workflow d’approbation, pièces jointes libres et notifications différées relèvent des lots suivants. Le prototype utilise des comptes locaux, une génération PDF synchrone et des rôles PostgreSQL distincts pour le serveur web et les migrations.
- **Tests.** La commande `bash scripts/tester.sh` crée une instance PostgreSQL de recette isolée sur un réseau Compose distinct. Elle exécute la suite puis arrête cette instance. Les scénarios couvrent le calcul mixte, les taux manquants, les habilitations, l’assistance AV, les PDF figés, l’invalidation des sessions, les doublons et deux requêtes simultanées de remise.

## Historique Git

La branche `main` contient le code et le [cahier des charges](docs/Cahier_des_charges.docx). Les tags `cahier-des-charges-v0.1`, `cahier-des-charges-v0.2` et `cahier-des-charges-v0.3` correspondent aux trois documents livrés. Le tag `v0.1.0` identifie les sources du prototype de l’archive.

```bash
git log --oneline --decorate
git tag --list
git show cahier-des-charges-v0.2:docs/Cahier_des_charges.docx > cahier-v0.2.docx
```

Les deux premiers commits GitHub ont servi à transférer les archives. GitHub a réenregistré les six jalons suivants avec de nouveaux identifiants. Les fichiers et les droits d’exécution de chacun de ces jalons ont été comparés aux versions d’origine.

Pour retrouver les identifiants d’avant l’import, extraire l’archive conservée dans le deuxième commit du dépôt. Depuis un clone GitHub complet, ces commandes créent une copie distincte avec les six commits d’origine et leurs quatre tags.

```bash
git show 2e3c2056ea38:historique-installateur.bundle > ../atelier-av-original.bundle
git clone --branch main ../atelier-av-original.bundle ../atelier-av-original
```

Pour poursuivre les essais à partir d’un ancien bundle déjà cloné, garder ce répertoire et créer un nouveau clone GitHub à côté. Une instance PostgreSQL déjà alimentée utilise les secrets de son fichier `.env` d’origine. Conserver ce fichier et sauvegarder la base avant toute bascule.

Pour mettre à jour une installation Docker existante, lancer les commandes suivantes depuis le clone, sur la branche utilisée pour le déploiement. La sauvegarde inclut les affaires et les PDF remis.

```bash
bash scripts/sauvegarder.sh
git pull --ff-only
bash installer.sh
```
