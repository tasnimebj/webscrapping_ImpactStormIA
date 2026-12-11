from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns
from matplotlib.ticker import StrMethodFormatter


DATA = Path("data/processed/noaa_events_2022_2023.csv.gz")
FIGURES = DATA.parent / "figures"
PALETTE = ["#155F76", "#398E9D", "#C76C3D", "#98A3A6"]


def save_figure(figure, filename):
    figure.savefig(FIGURES / filename, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(figure)


def plot_event_types(events):
    counts = events["event_type"].value_counts().head(10)
    figure, ax = plt.subplots(figsize=(9, 5.2), layout="constrained")
    sns.barplot(x=counts.values, y=counts.index, color=PALETTE[0], ax=ax)
    ax.bar_label(ax.containers[0], fmt="{:,.0f}", padding=4, fontsize=9)
    ax.margins(x=0.15)
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.set(title="Les 10 types d’événements les plus fréquents", xlabel="Nombre d’événements", ylabel="")
    save_figure(figure, "types_evenements.png")
    return counts


def plot_monthly_counts(events):
    months = events.groupby(events["search_date"].dt.to_period("M")).size()
    figure, ax = plt.subplots(figsize=(9, 4.5), layout="constrained")
    ax.plot(months.index.to_timestamp(), months.values, color=PALETTE[0], marker="o", linewidth=2)
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%Y"))
    ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.set(title="Événements NOAA par mois", xlabel="Mois de la recherche NOAA", ylabel="Nombre d’événements")
    save_figure(figure, "evenements_par_mois.png")
    return months


def plot_damage(events):
    categories = ["zero", "below_10000", "at_least_10000", "missing"]
    labels = ["0 $", "Dégâts positifs < 10 000 $", "10 000 $ ou plus", "Montant manquant"]
    counts = events["property_damage_severity"].fillna("missing").value_counts().reindex(categories, fill_value=0)
    figure, ax = plt.subplots(figsize=(9, 4.2), layout="constrained")
    bars = ax.barh(labels, counts.values, color=PALETTE)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.bar_label(bars, labels=[f"{count:,} ({count / len(events):.1%})" for count in counts], padding=5, fontsize=9)
    ax.margins(x=0.22)
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.set(title="Dégâts matériels déclarés", xlabel="Nombre d’événements", ylabel="")
    save_figure(figure, "degats_materiels.png")
    return counts


def main():
    events = pd.read_csv(DATA, usecols=["event_id", "event_type", "search_date", "property_damage_severity"],
                         parse_dates=["search_date"])
    if events.empty or events["event_id"].duplicated().any():
        raise ValueError("Le fichier préparé est vide ou contient des identifiants répétés.")
    FIGURES.mkdir(parents=True, exist_ok=True)
    sns.set_theme(style="whitegrid", context="notebook")
    types = plot_event_types(events)
    months = plot_monthly_counts(events)
    damages = plot_damage(events)
    print(f"Événements : {len(events)} ; mois : {len(months)}.")
    print(f"Type le plus fréquent : {types.index[0]} ({types.iloc[0]}).")
    print(f"Mois le plus chargé : {months.idxmax()} ({months.max()}).")
    print(f"Dégâts matériels manquants : {damages['missing']}.")
    print(f"Graphiques : {FIGURES}")


if __name__ == "__main__":
    main()
