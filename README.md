# GrimoireDesDestineScribe

**Le Scribe** est un bot Discord qui garde la mémoire des parties de jeu de rôle : il
écoute le salon vocal pendant la partie et publie, la nuit suivante, une chronique écrite
de ce qui s'y est dit. Soit la transcription, avec qui a dit quoi et à quelle heure ; soit,
avec un modèle de langage qui tourne chez soi, un récit de la partie, scène par scène.

Bot compagnon de [GrimoireDesDestineBOT](https://github.com/McRastas/GrimoireDesDestineBOT).
Dans Discord, `/ecoute-aide` explique tout cela aux joueurs.

## À quoi il sert

- **Au meneur** : retrouver un nom, une promesse ou un indice donné trois parties plus tôt,
  sans prendre de notes en jouant.
- **Aux joueurs** : relire la partie, ou la rattraper quand on l'a manquée.
- **Au récit** : avec un modèle de langage local, la chronique devient un récit de la partie,
  scène par scène, avec un résumé et ce qu'il faut retenir ; le hors-jeu personnel n'y
  figure pas (voir « Récit par un modèle de langage local »).

## Comment se passe une partie

1. Un joueur tape `/ecoute-debut` depuis son salon vocal. Le Scribe l'annonce
   publiquement et demande l'accord de chacun : **J'accepte** ou **Je refuse**.
2. Seules les voix de ceux qui acceptent sont enregistrées, un petit fichier audio par
   prise de parole.
3. `/ecoute-fin` arrête l'écoute. Elle s'arrête aussi quand celui qui l'a lancée quitte le
   salon, ou après 30 minutes sans personne qui parle.
4. La nuit, la reconnaissance vocale (Whisper) tourne sur la machine de l'organisateur,
   par exemple une Raspberry Pi : aucun service en ligne ne reçoit les enregistrements. Si
   un modèle de langage local est configuré, il écrit ensuite le récit de la partie.
5. La chronique (le récit, ou à défaut la transcription) est publiée dans le salon des
   chroniques : un post de forum ou un fil par partie, ou un simple message. Puis l'audio
   est supprimé.

## Ce que le Scribe ne fait jamais

- enregistrer quelqu'un qui n'a pas dit oui : sans réponse, rien n'est reçu ni écrit ;
- écouter en cachette : chaque écoute est annoncée publiquement, avec la liste des
  enregistrés ;
- lire les salons écrits ou les messages privés : il n'y a pas accès ;
- reconnaître les voix ou analyser la façon de parler : c'est Discord qui lui dit qui parle ;
- publier l'audio : seule la chronique écrite est publiée ;
- envoyer le texte des parties sur internet : le modèle de langage doit tourner sur le
  réseau local, toute autre adresse est refusée ;
- nommer ceux qui refusent : seul leur nombre apparaît.

Chacun voit et change son choix à tout moment avec `/ecoute-accord`, sans que personne
d'autre voie sa réponse. Refuser en cours de partie efface ce qu'on a dit depuis son début
(détails dans « Demande d'accord » et « Confidentialité »).

## Ses limites

- la chronique est un aide-mémoire, pas un procès-verbal : la reconnaissance vocale se
  trompe, surtout sur les noms propres et quand plusieurs personnes parlent en même temps ;
- le récit est écrit par un modèle de langage : il peut se tromper, résumer trop vite ou
  mal attribuer une réplique ; chaque scène porte ses heures, pour vérifier ;
- tout ce qui est dit pendant l'écoute est retranscrit, hors-jeu et apartés compris ;
- Whisper « entend » parfois des phrases dans le silence : elles sont signalées et écartées ;
- les heures sont justes à quelques dixièmes de seconde ; les heures douteuses sont signalées ;
- sur une Raspberry Pi 5, une partie de 3 heures demande 2 à 3 heures de calcul : la
  chronique arrive le lendemain, pas en direct.

## Aide dans Discord : `/ecoute-aide`

`/ecoute-aide` affiche tout cela aux joueurs : pendant la partie, la nuit suivante, ce que
le Scribe ne fait jamais, les choix de chacun, les limites, où sont les données, avec un
lien vers ce code. Seul celui qui tape la commande voit la réponse, avec son choix actuel
et les boutons pour répondre. `/ecoute-aide partager:True` la montre à toute la table, sans
le choix de personne : pratique avant la première partie.

Les durées et le rôle affichés suivent les réglages du Scribe (`SCRIBE_INACTIVITY_MINUTES`,
`SCRIBE_OWNER_GRACE_SECONDS`, `SCRIBE_ROLE_ID`). Avec un modèle de langage configuré
(`SCRIBE_NARRATION_URL`), l'aide explique que la chronique publiée est un récit. Le réglage
de dépannage `SCRIBE_KEEP_AUDIO=true` y est signalé. Le texte vit dans `recorder/src/commands/help.js`,
à mettre à jour quand le comportement du Scribe change.

## Fonctionnement technique

```
          pendant la partie                              la nuit (cron)
┌────────────────────────────────┐            ┌──────────────────────────────────────┐
│ recorder (Node.js)             │            │ transcriber (Python)                 │
│ /ecoute-debut → rejoint le     │  data/     │ faster-whisper sur chaque fichier    │
│ salon, demande l'accord, un    │ ─────────▶ │ → répliques triées par heure         │
│ fichier Ogg par prise de       │ sessions/  │ → chronique Markdown                 │
│ parole des joueurs d'accord    │ accords    │ → récit par un modèle local (option) │
│ /ecoute-fin ou 30 min de       │            │ → publication : fil, forum, message  │
│ silence → session.json         │            │ → suppression de l'audio             │
└────────────────────────────────┘            └──────────────────────────────────────┘
```

- **Personne n'est enregistré sans son accord** : chaque joueur répond une fois, par un
  bouton ; sans réponse, sa voix n'est même pas reçue (voir « Demande d'accord »).

- **Savoir qui parle est gratuit** : Discord envoie un flux audio séparé pour chaque personne.
- **Transcription par lots** : Whisper traite toujours des fenêtres de 30 secondes, donc une
  prise de parole de 1 seconde coûte autant que 30. Les prises de parole d'un même joueur sont
  collées bout à bout (lots de 5 minutes au plus), puis chaque phrase est remise à sa vraie heure.
- **Pourquoi deux langages ?** Discord chiffre l'audio de bout en bout (protocole DAVE) depuis
  mars 2026. En Node.js, `@discordjs/voice` sait déjà le déchiffrer à la réception ; en Python,
  la prise en charge n'existe encore que dans des corrections non publiées. L'enregistreur reste
  donc volontairement minuscule, et toute la logique métier est en Python.
- Les deux services ne communiquent que par le dossier `data/` (voir « Contrat de données »).

## Installation

### 1. Créer le bot sur Discord

1. Sur le portail développeur Discord, créer une application « Le Scribe », onglet **Bot** :
   copier le jeton. Aucune intention privilégiée n'est nécessaire.
2. Onglet **OAuth2** : inviter le bot avec les portées `bot` et `applications.commands`, et les
   permissions **Voir les salons**, **Se connecter**, **Envoyer des messages**. Pour publier
   en fil dans un salon texte, ajouter **Créer des fils publics** (inutile pour un forum).
3. Dans le salon où publier les chroniques (un salon texte comme `#rp-écrit`, ou un forum
   comme `#chroniques`) : **Modifier le salon → Intégrations → Webhooks → Nouveau
   webhook**, puis copier son adresse (voir « Publication sur Discord »).

### 2. Configurer

```bash
cp .env.example .env
# Renseigner au minimum DISCORD_TOKEN, DISCORD_GUILD_ID et SCRIBE_WEBHOOK_URL
mkdir -p data models && sudo chown 1000:1000 data models   # les conteneurs tournent avec l'identifiant 1000
```

Sur une Raspberry Pi, mieux vaut tout placer sur un SSD plutôt que sur la carte SD (écritures
continues pendant les parties, modèle de 1,5 Go) : le plus simple est de cloner le dépôt
directement sur le SSD. Sinon, `SCRIBE_DATA_PATH` et `SCRIBE_MODELS_PATH` dans `.env` permettent
de placer les données ailleurs que dans le projet. Le disque doit être en ext4 : avec exFAT ou
NTFS, les droits Linux (`chown`) ne s'appliquent pas et les conteneurs ne pourront pas écrire.

Optionnel mais très utile : un glossaire des noms propres de la campagne dans
`data/glossaire.txt`, un terme par ligne (les lignes en `#` sont des commentaires). Whisper
l'utilise pour mieux orthographier les lieux et les personnages.

```text
# Personnages joueurs
Tharaxus
Harmo
# Lieux
Luskan
Padhiver
```

**Whisper n'en lit qu'une quarantaine de noms** : son texte d'amorce est limité à 223 jetons
(un nom inventé en coûte 3 à 6). Le transcripteur prend donc **les premiers termes du
fichier**, autant qu'il en tient, et le journal indique à partir de quel terme le reste est
ignoré. Pour en tirer le meilleur :

- en haut, les noms les plus prononcés à la table pendant la campagne en cours ;
- un seul exemplaire de chaque mot : « Lift », « Corlyn » et « Sang-de-Feu » suffisent, inutile
  d'ajouter « Lift Corlyn » ou « Lift Sang de Feu » ;
- seulement des noms inventés ou rares : Whisper connaît déjà « Quartier », « Temple » ou
  « Garde » ; « Temple de Sune » se réduit à « Sune » ;
- la version anglaise d'un nom seulement si la table l'utilise ;
- pas de mots courts qui sont aussi des mots courants (« Nos », « Dan »), que Whisper
  risquerait de mettre partout.

Pour vérifier ce que Whisper retiendra (charge le modèle, une quinzaine de secondes) :

```bash
docker compose run --rm --entrypoint scribe-glossary transcriber
```

### 3. Lancer

```bash
docker compose up -d --build recorder       # l'enregistreur, à laisser tourner
docker compose build transcriber            # construit l'image du transcripteur
```

#### Télécharger le modèle

Le passage de nuit fonctionne hors ligne (aucune dépendance au réseau ni à Hugging Face) :
le modèle choisi dans `SCRIBE_WHISPER_MODEL` doit donc être téléchargé une fois à l'avance,
et à nouveau à chaque changement de modèle :

```bash
docker compose run --rm --entrypoint python transcriber -c "
from faster_whisper import WhisperModel
WhisperModel('large-v3-turbo', device='cpu', compute_type='int8'); print('Modèle prêt')"
```

Aucun compte ni jeton Hugging Face n'est nécessaire : les modèles utilisés sont publics.
L'avertissement « unauthenticated requests » qui s'affiche au téléchargement est sans
conséquence.

Passage de nuit, par exemple à 1 h du matin pour des parties qui finissent vers minuit
(`crontab -e`) :

```cron
0 1 * * * /chemin/vers/GrimoireDesDestineScribe/scripts/passage-de-nuit.sh >> /chemin/vers/GrimoireDesDestineScribe/data/transcriber.log 2>&1
```

Le script `scripts/passage-de-nuit.sh` ne fait rien s'il n'y a aucune session à transcrire.
Sinon, il arrête les conteneurs listés dans `SCRIBE_PAUSE_CONTAINERS` pour libérer la mémoire
(par exemple `minecraft`), transcrit et publie, puis les relance, même si la transcription a
échoué. Il accepte les mêmes options que le transcripteur, par exemple `--dry-run`.

La durée n'est pas un problème si la chronique est lue le lendemain : un passage peut
durer plus de 10 heures. Deux protections le permettent :

- un verrou empêche un second passage de démarrer tant que le premier tourne ;
- le transcripteur tourne en priorité basse : il n'utilise le processeur que quand rien
  d'autre n'en a besoin, et ne ralentit ni Foundry, ni Jellyfin, ni l'enregistrement
  d'une nouvelle partie.

## Utilisation

| Commande | Effet |
|---|---|
| `/ecoute-debut` | Le Scribe rejoint ton salon vocal et l'annonce publiquement, avec la demande d'accord : tu deviens responsable de l'écoute |
| `/ecoute-debut conserver:True` | Pareil, mais l'audio des joueurs qui l'acceptent est conservé dans `data/enregistrements/` après la transcription |
| `/ecoute-fin` | Arrête l'écoute et sauvegarde la session (réservé à celui qui l'a lancée) |
| `/ecoute-statut` | Durée, lanceur, joueurs enregistrés ou non, nombre de prises de parole (visible par toi seul) |
| `/ecoute-accord` | Voir ou changer ton accord, à tout moment (visible par toi seul) |
| `/ecoute-aide` | Ce que fait le Scribe, ce qu'il ne fait jamais, tes choix et ses limites (visible par toi seul, avec ton choix actuel) |
| `/ecoute-aide partager:True` | La même aide, montrée à toute la table |

