import json
from pathlib import Path

import joblib
import pandas as pd
import streamlit as st


PROCESSED = Path(__file__).resolve().parent / "data/processed"
MODEL = PROCESSED / "noaa_damage_model.joblib"
EVENTS = PROCESSED / "noaa_events_2022_2023.csv.gz"
DETAILS = PROCESSED / "noaa_detail_sample.json"
MONTHS = (
    "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
    "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre",
)


@st.cache_resource
def load_model(modified_time):
    return joblib.load(MODEL)


@st.cache_data
def load_events(modified_time):
    fields = ["event_id", "event_type", "state_or_region", "search_date", "property_damage_usd"]
    events = pd.read_csv(EVENTS, usecols=fields, parse_dates=["search_date"])
    return events.assign(year=events["search_date"].dt.year)


@st.cache_data
def load_details(modified_time):
    sample = json.loads(DETAILS.read_text(encoding="utf-8"))
    return sample["events"], {row["episode_id"]: row for row in sample["episodes"]}


def show_sample_details(selection):
    if not DETAILS.is_file():
        return
    events, episodes = load_details(DETAILS.stat().st_mtime_ns)
    selected_ids = set(selection["event_id"])
    sample = {row["event_id"]: row for row in events if row["event_id"] in selected_ids}
    if not sample:
        return
    with st.expander(f"Fiches détaillées disponibles ({len(sample)})"):
        event_id = st.selectbox(
            "Événement",
            sorted(sample),
            format_func=lambda key: f"{sample[key]['search_date']} · {sample[key]['event_type']} · #{key}",
        )
        event = sample[event_id]
        episode = episodes[event["episode_id"]]
        st.markdown("**Récit de l’événement**")
        st.text(event["narrative"] or "Aucun récit publié sur la fiche.")
        st.markdown(f"**Récit de l’épisode {event['episode_id']}**")
        st.text(episode["narrative"] or "Aucun récit publié sur la fiche.")


def show_history():
    if not EVENTS.is_file():
        st.error("Fichier d’analyse absent. Lance `python -m src.utils.noaa_prepare_data`.")
        return
    events = load_events(EVENTS.stat().st_mtime_ns)
    year_col, type_col, region_col = st.columns(3)
    years = sorted(events["year"].unique())
    year = year_col.selectbox("Année", [None, *years], format_func=lambda value: "Toutes" if value is None else str(value))
    types = sorted(events["event_type"].dropna().unique())
    event_type = type_col.selectbox("Type d’événement", [None, *types], format_func=lambda value: value or "Tous")
    regions = sorted(events["state_or_region"].dropna().unique())
    region = region_col.selectbox("État ou région", [None, *regions], format_func=lambda value: value or "Tous")

    selection = events
    if year is not None:
        selection = selection.loc[selection["year"].eq(year)]
    if event_type is not None:
        selection = selection.loc[selection["event_type"].eq(event_type)]
    if region is not None:
        selection = selection.loc[selection["state_or_region"].eq(region)]
    if selection.empty:
        st.info("Aucun événement pour ces filtres.")
        return

    damage = selection["property_damage_usd"]
    events_card, damage_card, missing_card = st.columns(3)
    events_card.metric("Événements", f"{len(selection):,}".replace(",", " "))
    total = damage.sum(min_count=1)
    damage_card.metric("Dégâts matériels déclarés", "Aucun montant" if pd.isna(total) else f"{total:,.0f} $".replace(",", " "))
    missing_card.metric("Montant manquant", f"{damage.isna().mean():.1%}")

    st.subheader("Événements par mois")
    selected_years = years if year is None else [year]
    calendar = pd.date_range(f"{min(selected_years)}-01-01", f"{max(selected_years)}-12-01", freq="MS")
    monthly = selection.groupby(selection["search_date"].dt.to_period("M").dt.to_timestamp()).size()
    st.line_chart(monthly.reindex(calendar, fill_value=0).rename("Événements"), x_label="Mois", y_label="Événements")
    st.subheader("Types d’événements les plus fréquents")
    popular = selection["event_type"].value_counts().head(10).rename_axis("Type").reset_index(name="Événements")
    st.bar_chart(popular, x="Événements", y="Type", sort="-Événements", horizontal=True)
    show_sample_details(selection)


def show_prediction():
    st.write("Estime la classe de dégâts matériels pour un événement météorologique.")
    if not MODEL.is_file():
        st.error("Modèle absent. Lance `python -m src.models.train_damage_model` dans le dossier du projet.")
        return

    bundle = load_model(MODEL.stat().st_mtime_ns)
    with st.form("event"):
        event_type = st.selectbox("Type d’événement", bundle["event_types"], key="prediction_type")
        region = st.selectbox("État ou région", bundle["regions"], key="prediction_region")
        month = st.selectbox("Mois", MONTHS, key="prediction_month")
        submitted = st.form_submit_button("Estimer les dégâts", type="primary")

    if submitted:
        features = pd.DataFrame([{"event_type": event_type, "state_or_region": region, "month": MONTHS.index(month) + 1}])
        model = bundle["model"]
        probabilities = dict(zip(model.classes_, model.predict_proba(features)[0]))
        prediction = max(probabilities, key=probabilities.get)
        st.subheader(bundle["labels"][prediction])
        st.table(pd.DataFrame({
            "Classe de dégâts": list(bundle["labels"].values()),
            "Probabilité estimée": [f"{probabilities[label]:.1%}" for label in bundle["labels"]],
        }))
    st.caption("Estimation basée sur les événements historiques NOAA de 2022. Le modèle a été évalué sur 2023.")


st.set_page_config(page_title="StormImpact AI", layout="wide")
st.title("StormImpact AI")
history, prediction = st.tabs(["Analyse historique", "Prédiction des dégâts"])
with history:
    show_history()
with prediction:
    show_prediction()
