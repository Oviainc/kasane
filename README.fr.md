# Kasane — Paiement en Double Arrêté

![Kasane](docs/banner.svg)

Un sentinelle des paiements en double et des crédits non
appliqués pour les comptes fournisseurs (IDÉE n° 32 du programme
d'idées de revenus OVIA). L'équipe des comptes fournisseurs d'un
acheteur paie des milliers de factures de fournisseurs par année
sans aucune seconde lecture avant que l'argent parte. Kasane
lit le grand livre des comptes à payer, compare chaque facture à
toutes les autres, et signale les fuites : la même facture saisie
deux fois, la facture déjà payée deux fois, et la note de crédit
fournisseur émise mais jamais appliquée. Il produit les deux
artefacts dont une récupération a besoin : un **registre daté**
avec les enregistrements exacts derrière chaque constat, et un
**brouillon de pack de récupération** avec une action par
fournisseur signalé, prêt pour une approbation.

Bibliothèque standard Python uniquement. Local seulement — CSV en
entrée, fichiers en sortie, rien n'est envoyé nulle part.

## Ce qui est signalé

| Constat | Règle |
|---|---|
| Doublon exact | Même fournisseur, numéro de facture et montant au cent près, après normalisation |
| Quasi-doublon (A) | Même fournisseur + même numéro normalisé, montant à 0,05 $ près, dates à moins d'un an — une ressaisie avec un écart d'arrondi de taxe |
| Quasi-doublon (B) | Même fournisseur + même bon de commande non vide, numéros différents, montant à 0,05 $ près, dates à moins de 45 jours — réémise sous un nouveau numéro |
| Crédit non appliqué | Une note de crédit que l'entrée ne marque pas `applied` |

La normalisation est déterministe et documentée dans
`ap_sentinel/model.py` : les noms de fournisseurs perdent la
casse, les accents, la ponctuation et les suffixes juridiques
(« UNIBEC INC » et « Unibec inc. » correspondent) ; les numéros
de facture perdent les séparateurs, les zéros de tête et un
préfixe d'une lettre quand le reste est numérique (« INV-004521 »
et « 4521 » correspondent). Les abréviations ne sont jamais
développées — « St-Laurent » et « Saint-Laurent » ne sont pas
fusionnés, parce que les développer inventerait une identité que
l'entrée ne prouve pas. Une ligne à montant négatif saisie comme
facture est une note de crédit classée comme facture et est
reclassée en note de crédit ; le registre le dit.