Une seule écoute à la fois par serveur, sous la responsabilité du joueur qui l'a lancée :

- lui seul peut l'arrêter avec `/ecoute-fin`, ainsi que les modérateurs qui ont la
  permission « Déplacer des membres » (ils peuvent de toute façon sortir le bot du salon) ;
- personne d'autre ne peut la relancer tant qu'elle tourne ;
- s'il quitte le salon vocal, ou passe dans un autre, l'écoute s'arrête après
  `SCRIBE_OWNER_GRACE_SECONDS` secondes (60 par défaut), sauf s'il revient entre-temps.

L'écoute s'arrête aussi toute seule après `SCRIBE_INACTIVITY_MINUTES` minutes sans personne
qui parle, si le bot est sorti du salon, ou si le conteneur est arrêté (la session en cours
est alors sauvegardée). Avec `SCRIBE_ROLE_ID`, seul ce rôle peut lancer l'écoute.

### Demande d'accord

L'annonce de début d'écoute porte deux boutons, **J'accepte** et **Je refuse**, de la même
couleur pour ne mettre aucun choix en avant :

```text
🎙️ Le Scribe écoute #Taverne, à la demande de Rasta
Pour la chronique, j'ai besoin de ton accord : sans réponse, ta voix n'est pas enregistrée.
Ton choix vaut pour les prochaines parties, et /ecoute-accord permet de le changer à tout moment.
Les fichiers audio sont supprimés après la transcription.
🎙️ Enregistrés : Rasta, Bill
🔇 Non enregistrés : 2 personnes
Arrêt : /ecoute-fin par Rasta, son départ du salon, ou 30 minutes de silence.
[ J'accepte ]  [ Je refuse ]
```

