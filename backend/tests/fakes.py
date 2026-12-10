"""A small stand-in for the supabase-py client, for unit tests.

Each query is recorded (table, operation, eq-filters, payload). A route decides the
result: a value, an exception to raise, or a function of the query.

    db = FakeDb({"project_members": [{"role": "leader"}], "rpc:create_invite": {...}})
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Query:
    target: str  # table name, or "rpc:<function>"
    operation: str = "select"
    filters: dict[str, Any] = field(default_factory=dict)
    payload: Any = None


class _Builder:
    def __init__(self, db: "FakeDb", query: Query):
        self._db, self.query = db, query

    def select(self, *args, **kwargs):
        return self

    def update(self, payload):
        self.query.operation, self.query.payload = "update", payload
        return self

    def insert(self, payload):
        self.query.operation, self.query.payload = "insert", payload
        return self

    def delete(self):
        self.query.operation = "delete"
        return self

    def eq(self, column, value):
        self.query.filters[column] = value
        return self

    def __getattr__(self, name):  # order / single / limit / maybe_single ...
        return lambda *args, **kwargs: self

    def execute(self):
        self._db.queries.append(self.query)
        result = self._db.routes.get(self.query.target)
        if callable(result):
            result = result(self.query)
        if isinstance(result, Exception):
            raise result
        return type("Response", (), {"data": result})()


class FakeDb:
    def __init__(self, routes: dict[str, Any | Callable[[Query], Any]] | None = None):
        self.routes = dict(routes or {})
        self.queries: list[Query] = []

    def table(self, name: str) -> _Builder:
        return _Builder(self, Query(target=name))

    def rpc(self, name: str, params: dict) -> _Builder:
        return _Builder(self, Query(target=f"rpc:{name}", operation="rpc", payload=params))

    def calls(self, target: str) -> list[Query]:
        return [q for q in self.queries if q.target == target]
