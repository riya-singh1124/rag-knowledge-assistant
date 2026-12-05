"""A dependency-free pgvector column type.

On PostgreSQL the column is `vector(N)` (requires the pgvector extension, which
the initial migration creates). On other backends (e.g. SQLite in tests) it
degrades to a text column holding the same '[x,y,z]' representation, and
similarity search falls back to Python (see vector_store.py).
"""
from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import models

from rag.vectors import parse_vector, to_pgvector_literal


class VectorField(models.Field):
    description = "Fixed-dimension embedding vector"

    def __init__(self, *args, dimensions: int, **kwargs):
        self.dimensions = dimensions
        super().__init__(*args, **kwargs)

    def deconstruct(self):
        name, path, args, kwargs = super().deconstruct()
        kwargs["dimensions"] = self.dimensions
        return name, path, args, kwargs

    def db_type(self, connection):
        if connection.vendor == "postgresql":
            return f"vector({int(self.dimensions)})"
        return "text"

    def get_placeholder(self, value, compiler, connection):
        # Explicit cast so the bound text parameter is typed as a vector.
        return "%s::vector" if connection.vendor == "postgresql" else "%s"

    def from_db_value(self, value, expression, connection):
        return parse_vector(value)

    def to_python(self, value):
        return parse_vector(value)

    def get_prep_value(self, value):
        if value is None:
            return None
        vector = parse_vector(value)
        if len(vector) != self.dimensions:
            raise ValidationError(
                f"Expected {self.dimensions} dimensions, got {len(vector)}"
            )
        return to_pgvector_literal(vector)