- **Sans réponse, pas d'enregistrement** : le Scribe ne s'abonne même pas au flux audio de
  la personne, rien n'est reçu ni écrit sur le disque.
- **Les refus ne sont jamais nommés** : l'annonce, mise à jour à chaque réponse, arrivée ou
  départ, ne montre que leur nombre. Chaque réponse n'est visible que par celui qui clique.
- **Le choix est retenu** d'une partie à l'autre, dans `data/accords.json`. Les personnes
  présentes qui n'ont jamais répondu sont mentionnées une fois par écoute, y compris celles
  qui arrivent en cours de route.
- **Lancer l'écoute vaut accord** pour celui qui la lance (et, avec `conserver:True`, accord
  pour qu'on garde son audio).
- **Garder l'audio est un second choix** : quand l'écoute est lancée avec `conserver:True`,
  « J'accepte » propose ensuite « Garder aussi mon audio » ou « Supprimer mon audio après la
  transcription ». Seul l'audio des joueurs qui l'acceptent est conservé.
- **Se rétracter est aussi simple que d'accepter**, avec le même bouton ou `/ecoute-accord`,
  et prend effet tout de suite :
  - pendant l'écoute, le micro est ignoré et tout ce qu'il a dit depuis le début de la
    partie est effacé ;
  - les parties pas encore retranscrites sont retranscrites sans lui (le transcripteur relit
    `accords.json` avant de transcrire, puis juste avant de publier) ;
  - son audio déjà conservé est supprimé au passage de nuit suivant ;
  - les chroniques déjà publiées ne changent pas : à supprimer à la main si besoin.

### Commandes utiles du transcripteur

```bash
# Transcrire sans publier : relire et corriger data/sessions/<id>/transcript.md (ou
# recit.md, avec un modèle de langage) à la main…
docker compose run --rm transcriber --dry-run
# … puis le passage suivant publie le fichier tel quel, sans retranscrire
docker compose run --rm transcriber

# Une seule session, journaux détaillés
docker compose run --rm transcriber --session 2026-12-18_19-00-00_123456789 -v
```

Pour forcer une nouvelle transcription, supprimer `transcript.md` dans le dossier de la session ;
pour un nouveau récit seulement, supprimer `recit.md`.
Une session en échec (Discord indisponible, fichier corrompu…) reste en attente et est
retentée au passage suivant ; rien n'est supprimé tant que la publication n'a pas réussi.

### Format de la chronique

La chronique est faite pour être lue, et pour être reprise ensuite par une intelligence
artificielle (correction des noms propres, jeu et hors-jeu, récit) : des tranches horaires
pour s'y retrouver, et chaque intervention avec son heure de début et de fin.

```text
# Chronique du 21/12/2026 — COMPLOT

- Début : 18:07:38
- Fin : 18:43:12
- Durée : 35 min
- Participants : Ohko, McRastas
- Interventions : 214
- Langue : Français
- Modèle de transcription : large-v3-turbo
- Horodatage : horloge commune à toutes les pistes, affiché à la milliseconde ; précision réelle de quelques dixièmes de seconde ; les heures douteuses sont signalées (« Horodatage incertain »)
- Chevauchements : voix détectée sur chaque piste, 0,3 s au moins
- Transcription brute : transcription-brute.json (tout ce que Whisper a produit, sans traitement)
- Contrôle qualité : aucun problème détecté

---

## 18:10 – 18:15

**[18:12:25.120 → 18:12:31.870] Ohko**
Tu as entendu parler de ces histoires d'enfants qui font des blagues ?

**[18:12:31.410 → 18:12:35.030] McRastas**
[Chevauchement avec Ohko : 0,5 s]
Oui, quelques petites blagues de gamins, rien de grave.

**[18:13:40.220 → 18:13:40.220] McRastas**
[Horodatage incertain : durée nulle ; Whisper plaçait un mot hors de son enregistrement]
Alors

**[18:14:02.550 → 18:14:04.100] Ohko**
[Voix détectée, mais non transcrite]
```

**Chronologie.** Toutes les pistes partagent l'horloge du Scribe : chaque enregistrement
porte l'heure de son début, notée à l'arrivée de l'audio. Whisper date chaque mot, et
chaque mot est rendu à l'enregistrement d'où il vient, même quand une phrase de Whisper
déborde sur l'enregistrement suivant, collé dans le même lot. Un mot que Whisper place
dans le silence ajouté entre deux enregistrements revient au plus proche des deux. Les
heures sont affichées à la milliseconde, mais leur précision réelle est de quelques
dixièmes de seconde : c'est celle de Whisper.

Une heure douteuse est signalée par `[Horodatage incertain : …]`, avec la raison :

- `durée nulle` (ou `durée de 40 ms`) : moins d'un dixième de seconde, trop court pour
  un mot prononcé ; Whisper n'a pas su situer ce passage ;
- `datée d'après la phrase entière, sans le détail des mots` : Whisper n'a donné que le
  début et la fin de sa phrase, à une seconde près environ ;
- `Whisper plaçait un mot hors de son enregistrement` : le mot a été ramené au bord de
  son enregistrement ; il a pu être dit un peu avant ou un peu après.

