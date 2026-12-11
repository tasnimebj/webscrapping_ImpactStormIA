import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd


RAW = Path("data/raw/noaa_web_results")
PROCESSED = Path("data/processed")
START = date(2022, 1, 1)
END = date(2023, 12, 31)
COLUMNS = {
    "Location": "location",
    "County/ Zone": "county_or_zone",
    "State / Region": "state_or_region",
    "Start Date/ Time": "start_date_time_raw",
    "Type": "event_type",
    "Magnitude": "magnitude_raw",
    "Fatalities": "fatalities",
    "Injuries": "injuries",
    "Property Damage": "property_damage_raw",
    "Crop Damage": "crop_damage_raw",
}
MULTIPLIERS = {"": 1, "K": 1_000, "M": 1_000_000, "B": 1_000_000_000}


def load_events():
    days = (START + timedelta(days=offset) for offset in range((END - START).days + 1))
    records = []
    for day in days:
        path = RAW / f"{day}.json"
        for row in json.loads(path.read_text(encoding="utf-8")):
            records.append({**row, "search_date": day.isoformat()})
    frame = pd.DataFrame.from_records(records).rename(columns=COLUMNS)
    if frame["event_id"].isna().any() or frame["event_id"].duplicated().any():
        raise ValueError("La collecte contient un identifiant manquant ou répété.")
    return frame


def to_dollars(values):
    cleaned = values.astype("string").str.strip().str.upper()
    missing = cleaned.isna() | cleaned.isin(["", "N/A"])
    parts = cleaned.mask(missing).str.extract(r"^(\d+(?:\.\d+)?)([KMB]?)$")
    invalid = cleaned[~missing & parts[0].isna()]
    if not invalid.empty:
        raise ValueError(f"Montants NOAA non reconnus : {invalid.unique().tolist()}")
    return (pd.to_numeric(parts[0]) * parts[1].map(MULTIPLIERS)).astype("Float64")


def prepare_events(frame):
    for column in ("fatalities", "injuries"):
        frame[column] = pd.to_numeric(frame[column].replace("N/A", pd.NA)).astype("Int64")
    dates = frame["start_date_time_raw"].str.rsplit(n=1, expand=True)
    frame["start_time_local"] = pd.to_datetime(dates[0], format="%m/%d/%Y %H:%M", errors="raise")
    frame["noaa_timezone"] = dates[1]
    if frame[["start_time_local", "noaa_timezone"]].isna().any().any():
        raise ValueError("Une date ou un fuseau horaire NOAA est manquant.")

    for field in ("property_damage", "crop_damage"):
        frame[f"{field}_usd"] = to_dollars(frame[f"{field}_raw"])

    damage = frame["property_damage_usd"]
    severity = pd.Series(pd.NA, index=frame.index, dtype="string")
    severity.loc[damage.eq(0)] = "zero"
    severity.loc[damage.gt(0) & damage.lt(10_000)] = "below_10000"
    severity.loc[damage.ge(10_000)] = "at_least_10000"
    frame["property_damage_severity"] = severity
    return frame


def main():
    frame = prepare_events(load_events())
    PROCESSED.mkdir(parents=True, exist_ok=True)
    output = PROCESSED / "noaa_events_2022_2023.csv.gz"
    report_path = PROCESSED / "noaa_preparation_summary.json"
    frame.to_csv(output, index=False, encoding="utf-8", compression="gzip")
    summary = {
        "rows": len(frame),
        "unique_event_ids": frame["event_id"].nunique(),
        "missing_property_damage": int(frame["property_damage_usd"].isna().sum()),
        "missing_crop_damage": int(frame["crop_damage_usd"].isna().sum()),
        "labeled_events": int(frame["property_damage_severity"].notna().sum()),
        "severity_counts": frame["property_damage_severity"].value_counts().to_dict(),
    }
    report = json.dumps(summary, indent=2)
    report_path.write_text(report + "\n", encoding="utf-8")
    print(report)
    print(f"Fichier préparé : {output}")


if __name__ == "__main__":
    main()
