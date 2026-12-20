# Caisse : hors ligne, MonCash / NatCash, tickets

## 1. Vendre pendant une coupure

La caisse continue de vendre quand Internet ou le serveur tombe, et quand le poste redémarre
après une coupure de courant.

**Préparer le poste (une fois, connexion présente)**
- Ouvrir la page **Caisse** dans Chrome ou Edge, depuis `http://localhost:3000` ou une adresse
  `https://`. Le navigateur garde alors une copie de l'application (service worker). Sur une adresse
  `http://` autre que localhost, les navigateurs refusent cette copie.
- Ouvrir la session de caisse le matin, tant que la connexion tient. Le catalogue du point de
  vente est copié sur le poste : articles, prix, TCA, promotions, stock. Il est rechargé à
  l'ouverture puis toutes les 15 minutes.

**Pendant la coupure**
- Le bandeau passe à l'orange : « Hors ligne : la caisse continue de vendre ».
- La recherche et le scan utilisent le catalogue du poste.
- Chaque vente reçoit un numéro `HL-<dépôt>-<aammjj>-<hhmmss><2 lettres>` et reste dans le poste
  (IndexedDB) jusqu'à ce que le serveur l'accuse. Le stock du poste est décompté au fur et à mesure.
- Les médicaments sur ordonnance et réglementés restent refusés, comme en ligne. Le serveur les
  refuse aussi au retour.
- MonCash / NatCash : saisie de la référence du SMS de confirmation, marquée « à vérifier ».
- Pas d'ouverture ni de clôture de caisse, ni d'entrée / sortie d'espèces : ces actions
  attendent le serveur.

**Au retour de la connexion**
- L'API est interrogée toutes les 20 secondes. Dès qu'elle répond, les ventes partent seules,
  par paquets de 100. Le bouton « Synchroniser maintenant » fait la même chose.
- Une vente déjà reçue n'est jamais enregistrée deux fois, même si la connexion coupe pendant la
  réponse : chaque vente porte un identifiant unique (`sync_id`), en ligne comme hors ligne.
- Le serveur garde l'heure de la vente, le prix affiché au client et le moyen de paiement.
  Il signale les points à vérifier : prix différent de la liste en vigueur, stock insuffisant
  (la vente est gardée, la quantité manquante est signalée), session clôturée entre-temps,
  paiement mobile à rapprocher du relevé.
- Une vente refusée (article sur ordonnance, article supprimé) reste affichée en rouge jusqu'à
  ce que le responsable la marque comme traitée.
- La clôture de la caisse est bloquée tant que des ventes du poste n'ont pas été transmises.

API : `GET /api/v1/pos/offline-pack?warehouse_id=`, `POST /api/v1/pos/sync`.

## 2. MonCash et NatCash

Sans identifiants, les deux opérateurs sont en **mode démo** : la caisse affiche un QR code de
démonstration et deux boutons « Le client paie » / « Le client refuse ».

**Déroulé à la caisse**
1. Moyen de paiement « MonCash / NatCash », choisir l'opérateur.
2. « Demander … HTG par MonCash » : un QR code s'affiche, valable 10 minutes.
3. Le client scanne et valide sur son téléphone. La caisse vérifie l'état auprès de l'opérateur
   toutes les 3 secondes.
4. Paiement confirmé : la vente s'enregistre seule, avec la référence de la transaction.
   Un paiement ne peut servir qu'à une seule vente, et seulement pour le bon montant.

« Le client a déjà payé sur le numéro marchand ? » permet de saisir la référence à la main.
La vente est alors marquée à rapprocher du relevé.

**Brancher MonCash**
1. Ouvrir un compte marchand MonCash (Digicel) et demander l'accès « MonCash Button / API ».
2. Dans le portail marchand, créer une application REST et copier Client ID et Client Secret.
3. Dans `apps/api/.env` : `MONCASH_CLIENT_ID`, `MONCASH_CLIENT_SECRET`, `MONCASH_MODE=sandbox`.
   Faire les essais, puis passer `MONCASH_MODE=live`.
4. `docker compose up -d` dans `infra/docker` pour recharger l'API.

**Brancher NatCash**
1. Contrat marchand Natcom : demander les identifiants de l'API de paiement en ligne
   (partner code, username, password, private key, function code).
2. Les renseigner dans `apps/api/.env` (`NATCASH_*`) avec `NATCASH_MODE=sandbox`.
3. `PUBLIC_API_URL` = adresse publique https de l'API : Natcom renvoie le client vers
   `<PUBLIC_API_URL>/api/v1/payments/mobile/natcash/callback` (signature vérifiée).
4. **À confirmer avec Natcom** : l'intégration suit la documentation publique de leur API de
   paiement en ligne (création, vérification, signature HMAC-SHA256). Faire valider les adresses
   et le format par Natcom pendant les essais.

L'écran « Caisse » affiche le mode de chaque opérateur (démo, test, réel).

API : `GET /api/v1/payments/mobile/providers`, `POST /api/v1/payments/mobile`,
`GET /api/v1/payments/mobile/{id}`, `POST …/{id}/cancel`, `POST …/{id}/simulate` (démo).

## 3. Tickets de caisse

- Bouton **Imprimer le ticket** après chaque vente, et impression automatique en option.
- Bouton **Imprimante** : format (thermique 58 mm, 80 mm, feuille A4), lignes d'en-tête
  (téléphone, NIF, horaires), message de bas de ticket, équivalent en dollars, aperçu et essai.
  Ces réglages restent sur le poste.
- Le ticket indique : pharmacie, point de vente et adresse, numéro, date, caissier, caisse,
  articles avec TCA et promotions, total HTG et équivalent USD, paiements avec la référence
  MonCash / NatCash, montant reçu et monnaie rendue. Une vente hors ligne porte la mention
  « VENTE HORS LIGNE ».
- Bouton **Tickets** : les 60 derniers tickets du poste, réimprimables (mention « DUPLICATA »),
  même hors ligne.
- Dans la fenêtre d'impression du navigateur : choisir l'imprimante du comptoir, marges
  « aucune », décocher « en-têtes et pieds de page ». Pour imprimer sans cette fenêtre, lancer
  Chrome avec l'option `--kiosk-printing` sur le poste de caisse.
