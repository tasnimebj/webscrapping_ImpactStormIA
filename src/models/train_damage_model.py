import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.dummy import DummyClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder


ROOT = Path(__file__).resolve().parents[2]
PROCESSED = ROOT / "data/processed"
DATA = PROCESSED / "noaa_events_2022_2023.csv.gz"
MODEL = PROCESSED / "noaa_damage_model.joblib"
REPORT = PROCESSED / "noaa_model_evaluation.json"
TARGET = "property_damage_severity"
FEATURES = ["event_type", "state_or_region", "month"]
LABELS = {
    "zero": "0 $",
    "below_10000": "Dégâts positifs sous 10 000 $",
    "at_least_10000": "10 000 $ ou plus",
}


def load_splits():
    events = pd.read_csv(DATA, usecols=FEATURES[:2] + ["search_date", TARGET], parse_dates=["search_date"])
    events = events.dropna(subset=[TARGET]).assign(month=lambda rows: rows["search_date"].dt.month)
    years = events["search_date"].dt.year
    train = events.loc[years.eq(2022)]
    test = events.loc[years.eq(2023)]
    for split in (train, test):
        if set(split[TARGET]) != LABELS.keys() or split[FEATURES].isna().any().any():
            raise ValueError("Chaque année doit contenir les trois classes et des variables d’entrée renseignées.")
    return train, test


def evaluate(estimator, features, actual):
    predicted = estimator.predict(features)
    labels = list(LABELS)
    return {
        "accuracy": accuracy_score(actual, predicted),
        "macro_f1": f1_score(actual, predicted, labels=labels, average="macro", zero_division=0),
        "per_class": classification_report(actual, predicted, labels=labels, output_dict=True, zero_division=0),
        "confusion_matrix": confusion_matrix(actual, predicted, labels=labels).tolist(),
    }


def main():
    train, test = load_splits()
    # One-hot encoding gives each category its own indicator column.
    encoder = ColumnTransformer([("categories", OneHotEncoder(handle_unknown="ignore"), FEATURES)])
    model = make_pipeline(encoder, LogisticRegression(max_iter=500))
    model.fit(train[FEATURES], train[TARGET])
    baseline = DummyClassifier(strategy="most_frequent").fit(train[FEATURES], train[TARGET])

    report = {
        "features": FEATURES,
        "train_year": 2022,
        "test_year": 2023,
        "train_events": len(train),
        "test_events": len(test),
        "class_order": list(LABELS),
        "class_labels": LABELS,
        "logistic_regression": evaluate(model, test[FEATURES], test[TARGET]),
        "majority_baseline": evaluate(baseline, test[FEATURES], test[TARGET]),
    }
    joblib.dump({
        "model": model,
        "labels": LABELS,
        "event_types": sorted(train["event_type"].unique()),
        "regions": sorted(train["state_or_region"].unique()),
    }, MODEL)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name in ("logistic_regression", "majority_baseline"):
        scores = report[name]
        print(f"{name} : exactitude {scores['accuracy']:.1%}, F1 macro {scores['macro_f1']:.3f}")
    print(f"Rapport : {REPORT}")


if __name__ == "__main__":
    main()
