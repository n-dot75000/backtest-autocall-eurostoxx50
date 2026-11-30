# Back-test d'un autocall sur l'Euro Stoxx 50

Script Python qui simule un produit structuré de type autocall « Athena » sur l'indice Euro Stoxx 50 et mesure comment il se serait comporté sur l'historique.

## Le produit

- Sous-jacent : Euro Stoxx 50
- Maturité : 8 ans, une observation par an
- Rappel anticipé : si l'indice est ≥ 100 % de son niveau initial, remboursement de 100 % + 7 % par année écoulée (coupon à effet mémoire)
- À l'échéance :
  - indice ≥ 100 % : 156 % du capital
  - indice entre 60 % et 100 % : 100 % du capital
  - indice < 60 % : perte égale à la baisse de l'indice

Tous les paramètres (maturité, coupon, barrières) se modifient en ligne de commande.

## Méthode

Un produit identique est lancé chaque jour de bourse de l'historique. Pour chacun, le script détermine la date de sortie, le remboursement et le taux de rendement annuel, puis agrège les résultats.

## Résultats (données Yahoo Finance, mars 2007 – novembre 2026)

Sur 2 925 produits lancés entre mars 2007 et novembre 2018 :

| Indicateur | Résultat |
|---|---|
| Sorties avec gain | 89,8 % |
| Rappels dès la 1re année | 53,9 % |
| Capital rendu sans coupon | 10,2 % |
| Perte en capital | 0,0 % |
| Durée de vie moyenne | 2,6 ans |
| Rendement annuel médian | 6,97 % |

![Répartition des sorties](graphique_sorties.png)
![Issue du produit selon la date de lancement](graphique_historique.png)

## Limites

- L'historique disponible commence en mars 2007 : la crise de 2000-2002, la plus défavorable pour ce type de produit, n'est pas couverte. Le résultat de 0 % de perte est donc flatteur.
- Coupon fixe à 7 % quelle que soit la date de lancement ; en pratique, il dépend de la volatilité et des taux au moment du lancement.
- Pas de frais, pas de risque de crédit de l'émetteur, indice hors dividendes.

## Utilisation

```
pip install pandas numpy matplotlib yfinance

python backtest_autocall.py                                   # télécharge l'historique sur Yahoo Finance
python backtest_autocall.py --csv sx5e.csv                    # utilise un fichier de cours (colonnes Date et Close)
python backtest_autocall.py --coupon 0.08 --barriere-capital 0.5 --maturite 10
```

Les résultats sont écrits dans le dossier `resultats/` : synthèse texte, détail par date de lancement (CSV) et deux graphiques.

---
Projet personnel réalisé dans le cadre de ma recherche de stage en vente de produits structurés. Document pédagogique, non contractuel.