Classification à l'intérieur d'un groupe de doublons :
l'enregistrement légitime est la première copie **payée** quand
une copie a été payée, sinon la copie la plus ancienne. Toute
autre copie est un surplus — un surplus payé est compté **à
récupérer** (l'argent est déjà parti deux fois), un surplus non
payé est compté **arrêté** (encore ouvert ; le payer paierait la
facture deux fois).

Règle des montants : un enregistrement est un surplus dans au
plus un constat — les groupes exacts sont réclamés d'abord, la
correspondance approchée ne travaille que sur ce que la
correspondance exacte a laissé. Les montants ne se comptent
jamais en double, peu importe le nombre de motifs auxquels un
enregistrement correspond.

## Format d'entrée

CSV avec une ligne d'en-tête. Colonnes requises :

```
buyer, vendor, doc_type, invoice_number, po_number, doc_date,
amount, tax, status
```

- `buyer` : l'entreprise à qui appartiennent ces comptes à
  payer ; les lignes sont regroupées par lui (un acheteur par
  fichier est le cas normal).
- `vendor` : nom du fournisseur tel qu'imprimé ; les variantes
  sont attendues et normalisées.
- `doc_type` : `invoice` ou `credit_memo`.
- `invoice_number` : numéro du document tel qu'imprimé ; les
  variantes sont attendues et normalisées.
- `po_number` : peut être vide ; un bon de commande vide ne peut
  simplement pas former de lien de règle (B) — il n'est jamais
  deviné.
- `doc_date` : `AAAA-MM-JJ`.
- `amount` : total du document. Les notes de crédit peuvent être
  enregistrées positives ou négatives ; le signe est normalisé.
- `tax` : portion de taxe ; peut être vide, reportée dans le
  registre telle quelle.
- `status` : factures — `paid` ou `unpaid` ; notes de crédit —
  `applied` ou `unapplied`.

**Règle de non-invention :** un champ que le CSV laisse vide
reste inconnu dans chaque sortie. Rien n'est estimé, supposé ou
rempli. Une note de crédit est signalée non appliquée uniquement
parce que l'entrée ne la marque pas appliquée — jamais parce que
le moteur n'a pas trouvé de correspondance.

Voir `samples/payables-sample.csv` — un distributeur fictif, 123
lignes de janvier à novembre 2026, avec des constats plantés de
chaque type : une facture saisie deux fois, une facture payée
ressaisie sous une variante de numéro, une facture payée deux
fois, deux réémissions sous le même bon de commande, trois
crédits jamais appliqués (dont un classé comme facture négative)
et deux crédits appliqués qui sont comptés, pas signalés.

## Exécution

```bash
python -m ap_sentinel samples/payables-sample.csv --out out
python -m ap_sentinel payables.csv --out out --today 2026-11-30
```

`--today` fixe la date estampillée sur le registre (par défaut :
la date réelle du jour).

Par acheteur, trois fichiers arrivent dans le répertoire de
sortie :

- `register-<buyer>-<date>.md` — le registre daté :
  enregistrements lus, doublons arrêtés et à récupérer, crédits
  non appliqués et appliqués, total en jeu, et chaque constat
  avec les enregistrements exacts derrière lui (ligne source,
  numéro, date, montant, statut).
- `register-<buyer>-<date>.json` — le même registre, structuré.
- `recovery-pack-<buyer>-<date>.md` — une action d'approbation
  par fournisseur signalé (HOLD / REQUEST A REFUND OR CREDIT /
  APPLY CREDIT) en formulation neutre à l'égard des
  fournisseurs, EN avec une section FR. Brouillon interne ; les
  montants sont les données de comptes à payer propres à
  l'acheteur, pas des prix.

## Tests

```bash
python -m pytest tests/ -q
```

19 tests : normalisation des variantes de fournisseur et de
numéro, détection des doublons exacts et approchés,
classification des payés deux fois (y compris le cas où la copie
payée est celle qu'on garde et le partage en trois copies),
suivi des crédits non appliqués, reclassification de la facture
négative, déduplication des montants entre motifs qui se
chevauchent, règle de non-invention pour les montants vides, et
le fichier d'exemple de bout en bout contre ses totaux plantés.

## Limites honnêtes

- **Prototype.** Entrée CSV seulement — pas de flux de comptes
  fournisseurs en direct, pas d'OCR. La spécification de
  construction en production (IDEAS.md n° 32) prévoit d'abord un
  pipeline par lots CUDA pour l'extraction de factures PDF et
  numérisées et des connecteurs de flux en direct ; ce prototype
  prouve le moteur de correspondance, le registre et le pack sur
  des données exportées.
- La correspondance ne vaut que ce que vaut l'export qui a
  produit le CSV ; la sentinelle lit, elle ne vérifie pas contre
  les documents sources.
- Les règles de quasi-doublon sont délibérément étroites (un
  numéro partagé ou un bon de commande partagé, plus une
  tolérance de montant serrée et une fenêtre de dates). Deux
  factures réellement différentes qui coûtent simplement pareil
  ne sont jamais signalées — et, du même coup, un doublon saisi
  avec un autre bon de commande, un autre numéro et une date
  déplacée sera manqué. Le registre est une seconde lecture, pas
  une preuve.
- Une note de crédit est « non appliquée » exactement dans la
  mesure où l'entrée le dit ; si l'export marque les applications
  dans un champ de texte libre plutôt que dans la colonne de
  statut, ce mappage est une décision de connecteur, pas quelque
  chose que le moteur devine.
- Les décisions de paiement, de fournisseur et d'achat restent à
  l'acheteur, jamais à la machine ; chaque action du pack attend
  une coche humaine.