**Interventions.** La parole de chaque joueur est découpée en interventions de 5 à 15
secondes, aux endroits naturels, dans cet ordre de priorité :

1. jamais au milieu d'un mot : Whisper rend « l'aventure » en deux morceaux (« l » puis
   « 'aventure »), comme « peut » et « -être », ou « viens » et « ? » ; ces morceaux
   restent toujours ensemble ;
2. un autre joueur prend la parole pendant une pause : nouvelle intervention, pour garder
   l'ordre réel des échanges ;
3. mais s'il parle par-dessus, sans pause, la phrase n'est pas coupée : c'est un
   chevauchement, signalé ;
4. une pause de plus de 4 secondes sépare toujours (`SCRIBE_MERGE_GAP_SECONDS`) ;
5. à partir de 5 secondes, on coupe à la première fin de phrase ; à partir de 15 secondes,
   à la première virgule ou pause ; une longue phrase sans pause reste entière jusqu'à
   30 secondes.

**Chevauchements.** Ils sont mesurés sur la voix réellement détectée sur la piste de chaque
joueur, silences exclus (détecteur Silero, fourni avec Whisper). Seule l'intervention qui
coupe la parole est marquée, avec le nom de ceux qui parlaient déjà et la durée commune.
Moins de 0,3 s : ignoré. Sans détection de voix, le calcul se fait sur les mots reconnus ;
quand même les mots manquent et que seules les bornes sont connues, le chevauchement est
dit « potentiel ».

**Texte.** C'est celui de Whisper, hésitations comprises : rien n'est reformulé, rien de ce
qui a été dit n'est retiré, aucun mot n'est ajouté. Les défauts connus de Whisper sont
signalés à leur place, jamais effacés en silence :

- `[Phrase probablement inventée par Whisper sur du silence, écartée : « … »]` : les
  phrases de sous-titrage qu'il « entend » dans le silence (Amara.org…) ;
- `[Boucle de Whisper réduite : « … » répété 6 fois]` : le même bout de phrase répété au
  moins 4 fois de suite, gardé une fois ;
- `[Voix détectée, mais non transcrite]` : de la voix sans texte reconnu (parole
  inaudible, rire…), à sa place dans la chronologie ;
- deux mots collés sans espace (« dansDans ») : l'espace est rétabli, et le nombre de
  corrections figure dans le contrôle qualité. Les noms propres à majuscule intérieure
  (« McRastas ») ne sont pas touchés.

La correction des noms propres, la distinction entre jeu et hors-jeu et la reconstitution
du récit relèvent d'un second traitement, avec le contexte de la campagne.

**Transcription brute.** À côté de la chronique, `transcription-brute.json` garde tout ce
que Whisper a produit, sans aucun traitement : chaque mot avec son heure à la
milliseconde et la confiance de Whisper (même un mot placé hors de son enregistrement
garde l'heure que Whisper lui donnait), et la voix détectée sur chaque piste. Elle n'est
jamais publiée.

**Contrôle qualité.** Avant publication, une vérification automatique s'assure qu'aucune
prise de parole n'est perdue, que chaque mot reconnu se retrouve une fois et une seule chez
le bon joueur, que les horodatages sont cohérents, que les chevauchements le sont aussi et
qu'aucune réplique n'est en double. Elle compte aussi les horodatages incertains et les
espaces rétablis. Le résultat est résumé dans l'en-tête et détaillé en fin de chronique ;
les alertes sont aussi écrites dans le journal.

**Réglages** (dans le `.env`) :

- `SCRIBE_BLOCK_MINUTES` : taille des tranches (de 1 à 180 minutes) ; `0` les supprime ;
- `SCRIBE_MERGE_GAP_SECONDS` : pause qui sépare toujours deux interventions (4 par défaut) ;
- `SCRIBE_DETECT_SPEECH` : `false` pour se passer de la détection de voix (chevauchements
  calculés sur les mots, voix non transcrite non signalée).

Ces réglages valent pour les prochaines transcriptions. Pour voir leur effet sur une partie
déjà enregistrée, faire un essai (voir « Retranscrire une session enregistrée ») ; pour
refaire une chronique en attente de publication, supprimer son `transcript.md`.

L'horodatage mot par mot coûte environ 10 à 20 % de calcul en plus ; la détection de voix,
quelques secondes pour toute une partie.

## Récit par un modèle de langage local

Avec un modèle de langage, la chronique publiée n'est plus la transcription mais un récit
de la partie :

- **En bref** : la partie en trois à cinq phrases ;
- **les scènes**, chacune avec son titre et ses heures (« Le marché de Luskan (18:12 –
  18:40) »), racontées au passé, avec quelques répliques marquantes en citation ;
- **À retenir** : personnages rencontrés, lieux, objets, indices, pistes ouvertes ;
- **Hors-jeu** : seulement l'organisation (prochaine partie, règle décidée) ; les
  discussions personnelles sont laissées de côté.

La transcription complète reste dans le dossier de la session, jamais publiée.

**Tout reste à la maison.** Le modèle tourne sur une machine du réseau local : le Scribe
vérifie l'adresse avant chaque récit et refuse toute machine sur internet, même configurée
exprès. C'est ce que promet `/ecoute-aide`.

**Garde-fous.** La partie est découpée en passages, chacun avec la fin du précédent pour
garder le fil ; une scène qui continue garde son titre. Les répliques citées doivent se
retrouver mot pour mot dans la transcription, sinon elles sont écartées. Les noms propres
que le modèle n'a lus nulle part (ni transcription, ni contexte, ni glossaire) sont
signalés en fin de récit. Si le modèle ne répond pas, **rien n'est publié** : la session
attend la nuit suivante (le récit se refait sans relancer Whisper).

### Installer un serveur de modèles

Le Scribe parle le format de requête commun à trois serveurs ; l'adresse finit par `/v1` :

| Serveur | Adresse habituelle | Remarque |
|---|---|---|
| [LM Studio](https://lmstudio.ai/) | `http://<machine>:1234/v1` | application de bureau, onglet serveur ; activer l'accès depuis le réseau local |
| [Ollama](https://ollama.com/) | `http://<machine>:11434/v1` | `OLLAMA_HOST=0.0.0.0` pour l'ouvrir au réseau local |
| llama.cpp (`llama-server`) | `http://<machine>:8080/v1` | le plus léger, en ligne de commande |

Un ordinateur avec une carte graphique fait le récit d'une partie de 3 heures en quelques
minutes. Sans carte graphique, un mini PC récent met plutôt de l'ordre d'une heure avec un
modèle de 8 milliards de paramètres (à mesurer). Sur la Raspberry Pi 5, seuls de petits
modèles tiennent, lentement, et le récit s'en ressent : mieux vaut une autre machine.
Côté modèle, un modèle de 4 à 24 milliards de paramètres à l'aise en français, en version
quantifiée sur 4 bits, selon la mémoire de la carte graphique : à peu près 6 Go pour Gemma 3
4B, 10 Go pour Gemma 3 12B, 16 Go pour Mistral Small 24B. **Évite les modèles à
« réflexion »** (Qwen 3, DeepSeek R1…) : ils réfléchissent longuement avant d'écrire, et
cette réflexion peut prendre toute la place de la réponse ; le Scribe le signale alors
dans le journal. `scribe-relecture` permet de comparer plusieurs modèles (voir plus bas).

**`<machine>`, c'est l'ordinateur qui fait tourner le serveur de modèles**, pas la Raspberry
Pi : son adresse sur le réseau local (LM Studio l'affiche une fois l'accès au réseau local
activé). Depuis la Raspberry Pi, cette commande vérifie qu'elle le joint, et donne le nom
exact du modèle (champ `"id"`) :

```bash
curl -m 5 http://<machine>:<port>/v1/models
```

- refus immédiat (« Could not connect … after 0 ms ») : la machine répond, mais aucun
  serveur n'écoute sur ce port pour le réseau (serveur arrêté, ou ouvert à son ordinateur
  seul) ;
- rien au bout de 5 secondes : machine éteinte, ou pare-feu qui bloque le port (sous
  Windows, autoriser LM Studio pour les réseaux privés).

Pour que l'adresse de l'ordinateur ne change pas, la réserver dans la box. Le Scribe donne
les mêmes pistes dans son journal quand il ne joint pas le serveur.

Serveur lancé sur la machine du Scribe elle-même : le conteneur la joint par
`http://host.docker.internal:<port>/v1` (déjà prévu dans `docker-compose.yml`), jamais par
`localhost`, qui désigne le conteneur ; le serveur doit alors écouter au-delà de sa machine
(Ollama : `OLLAMA_HOST=0.0.0.0`).

**La fenêtre de contexte compte.** C'est la quantité de texte que le modèle lit d'un coup.
Ollama la règle par défaut à 4 096 jetons ; le Scribe découpe donc la partie en passages
de quelques minutes. Avec une fenêtre plus grande, les passages sont plus longs et le récit
plus suivi : régler le serveur (Ollama : `OLLAMA_CONTEXT_LENGTH=8192` ; LM Studio :
« Context Length » au chargement du modèle ; llama.cpp : `-c 8192`), puis indiquer la même
valeur dans `SCRIBE_NARRATION_CONTEXT_TOKENS`. Jamais plus que le réglage du serveur : il
couperait le texte sans prévenir.

### Configurer

Dans le `.env` :

```bash
SCRIBE_NARRATION_URL=http://192.168.1.20:1234/v1   # vide : pas de récit, transcription publiée
SCRIBE_NARRATION_MODEL=gemma-3-12b                 # le nom du modèle tel que le serveur le connaît
SCRIBE_NARRATION_CONTEXT_TOKENS=4096               # la fenêtre réglée sur le serveur
# SCRIBE_NARRATION_TIMEOUT_SECONDS=900             # attente maximale par demande
# SCRIBE_NARRATION_API_KEY=                        # seulement si le serveur en demande une
```

Puis, dans `data/campagne.md`, le contexte de la campagne, librement, en quelques lignes :
qui est le meneur, qui joue quel personnage, les noms importants, le ton voulu. Le modèle
s'en sert pour écrire le nom des personnages plutôt que les pseudos, et pour comprendre
que le meneur fait parler les personnages non joueurs. Au-delà de 4 000 caractères, seul
le début est lu.

```text
Campagne : Les Brumes de Luskan (Royaumes oubliés)
Meneur : Rasta, qui fait parler tous les personnages non joueurs.
Ohko joue Tharaxus, demi-orque guerrier, impulsif.
Bill joue Harmo, halfelin roublard.
Ton : récit sobre, au passé.
```

Le glossaire (`data/glossaire.txt`) sert aussi : le modèle y trouve l'orthographe des noms.

### Essayer et régler

```bash
# Refaire le récit d'une session, sans relancer Whisper ni rien publier
scripts/relecture.sh 2026-12-21_17-07-38_1241702818893660221
# Le même avec un autre modèle, pour comparer
scripts/relecture.sh -e SCRIBE_NARRATION_MODEL=mistral-small-3.2 2026-12-21_17-07-38_1241702818893660221
```

Le récit part de la transcription brute de la session, ou à défaut de celle de son dernier
essai : il ne faut que le temps du modèle. Il est écrit dans
`data/essais/<session>_<modèle Whisper>.recit-<modèle>.md` ; les récits de plusieurs modèles
se comparent côte à côte. `scripts/essai.sh` écrit lui aussi le récit, à côté de la
chronique d'essai, quand un modèle est configuré.

Pour relire le récit d'une vraie session avant publication : `--dry-run` (voir « Commandes
utiles du transcripteur ») écrit `recit.md` dans le dossier de la session ; on peut le
retoucher, et le passage suivant le publie tel quel.

## Publication sur Discord

Le salon de publication est celui du webhook (`SCRIBE_WEBHOOK_URL`) : pour en changer, on
crée un webhook dans l'autre salon et on remplace l'adresse. La forme de la publication se
règle avec `SCRIBE_PUBLISH_MODE` :

| Valeur | Salon | Ce qui est publié |
|---|---|---|
| `auto` (par défaut) | n'importe lequel | le Scribe regarde le type du salon et choisit parmi les suivants |
| `forum` | forum (ou média) | un post par partie, titré « Chronique du 21/12/2026 — COMPLOT » |
| `fil` | texte (ou annonces) | un message dans le salon, puis un fil ouvert sous lui par le bot |
| `fichier` | n'importe lequel | un seul message, avec le fichier joint |

Le premier message porte le fichier joint et le début : l'en-tête et « En bref » pour un
récit, un court résumé pour une transcription. Dans le post ou le fil, les messages
suivants portent le récit, découpé à la frontière des scènes (2 000 caractères au plus par
message, plusieurs scènes courtes par message), sans notification ni aperçu de lien.
Une transcription, trop longue pour être publiée message par message, reste en pièce jointe.

- Le mode `fil` a besoin du jeton du bot (`DISCORD_TOKEN`, déjà dans le `.env`) et de la
  permission **Créer des fils publics**. Sans elle, le Scribe publie le premier message
  avec le fichier joint et l'écrit dans le journal.
- `auto` demande le type du salon à Discord avec le jeton du bot ; sans jeton, il essaie le
  forum, puis se contente d'un seul message.
- Une publication coupée en route (Discord indisponible) reprend au passage suivant là où
  elle s'était arrêtée, sans doublon : l'avancement est noté dans `publication.json`.
- Aucune mention n'est jamais déclenchée, même si un pseudo ou le texte en contient.

## Choix du modèle Whisper (Raspberry Pi 5)

Mesuré avec le banc d'essai ci-dessous : un texte de 175 mots lu dans Discord (55 s), sur
une Raspberry Pi 5 à 4 Go, faisceau de 1.

| `SCRIBE_WHISPER_MODEL` | Erreurs par mot | Calcul / durée audio | Mémoire maximale |
|---|---|---|---|
| **`large-v3-turbo`** (par défaut) | **10,9 %** | 1,29× | 1,7 Go |
| `fr-distil-dec4` (affiné pour le français) | 17,1 % | 1,34× | 1,6 Go |
| `small` | 24,0 % | **0,70×** | **0,8 Go** |
| `medium` (faisceau de 5) | non mesuré | environ 3× | 2,5 Go |

- `large-v3-turbo` est le meilleur compromis. Une partie de 3 heures demande environ 2 à
  3 heures de calcul : il tient dans la nuit.
- Avec 4 Go de mémoire, il ne tient pas à côté de Minecraft : renseigner
  `SCRIBE_PAUSE_CONTAINERS=minecraft` pour que le passage de nuit l'arrête le temps de la
  transcription. Sans cela, la Pi manque de mémoire et redémarre en pleine transcription.
- `small` est la solution de repli si la mémoire manque.
- Le faisceau (`SCRIBE_WHISPER_BEAM_SIZE`) pèse beaucoup sur la vitesse : l'écriture du
  texte est la partie la plus lente sur processeur.

Un refroidissement actif est indispensable pour garder les performances de la Pi.

### Comparer les modèles sur un texte lu

1. Écrire un texte de 2 à 3 minutes de lecture dans `data/texte.txt`, avec des noms de la
   campagne, des chiffres et un peu de dialogue.
2. Le lire dans un salon vocal, entre `/ecoute-debut` et `/ecoute-fin` : on teste ainsi la
   vraie qualité audio de Discord.
3. Lancer le banc d'essai (chaque modèle tourne à part, l'un après l'autre) :

```bash
docker compose run --rm --entrypoint scribe-benchmark transcriber \
  --session <dossier de la session> --reference /data/texte.txt \
  --models small large-v3-turbo /models/fr-distil-dec4/ctranslate2
```

Résultat : temps de calcul, rapport calcul / durée audio, mémoire maximale et taux
d'erreur par mot de chaque modèle. Le texte obtenu par chacun est écrit dans
`data/benchmark-<modèle>.txt`.

À partir de 3 modèles, une ligne « vote » s'ajoute : pour chaque mot, on garde celui
qu'une majorité de modèles a entendu (le premier de `--models` tranche les égalités). Son
temps de calcul est la somme de ceux des modèles. Le vote se calcule aussi après coup, en
quelques secondes, sur des transcriptions déjà faites :

```bash
docker compose run --rm --entrypoint scribe-vote transcriber \
  --reference /data/texte.txt \
  /data/benchmark-large-v3-turbo.txt /data/benchmark-fr-distil-dec4.txt /data/benchmark-small.txt
```

Mesuré sur le texte lu : `large-v3-turbo` seul 10,9 %, vote des trois modèles ci-dessus
11,4 %. Le vote ne vaut donc rien ici : les modèles butent sur les mêmes mots, et `small`
fait perdre des votes. Il n'aide que si les modèles se trompent à des endroits différents.

Modèles affinés pour le français (format faster-whisper dans un sous-dossier
`ctranslate2`), à télécharger une fois puis à désigner par leur chemin :

```bash
docker compose run --rm --entrypoint python transcriber -c "
from huggingface_hub import snapshot_download
snapshot_download('bofenghuang/whisper-large-v3-french-distil-dec4',
                  local_dir='/models/fr-distil-dec4', allow_patterns='ctranslate2/*')"
# puis, pour l'utiliser : SCRIBE_WHISPER_MODEL=/models/fr-distil-dec4/ctranslate2
```

## Bien entendre les joueurs

Ce que fait le Scribe :

- **Pauses rétablies** : Discord n'envoie rien quand quelqu'un se tait. Sans correction, les
  silences entre les phrases disparaîtraient et la parole serait collée bout à bout.
  L'enregistreur réinsère ces pauses d'après l'heure d'arrivée des paquets.
- **Volume mis à niveau** : avant la transcription, chaque prise de parole est ramenée à
  -20 dB (gain d'au plus 20 dB, jamais de saturation). Le journal du transcripteur indique
  le volume d'origine de chaque joueur : un micro bien plus faible que les autres s'y repère.
  Désactivable avec `SCRIBE_NORMALIZE_VOLUME=false`.

Ce qui se règle côté joueurs et dans Discord, par ordre d'importance :

1. **Un casque pour chaque joueur**, micro proche de la bouche : sans casque, le micro capte
   la voix des autres sortant des haut-parleurs, et le Scribe l'attribue à ce joueur.
2. **Appuyer pour parler** : allonger le délai de relâchement (Paramètres utilisateur, Voix
   et vidéo) à environ 250 ms, sinon la fin des mots est coupée.
3. **Détection de la voix** : si la sensibilité automatique coupe le début des phrases,
   régler le seuil à la main, un peu plus bas.
4. **Débit binaire du salon vocal** (Modifier le salon, puis Débit binaire) : le maximum
   autorisé par le serveur (64 kbit/s par défaut, 96 sans boost, 128 et plus avec les
   boosts). Petit gain seulement : dès 64 kbit/s, la voix est déjà de très bonne qualité.

Pour mesurer l'effet d'un réglage : relire le même texte et relancer le banc d'essai
(section précédente), avec et sans le réglage. Par exemple, sans mise à niveau du volume :
`docker compose run --rm -e SCRIBE_NORMALIZE_VOLUME=false --entrypoint scribe-benchmark transcriber …`

## Conserver des enregistrements

Pour refaire des essais sur de vraies parties (nouveaux modèles, nouveaux réglages), des
sessions peuvent être conservées dans `data/enregistrements/`. Rien de ce dossier n'est
jamais publié, et les essais (voir plus bas) comme le banc d'essai y cherchent aussi les
sessions.

- **Au lancement** : `/ecoute-debut conserver:True`. L'annonce publique le précise, et chaque
  joueur choisit pour son propre audio (voir « Demande d'accord »). Après publication de la
  chronique, l'audio des joueurs qui l'ont accepté est déplacé dans `enregistrements/`, celui
  des autres est supprimé. En cas de problème lors du déplacement (disque plein…), l'audio
  est laissé en place, jamais supprimé.
- **Après coup**, pour une session encore dans `sessions/` avec son audio (copie,
  l'original continue son traitement normal) :

```bash
docker compose run --rm --entrypoint scribe-archive transcriber <session>
docker compose run --rm --entrypoint scribe-archive transcriber --list
```

La copie après coup respecte aussi les choix : seul l'audio des joueurs qui ont accepté
qu'on le garde est copié.

Place occupée : environ 50 à 100 Mo par partie de 3 heures, selon le débit du salon et le
temps de parole. Pour libérer de la place, supprimer le dossier de la session dans
`data/enregistrements/`. Le seul effacement automatique dans ce dossier concerne l'audio d'un
joueur qui refuse ensuite d'être enregistré. Un joueur qui veut seulement retirer son audio
déjà conservé, sans refuser l'enregistrement, le demande au meneur.

### Retranscrire une session enregistrée (essai)

Pour voir ce que donnerait un autre modèle, un nouveau glossaire ou d'autres tranches sur
une vraie partie, `scripts/essai.sh` retranscrit une session qui a encore son audio,
conservée ou en attente. La chronique est écrite dans `data/essais/<session>_<modèle>.md`,
exactement comme elle serait publiée, mais **rien n'est publié** et la chronique de la
session n'est pas touchée : on peut recommencer autant de fois qu'on veut.

```bash
# Sessions qui ont encore leur audio
scripts/essai.sh --list

# Essai avec les réglages du .env (-v : chaque phrase dès qu'elle est reconnue)
scripts/essai.sh 2026-12-21_17-07-38_1241702818893660221 -v

# Le même essai avec un réglage changé, le temps de l'essai seulement
scripts/essai.sh -e SCRIBE_WHISPER_MODEL=small 2026-12-21_17-07-38_1241702818893660221
scripts/essai.sh -e SCRIBE_BLOCK_MINUTES=10 2026-12-21_17-07-38_1241702818893660221

# Lire le résultat
less data/essais/2026-12-21_17-07-38_1241702818893660221_large-v3-turbo.md
```

Le nom du fichier contient le modèle : les essais de plusieurs modèles se comparent côte à
côte. Pour tester un glossaire, modifier `data/glossaire.txt`, puis relancer l'essai.

Comme le passage de nuit, le script arrête les conteneurs de `SCRIBE_PAUSE_CONTAINERS`
pendant le calcul (et les relance, même en cas d'échec ou de Ctrl+C), et un seul calcul
tourne à la fois. Un essai dure autant que la transcription de nuit, soit 2 à 3 heures
pour une partie de 3 heures avec `large-v3-turbo` : mieux vaut le lancer en journée, car
un essai encore en cours à l'heure du passage de nuit décale celui-ci au lendemain.

Les refus s'appliquent aussi aux essais : la voix d'un joueur qui a refusé d'être
enregistré n'est jamais retranscrite.

## Confidentialité

Enregistrer des voix est un traitement de données personnelles (règlement général sur la
protection des données), et enregistrer quelqu'un à son insu est puni par le Code pénal
(article 226-1). Le Scribe est construit pour que l'accord soit libre, précis, éclairé et
donné par un geste clair :

- chaque début d'écoute est annoncé publiquement, avec la demande d'accord ;
- sans réponse, personne n'est enregistré : l'absence de refus ne vaut pas accord ;
- `data/accords.json` garde l'historique daté de chaque choix : c'est la preuve que
  l'accord a été donné, et quand ;
- se rétracter est aussi simple que d'accepter, et efface ce qui n'est pas encore publié ;
- l'audio est supprimé dès que la chronique est publiée, sauf celui des joueurs qui ont
  accepté qu'on le garde pour une partie lancée avec `conserver:True` ;
- la transcription brute (`transcription-brute.json`) et les chroniques d'essai ne sont
  jamais publiées ; celles qui contiennent la voix d'un joueur qui refuse ensuite d'être
  enregistré sont supprimées au passage de nuit suivant ;
- avec le récit, la transcription (`transcript.md`) n'est plus publiée non plus : elle est
  supprimée avec le récit local et les récits d'essai quand un joueur refuse ensuite ;
- le modèle de langage tourne sur le réseau local : le Scribe refuse toute adresse sur
  internet, le texte des parties ne quitte jamais la maison ;
- **pour un joueur mineur, l'accord doit venir de ses parents** : le bouton ne suffit pas,
  le meneur le recueille à part avant la première partie ;
- prévenir les joueurs avant la première partie reste une bonne pratique : le bouton
  confirme un accord, il ne remplace pas l'explication ;
- le dossier `data/` n'est jamais versionné (voir `.gitignore`).

`SCRIBE_KEEP_AUDIO=true` (réglage de dépannage) laisse l'audio en place après publication,
pour tous les joueurs : à réserver aux essais entre personnes d'accord.

## Contrat de données

Format partagé entre `recorder/src/recording/storage.js` (et `recorder/src/consent/registry.js`
pour `accords.json`) et `transcriber/src/scribe_transcriber/storage/`.
Toute modification se fait des deux côtés, en augmentant `schema_version`.

```
data/                                      ou SCRIBE_DATA_PATH
├── glossaire.txt                          optionnel
├── accords.json                           choix des joueurs, écrit par l'enregistreur
├── campagne.md                            optionnel : contexte de campagne pour le récit
├── essais/                                chroniques et récits d'essai (scribe-essai, scribe-relecture)
├── sessions/<AAAA-MM-JJ_HH-MM-SS>_<idSalon>/
│   ├── audio/<idUtilisateur>/<débutEnMs>.ogg   une prise de parole (Opus dans Ogg)
│   ├── session.json                            écrit à la fin par l'enregistreur
│   ├── transcript.md                           la transcription mise en page
│   ├── transcription-brute.json                tout ce que Whisper a produit (jamais publiée)
│   ├── recit.md                                le récit du modèle de langage (publié s'il existe)
│   ├── publication.json                        avancement d'une publication en plusieurs messages
│   └── .published                              chronique publiée
└── enregistrements/<même nom>/                  sessions conservées (même contenu, sans .published)
```

`session.json` (version 1) :

```json
{
  "schema_version": 1,
  "session_id": "2026-12-18_19-00-00_123456789",
  "guild_id": "…",
  "channel_id": "123456789",
  "channel_name": "Taverne",
  "text_channel_id": "…",
  "started_by": "…",
  "started_at": "2026-12-18T19:00:00.000Z",
  "ended_at": "2026-12-18T22:12:00.000Z",
  "end_reason": "command | inactivity | disconnected | owner-left | shutdown",
  "participants": { "idUtilisateur": "Pseudo sur le serveur" },
  "keep_audio": false,
  "not_recorded": 2,
  "keep_audio_users": ["idUtilisateur"]
}
```

`keep_audio`, `not_recorded` et `keep_audio_users` sont facultatifs : absents des sessions
plus anciennes, ils valent `false`, `0` et « tous les joueurs ». C'est pourquoi leur ajout
n'a pas changé `schema_version`. `end_reason` vaut `owner-left` quand le joueur qui a lancé
l'écoute a quitté le salon.

- `participants` ne contient que les joueurs enregistrés ;
- `not_recorded` compte les personnes présentes sans accord (refus ou pas de réponse) ;
- `keep_audio_users` liste les joueurs qui acceptent qu'on garde leur audio.

Le transcripteur réécrit ces trois champs quand un joueur se rétracte avant la publication :
il le retire de `participants` et de `keep_audio_users`, et l'ajoute à `not_recorded`.

`accords.json` (version 1), écrit par l'enregistreur à chaque réponse :

```json
{
  "schema_version": 1,
  "users": {
    "idUtilisateur": {
      "name": "Pseudo au moment du dernier choix",
      "record": true,
      "keep_audio": false,
      "history": [
        { "at": "2026-12-23T15:00:00.000Z", "record": true, "keep_audio": false, "via": "bouton" }
      ]
    }
  }
}
```

`record` et `keep_audio` donnent le dernier choix, qui seul compte ; `history` garde tous les
choix, datés, avec leur origine (`bouton`, `lancement de l'écoute`). Un joueur absent du
fichier n'a jamais répondu. Un fichier illisible empêche l'enregistreur de démarrer et le
transcripteur de traiter les sessions : mieux vaut s'arrêter que risquer d'enregistrer ou de
publier quelqu'un qui a refusé.

Une session sans `session.json` est en cours d'enregistrement : le transcripteur l'ignore.

## Développement

```bash
# Enregistreur
cd recorder && npm install && npm test && npm run check

# Transcripteur
cd transcriber
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check . && ruff format --check .
```

### Organisation du code

Le code est rangé **par fonctionnalité** : un dossier par sujet, pas un dossier par type de
fichier. Pour modifier la demande d'accord, on va dans `consent/` et `commands/consent.js` ;
pour la mise en page de la chronique, dans `chronicle/`.

```
recorder/src/                      Node.js : pendant la partie
├── index.js                       connexion à Discord, aiguillage des événements
├── config.js                      réglages (variables d'environnement)
├── commands/                      ce que voient les joueurs
│   ├── index.js                   aiguillage : une commande par fichier
│   ├── start.js, stop.js,         /ecoute-debut, /ecoute-fin,
│   │   status.js, consent.js      /ecoute-statut, /ecoute-accord et ses boutons
│   ├── help.js                    /ecoute-aide : ce que fait le Scribe, ses limites
│   ├── listening.js               écoutes en cours (une par serveur) et leur annonce
│   ├── voice-states.js            arrivées et départs dans le salon
│   ├── messages.js, buttons.js    textes et boutons
├── recording/                     l'écoute elle-même
│   ├── session.js                 une session : abonnements audio, session.json
│   ├── ogg-opus-writer.js         emballage Ogg des paquets Opus
│   ├── pauses.js                  silences réinsérés entre les phrases
│   ├── ownership.js               qui peut arrêter l'écoute
│   └── storage.js                 dossier data/sessions/
└── consent/registry.js            accords des joueurs (data/accords.json)

transcriber/src/scribe_transcriber/   Python : la nuit
├── __main__.py                    python -m scribe_transcriber (passage de nuit)
├── config.py, models.py           réglages, structures de données partagées
├── text.py                        recollage des mots de Whisper (« l » + « 'aventure »)
├── pipeline.py                    enchaînement : session → chronique publiée
├── storage/                       dossier data/ : sessions, enregistrements, accords
├── audio/                         lecture, volume, regroupement en lots
├── transcription/                 Whisper, texte d'amorce, nettoyage du texte
├── chronicle/                     ordre de la conversation, Markdown, publication
├── narration/                     récit par un modèle de langage local
├── bench/                         mesures pour choisir un modèle
└── commands/                      une commande par fichier (scribe-archive, scribe-essai…)

scripts/                           sur la Pi, à la main ou par cron
├── passage-de-nuit.sh             transcrire et publier les sessions en attente
├── essai.sh                       retranscrire une session sans rien publier
├── relecture.sh                   refaire le récit d'une session, sans Whisper ni publication
└── commun.sh                      verrou, conteneurs mis en pause, journal
```

Les règles qui guident ce découpage :

- **Les dépendances vont dans un seul sens**, des commandes vers le cœur :
  `commands → pipeline → storage, audio, transcription, chronicle, narration → models, text,
  config`.
  Un module du bas ne connaît pas ceux du haut : `storage` ignore tout de Whisper,
  `recording/` ne sait pas qu'il existe des boutons. Chaque morceau se teste seul.
- **Une commande est une fine couche** : elle lit les arguments ou l'interaction Discord,
  appelle le reste du code et affiche le résultat. Le travail se fait ailleurs, là où les
  tests peuvent l'appeler directement.
- **Chaque paquet Python a une façade** (`__init__.py`) qui liste ce qu'il offre
  (`__all__`) : le reste du code importe `from scribe_transcriber.storage import
  load_session` sans savoir dans quel fichier se trouve la fonction.
- **Les dépendances sont passées en paramètre** plutôt que cachées dans des variables
  globales : les commandes Discord reçoivent un « contexte » (réglages, accords, écoutes
  en cours), les fonctions Python une fonction de lecture audio. Les tests y glissent
  des faux (faux Whisper, fausse connexion vocale).
- **Les noms des commandes ne dépendent pas des fichiers** : ils sont déclarés dans
  `pyproject.toml` (`[project.scripts]`), on peut déplacer un fichier sans changer ce qu'on
  tape.

## Prochaines étapes

- [x] Mise au propre par un modèle de langage local (séparer le jeu du hors-jeu, style narratif)
- [x] Publication en plusieurs messages dans un fil, en plus du fichier joint
- [ ] Continuité d'une partie à l'autre : donner au modèle le résumé de la partie précédente
- [x] Réduction des répétitions en boucle que Whisper produit parfois (signalée par une note)

## Licence

GPL-3.0, voir [LICENSE](LICENSE).
