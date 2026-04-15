"""Low-level collectors for structured schema ingestion."""

from __future__ import annotations

from typing import Dict, List

from core.config.structured import StructuredSourceConfig


class SchemaCollectors:
    """Collect schema-like records from structured sources."""

    def __init__(self, config: StructuredSourceConfig):
        self.config = config
        self.source_errors: List[str] = []

    def collect_all_records(self) -> List[Dict[str, str]]:
        records: List[Dict[str, str]] = []
        records.extend(self._collect_postgres())
        records.extend(self._collect_mysql())
        records.extend(self._collect_redis())
        records.extend(self._collect_elasticsearch())
        return records

    def configured_source_roster(self) -> List[str]:
        roster: List[str] = []
        if self.config.postgres_url:
            roster.append("postgres")
        if self.config.mysql_url:
            roster.append("mysql")
        if self.config.redis_url:
            roster.append("redis")
        if self.config.elasticsearch_url:
            roster.append("elasticsearch")
        return roster

    def _collect_postgres(self) -> List[Dict[str, str]]:
        if not self.config.postgres_url:
            return []
        return self._collect_sql_schema("postgres", self.config.postgres_url)

    def _collect_mysql(self) -> List[Dict[str, str]]:
        if not self.config.mysql_url:
            return []
        return self._collect_sql_schema("mysql", self.config.mysql_url)

    def _collect_sql_schema(self, source_type: str, url: str) -> List[Dict[str, str]]:
        try:
            from sqlalchemy import create_engine, inspect

            engine = create_engine(url)
            inspector = inspect(engine)
            db_name = engine.url.database or source_type
            records: List[Dict[str, str]] = []

            for table_name in inspector.get_table_names():
                table_description = self._get_sql_table_description(inspector, table_name)
                records.append(
                    {
                        "source_type": source_type,
                        "db_name": db_name,
                        "table": table_name,
                        "column": "__table__",
                        "data_type": "table",
                        "description": table_description,
                    }
                )
                columns = inspector.get_columns(table_name)
                for column in columns:
                    records.append(
                        {
                            "source_type": source_type,
                            "db_name": db_name,
                            "table": table_name,
                            "column": column.get("name", ""),
                            "data_type": str(column.get("type", "unknown")),
                            "description": column.get("comment") or "",
                        }
                    )
            return records
        except Exception as exc:
            self._record_source_error(source_type, exc)
            return []

    def _get_sql_table_description(self, inspector, table_name: str) -> str:
        try:
            table_comment = inspector.get_table_comment(table_name)
            if isinstance(table_comment, dict):
                text = table_comment.get("text")
                if text:
                    return str(text)
        except Exception:
            pass
        return "table-level schema metadata"

    def _collect_redis(self) -> List[Dict[str, str]]:
        if not self.config.redis_url:
            return []
        try:
            import redis

            client = redis.from_url(self.config.redis_url, decode_responses=True)
            records: List[Dict[str, str]] = []
            key_count = 0
            for key in client.scan_iter(match="*", count=200):
                key_count += 1
                if key_count > 1000:
                    break
                key_type = client.type(key)
                namespace = key.split(":", 1)[0] if ":" in key else "keys"
                records.append(
                    {
                        "source_type": "redis",
                        "db_name": "redis",
                        "table": namespace,
                        "column": key,
                        "data_type": str(key_type),
                        "description": "Redis key and its value type",
                    }
                )
            return records
        except Exception as exc:
            self._record_source_error("redis", exc)
            return []

    def _collect_elasticsearch(self) -> List[Dict[str, str]]:
        if not self.config.elasticsearch_url:
            return []
        try:
            from elasticsearch import Elasticsearch

            client = Elasticsearch(self.config.elasticsearch_url)
            index_names = self.config.elasticsearch_indexes
            if not index_names:
                aliases = client.indices.get_alias(index="*")
                index_names = list(aliases.keys())

            records: List[Dict[str, str]] = []
            for index_name in index_names:
                mapping = client.indices.get_mapping(index=index_name)
                properties = mapping.get(index_name, {}).get("mappings", {}).get("properties", {})
                records.append(
                    {
                        "source_type": "elasticsearch",
                        "db_name": index_name,
                        "table": index_name,
                        "column": "__table__",
                        "data_type": "index",
                        "description": "Elasticsearch index metadata",
                    }
                )
                for field_name, field_def in properties.items():
                    records.append(
                        {
                            "source_type": "elasticsearch",
                            "db_name": index_name,
                            "table": index_name,
                            "column": field_name,
                            "data_type": str(field_def.get("type", "object")),
                            "description": "Elasticsearch index mapping field",
                        }
                    )
            return records
        except Exception as exc:
            self._record_source_error("elasticsearch", exc)
            return []

    def _record_source_error(self, source: str, exc: Exception) -> None:
        self.source_errors.append(f"{source}: {exc}")
