import argparse
import json
import os
from datetime import date
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, PositiveInt
from pymongo import MongoClient, UpdateOne
from pymongo.errors import PyMongoError


class SearchRow(BaseModel):
    model_config = ConfigDict(extra="allow")

    event_id: PositiveInt
    event_type: str = Field(alias="Type", min_length=1)
    state_or_region: str = Field(alias="State / Region", min_length=1)
    start_date_time: str = Field(alias="Start Date/ Time", min_length=1)
    property_damage: str = Field(alias="Property Damage")


def load_day(path):
    day = date.fromisoformat(path.stem).isoformat()
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError(f"{path} doit contenir une liste de résultats.")
    operations = []
    for row in rows:
        validated = SearchRow.model_validate(row)
        document = validated.model_dump(by_alias=True)
        document["search_date"] = day
        operations.append(UpdateOne({"_id": validated.event_id}, {"$setOnInsert": document}, upsert=True))
    return operations


def main():
    parser = argparse.ArgumentParser(description="Importer les résultats NOAA dans MongoDB.")
    parser.add_argument("files", nargs="*", type=Path, help="Fichiers JSON quotidiens à importer.")
    args = parser.parse_args()
    files = sorted(args.files or Path("data/raw/noaa_web_results").glob("????-??-??.json"))
    if not files:
        parser.error("Aucun fichier quotidien à importer.")
    try:
        with MongoClient(
            host=os.getenv("MONGO_HOST", "localhost"),
            username=os.getenv("MONGO_USER", "stormimpact"),
            password=os.environ["MONGO_PASSWORD"],
            authSource="admin",
            serverSelectionTimeoutMS=5000,
        ) as client:
            client.admin.command("ping")
            collection = client.stormimpact.events
            for path in files:
                operations = load_day(path)
                added = collection.bulk_write(operations).upserted_count if operations else 0
                print(f"{path.name} : {len(operations)} lignes vérifiées, {added} ajoutées.")
    except (OSError, ValueError, KeyError, PyMongoError) as error:
        parser.exit(1, f"Import interrompu : {error}\n")


if __name__ == "__main__":
    main()
