"""
Back-test d'un autocall « Athena » sur l'Euro Stoxx 50
=====================================================

Produit simulé (paramètres modifiables en ligne de commande) :
  - Sous-jacent : indice Euro Stoxx 50 (dividendes non réinvestis)
  - Maturité : 8 ans, observations annuelles
  - Rappel anticipé (autocall) : si, à une date d'observation, l'indice est
    >= 100 % de son niveau initial, le produit s'arrête et rembourse
    100 % + 7 % x nombre d'années écoulées (coupon à effet mémoire)
  - À maturité, si l'indice n'a jamais été rappelé :
      * indice >= 100 %          -> 100 % + 8 x 7 %
      * 60 % <= indice < 100 %   -> 100 % du capital (protection)
      * indice < 60 %            -> perte en capital égale à la baisse de l'indice

Méthode : on « lance » un produit identique chaque jour de bourse de
l'historique, puis on regarde comment chacun se serait terminé. Seuls les
produits arrivés à échéance dans les données (ou rappelés avant) sont comptés.

Hypothèses simplificatrices : coupon identique quelle que soit la date de
lancement (en réalité il dépend de la volatilité et des taux du moment),
pas de frais, pas de risque de crédit de l'émetteur.

Utilisation
-----------
  pip install pandas numpy matplotlib yfinance

  python backtest_autocall.py                        # télécharge l'historique Yahoo (^STOXX50E)
  python backtest_autocall.py --csv sx5e.csv         # utilise un fichier (colonnes Date et Close)
  python backtest_autocall.py --coupon 0.08 --barriere-capital 0.5 --maturite 10

Pour un historique plus long (depuis 1986), télécharger les valeurs
historiques de l'indice SX5E sur stoxx.com et passer le fichier avec --csv.

Sorties (dans le dossier --sortie, par défaut ./resultats) :
  - resultats_par_date.csv : un produit par ligne (date, sortie, remboursement, TRI)
  - synthese.txt           : statistiques clés, prêtes à reprendre dans un pitch
  - graphique_sorties.png  : répartition des scénarios de sortie
  - graphique_historique.png : indice et issue du produit selon la date de lancement
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


# --------------------------------------------------------------------------
# Paramètres du produit
# --------------------------------------------------------------------------
@dataclass
class Autocall:
    maturite: int = 8                 # années
    barriere_rappel: float = 1.00     # en % du niveau initial
    coupon: float = 0.07              # par année écoulée
    barriere_capital: float = 0.60    # protection du capital à maturité

    def description(self) -> str:
        return (
            f"Autocall {self.maturite} ans sur Euro Stoxx 50 - rappel si indice >= "
            f"{self.barriere_rappel:.0%}, coupon {self.coupon:.1%}/an (mémoire), "
            f"protection du capital jusqu'à -{1 - self.barriere_capital:.0%}"
        )


# --------------------------------------------------------------------------
# Chargement des données
# --------------------------------------------------------------------------
def charger_csv(chemin: str) -> pd.Series:
    df = pd.read_csv(chemin, sep=None, engine="python")
    df.columns = [c.strip().lower() for c in df.columns]
    col_date = next(c for c in df.columns if c in ("date", "dates", "day"))
    col_prix = next(
        c for c in df.columns
        if c in ("close", "adj close", "cloture", "clôture", "indexvalue", "value", "price", "dernier", "px_last", "last price")
    )
    brut = df[col_date].astype(str).str.strip()
    if brut.str.match(r"^\d{4}-\d{2}-\d{2}").all():          # format ISO 2024-01-31
        dates = pd.to_datetime(brut, format="ISO8601", errors="coerce")
    else:
        # 31/01/2024 (français) ou 01/31/2024 (américain) : on garde le format qui
        # reconnaît le plus de dates
        sep = "." if brut.iloc[0].count(".") == 2 else ("-" if brut.iloc[0].count("-") == 2 else "/")
        fr = pd.to_datetime(brut, format=f"%d{sep}%m{sep}%Y", errors="coerce")
        us = pd.to_datetime(brut, format=f"%m{sep}%d{sep}%Y", errors="coerce")
        dates = us if us.notna().sum() > fr.notna().sum() else fr
        if dates.isna().all():
            dates = pd.to_datetime(brut, dayfirst=True, errors="coerce")

    def nombre(x: str) -> str:
        x = str(x).replace(" ", "").replace(" ", "").replace(" ", "")
        if "," in x and "." in x:          # 5,726.04 ou 5.726,04
            millier = "," if x.rfind(",") < x.rfind(".") else "."
            x = x.replace(millier, "")
        return x.replace(",", ".")

    prix = pd.Series(
        pd.to_numeric(df[col_prix].map(nombre), errors="coerce").values,
        index=dates,
    )
    prix = prix[prix.index.notna()].dropna().sort_index()
    return prix[~prix.index.duplicated(keep="last")]


def charger_yahoo(ticker: str = "^STOXX50E") -> pd.Series:
    import yfinance as yf

    df = yf.download(ticker, period="max", auto_adjust=False, progress=False)
    prix = df["Close"]
    if isinstance(prix, pd.DataFrame):  # versions récentes de yfinance
        prix = prix.iloc[:, 0]
    return prix.dropna().sort_index()


def donnees_demo(graine: int = 7) -> pd.Series:
    """Série simulée, UNIQUEMENT pour tester le script sans connexion."""
    rng = np.random.default_rng(graine)
    dates = pd.bdate_range("2000-01-03", "2026-11-27")
    rend = rng.normal(0.03 / 252, 0.20 / np.sqrt(252), len(dates))
    return pd.Series(3000 * np.exp(np.cumsum(rend)), index=dates)


# --------------------------------------------------------------------------
# Back-test
# --------------------------------------------------------------------------
def backtester(prix: pd.Series, p: Autocall) -> pd.DataFrame:
    dates = prix.index
    valeurs = prix.values
    derniere_date = dates[-1]
    lignes = []

    for i, t0 in enumerate(dates):
        s0 = valeurs[i]
        echeance = t0 + pd.DateOffset(years=p.maturite)
        if echeance > derniere_date:
            break  # les produits suivants ne sont pas encore arrivés à échéance

        for annee in range(1, p.maturite + 1):
            date_obs_theorique = t0 + pd.DateOffset(years=annee)
            j = dates.searchsorted(date_obs_theorique)  # 1er jour de bourse >= date théorique
            if j >= len(dates):
                break
            perf = valeurs[j] / s0

            if perf >= p.barriere_rappel:
                remboursement = 1 + annee * p.coupon
                issue = "Rappel anticipé" if annee < p.maturite else "Maturité - gain"
                break
            if annee == p.maturite:
                if perf >= p.barriere_capital:
                    remboursement, issue = 1.0, "Maturité - capital rendu"
                else:
                    remboursement, issue = perf, "Maturité - perte"
                break
        else:
            continue

        duree = (dates[j] - t0).days / 365.25
        lignes.append({
            "date_lancement": t0.date(),
            "niveau_initial": round(s0, 2),
            "date_sortie": dates[j].date(),
            "annee_sortie": annee,
            "perf_indice_sortie": perf - 1,
            "issue": issue,
            "remboursement": remboursement,
            "duree_annees": duree,
            "tri_annuel": remboursement ** (1 / duree) - 1,
        })

    if not lignes:
        raise ValueError(
            "Historique trop court pour cette maturité : aucun produit n'arrive à échéance."
        )
    return pd.DataFrame(lignes)


# --------------------------------------------------------------------------
# Synthèse
# --------------------------------------------------------------------------
def synthese(res: pd.DataFrame, p: Autocall, prix: pd.Series) -> str:
    n = len(res)
    part = res["issue"].value_counts(normalize=True)
    pertes = res[res["issue"] == "Maturité - perte"]
    gagnants = res[res["remboursement"] > 1]
    rappel_par_annee = (
        res[res["remboursement"] > 1].groupby("annee_sortie").size() / n
    )

    l = [
        p.description(),
        f"Historique utilisé : {prix.index[0].date()} -> {prix.index[-1].date()}",
        f"Produits simulés : {n} (un lancement par jour de bourse, du "
        f"{res['date_lancement'].iloc[0]} au {res['date_lancement'].iloc[-1]})",
        "",
        "ISSUES",
        f"  Sortie avec gain (rappel ou maturité) : {len(gagnants) / n:6.1%}",
        f"  Capital rendu à maturité, sans coupon  : {part.get('Maturité - capital rendu', 0):6.1%}",
        f"  Perte en capital à maturité            : {part.get('Maturité - perte', 0):6.1%}",
        "",
        "RAPPEL / SORTIE AVEC GAIN PAR ANNÉE",
    ]
    for annee, pct in rappel_par_annee.items():
        l.append(f"  Année {annee} : {pct:6.1%}")
    l += [
        "",
        "RENDEMENT",
        f"  Durée de vie moyenne       : {res['duree_annees'].mean():.1f} ans",
        f"  TRI annuel moyen           : {res['tri_annuel'].mean():6.2%}",
        f"  TRI annuel médian          : {res['tri_annuel'].median():6.2%}",
        f"  Pire TRI annuel            : {res['tri_annuel'].min():6.2%} "
        f"(lancement du {res.loc[res['tri_annuel'].idxmin(), 'date_lancement']})",
    ]
    if len(pertes):
        l.append(f"  Perte moyenne quand perte  : {(pertes['remboursement'] - 1).mean():6.1%}")
    l += [
        "",
        "Hypothèses : coupon fixe quelle que soit la date de lancement, pas de frais,",
        "pas de risque émetteur, indice hors dividendes. Les performances passées ne",
        "préjugent pas des performances futures.",
    ]
    return "\n".join(l)


# --------------------------------------------------------------------------
# Graphiques
# --------------------------------------------------------------------------
ENCRE = "#191919"
ENCRE_2 = "#666666"
GRILLE = "#e6e6e6"
COULEURS_ISSUE = {          # couleurs de statut : gain / neutre / perte
    "Gain": "#0aac23",
    "Capital rendu": "#fbb315",
    "Perte": "#dc3c3d",
}


def _style(ax):
    for cote in ("top", "right"):
        ax.spines[cote].set_visible(False)
    for cote in ("left", "bottom"):
        ax.spines[cote].set_color(GRILLE)
    ax.tick_params(colors=ENCRE_2, labelsize=9, length=0)
    ax.grid(axis="y", color=GRILLE, linewidth=0.8)
    ax.set_axisbelow(True)


def _categorie(issue: str) -> str:
    if issue == "Maturité - perte":
        return "Perte"
    if issue == "Maturité - capital rendu":
        return "Capital rendu"
    return "Gain"


def graphique_sorties(res: pd.DataFrame, p: Autocall, chemin: Path):
    n = len(res)
    etiquettes, valeurs, couleurs = [], [], []
    for annee in range(1, p.maturite + 1):
        nb = ((res["annee_sortie"] == annee) & (res["remboursement"] > 1)).sum()
        etiquettes.append(f"Rappel\nan {annee}" if annee < p.maturite else "Maturité\ngain")
        valeurs.append(nb / n)
        couleurs.append(COULEURS_ISSUE["Gain"])
    for issue, cat in (("Maturité - capital rendu", "Capital rendu"), ("Maturité - perte", "Perte")):
        etiquettes.append("Maturité\ncapital rendu" if cat == "Capital rendu" else "Maturité\nperte")
        valeurs.append((res["issue"] == issue).sum() / n)
        couleurs.append(COULEURS_ISSUE[cat])

    fig, ax = plt.subplots(figsize=(10, 4.8), dpi=150)
    barres = ax.bar(etiquettes, valeurs, color=couleurs, width=0.6, edgecolor="white", linewidth=2)
    for b, v in zip(barres, valeurs):
        if v > 0:
            ax.text(b.get_x() + b.get_width() / 2, v + 0.005, f"{v:.0%}",
                    ha="center", va="bottom", fontsize=9, color=ENCRE)
    _style(ax)
    ax.yaxis.set_major_formatter(matplotlib.ticker.PercentFormatter(1, decimals=0))
    ax.set_ylabel("Part des produits lancés", color=ENCRE_2, fontsize=9)
    ax.set_title("À quel moment le produit se serait-il arrêté ?", loc="left",
                 fontsize=13, color=ENCRE, fontweight="bold")
    fig.text(0.01, 0.005, p.description(), fontsize=7.5, color=ENCRE_2)
    poignees = [plt.Rectangle((0, 0), 1, 1, color=c) for c in COULEURS_ISSUE.values()]
    ax.legend(poignees, ["Sortie avec gain", "Capital rendu, sans coupon", "Perte en capital"],
              frameon=False, fontsize=8.5, labelcolor=ENCRE_2, loc="upper right")
    fig.tight_layout(rect=(0, 0.03, 1, 1))
    fig.savefig(chemin)
    plt.close(fig)


def graphique_historique(prix: pd.Series, res: pd.DataFrame, chemin: Path):
    res = res.copy()
    res["date_lancement"] = pd.to_datetime(res["date_lancement"])
    res["cat"] = res["issue"].map(_categorie)

    fig, (ax1, ax2) = plt.subplots(
        2, 1, figsize=(10, 5.6), dpi=150, sharex=True,
        gridspec_kw={"height_ratios": [4, 1], "hspace": 0.08},
    )
    ax1.plot(prix.index, prix.values, color="#257de0", linewidth=1.4)
    _style(ax1)
    ax1.set_ylabel("Euro Stoxx 50 (points)", color=ENCRE_2, fontsize=9)
    ax1.set_title("Issue du produit selon sa date de lancement", loc="left",
                  fontsize=13, color=ENCRE, fontweight="bold")

    for cat, couleur in COULEURS_ISSUE.items():
        sel = res[res["cat"] == cat]
        ax2.vlines(sel["date_lancement"], 0, 1, color=couleur, linewidth=1.2,
                   label={"Gain": "Sortie avec gain", "Capital rendu": "Capital rendu",
                          "Perte": "Perte en capital"}[cat])
    ax2.set_yticks([])
    ax2.set_ylim(0, 1)
    for cote in ("top", "right", "left"):
        ax2.spines[cote].set_visible(False)
    ax2.spines["bottom"].set_color(GRILLE)
    ax2.tick_params(colors=ENCRE_2, labelsize=9, length=0)
    ax2.set_xlabel("Date de lancement", color=ENCRE_2, fontsize=9)
    ax2.legend(frameon=False, fontsize=8.5, labelcolor=ENCRE_2, ncol=3,
               loc="upper center", bbox_to_anchor=(0.5, -0.55))
    fig.subplots_adjust(bottom=0.2, top=0.92)
    fig.savefig(chemin)
    plt.close(fig)


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Back-test d'un autocall sur l'Euro Stoxx 50")
    ap.add_argument("--csv", help="fichier de cours (colonnes Date et Close)")
    ap.add_argument("--demo", action="store_true", help="données simulées, pour tester le script")
    ap.add_argument("--maturite", type=int, default=8)
    ap.add_argument("--coupon", type=float, default=0.07)
    ap.add_argument("--barriere-rappel", type=float, default=1.00)
    ap.add_argument("--barriere-capital", type=float, default=0.60)
    ap.add_argument("--sortie", default="resultats")
    args = ap.parse_args()

    if args.demo:
        prix = donnees_demo()
        print("ATTENTION : données simulées, résultats sans valeur réelle.\n")
    elif args.csv:
        prix = charger_csv(args.csv)
    else:
        prix = charger_yahoo()

    p = Autocall(args.maturite, args.barriere_rappel, args.coupon, args.barriere_capital)
    res = backtester(prix, p)

    dossier = Path(args.sortie)
    dossier.mkdir(parents=True, exist_ok=True)
    res.to_csv(dossier / "resultats_par_date.csv", index=False, sep=";", decimal=",")
    texte = synthese(res, p, prix)
    (dossier / "synthese.txt").write_text(texte, encoding="utf-8")
    graphique_sorties(res, p, dossier / "graphique_sorties.png")
    graphique_historique(prix, res, dossier / "graphique_historique.png")

    print(texte)
    print(f"\nFichiers écrits dans : {dossier.resolve()}")


if __name__ == "__main__":
    main()
