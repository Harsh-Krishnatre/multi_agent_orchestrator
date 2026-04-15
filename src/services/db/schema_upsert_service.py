"""Low-level point building and upsert for schema ingestion."""

from __future__ import annotations

import hashlib
from typing import Dict, List, Tuple

from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct


class SchemaUpsertService:
    """Build Qdrant points and upsert in batches."""

    def __init__(self, qdrant_client: QdrantClient, collection_name: str, batch_size: int):
        self.client = qdrant_client
        self.collection_name = collection_name
        self.batch_size = max(1, batch_size)

    def description_from_record(self, record: Dict[str, str]) -> str:
        description = record.get("description") or "no description available"
        return (
            f"Table: {record['table']} | Column: {record['column']} | "
            f"Type: {record['data_type']} | Description: {description}"
        )

    def build_points(self, records: List[Dict[str, str]], vectors: List[List[float]]) -> List[PointStruct]:
        points: List[PointStruct] = []
        for index, record in enumerate(records):
            points.append(
                PointStruct(
                    id=self._build_record_id(record),
                    vector=vectors[index],
                    payload={
                        "source_type": record["source_type"],
                        "db_name": record["db_name"],
                        "table": record["table"],
                        "column": record["column"],
                        "data_type": record["data_type"],
                    },
                )
            )
        return points

    def upsert_points(self, points: List[PointStruct]) -> Tuple[int, int]:
        upserted_points = 0
        failed_points = 0
        for start in range(0, len(points), self.batch_size):
            batch = points[start : start + self.batch_size]
            try:
                self.client.upsert(collection_name=self.collection_name, points=batch, wait=True)
                upserted_points += len(batch)
            except Exception:
                failed_points += len(batch)
        return upserted_points, failed_points

    def _build_record_id(self, record: Dict[str, str]) -> int:
        raw_key = "|".join(
            [
                record["source_type"],
                record["db_name"],
                record["table"],
                record["column"],
                record["data_type"],
            ]
        )
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]
        return int(digest, 16)
