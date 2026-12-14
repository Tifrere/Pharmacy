"""Helpers de recherche insensible aux accents et à la casse.

Nécessite l'extension `unaccent` et la fonction `f_unaccent` (migration 0003).
"""
from sqlalchemy import func, or_
from sqlalchemy.sql import ColumnElement


def _norm(expr):
    # f_unaccent est une enveloppe IMMUTABLE de unaccent (migration 0003),
    # la même expression que les index trigram : f_unaccent(lower(col)).
    return func.f_unaccent(func.lower(expr))


def ilike_unaccent(column, q: str) -> ColumnElement:
    """Retourne `f_unaccent(lower(column)) LIKE f_unaccent(lower(%q%))`."""
    pattern = f"%{q}%"
    return _norm(column).like(_norm(pattern))


def or_search(q: str, *columns) -> ColumnElement:
    """OR de ilike_unaccent sur plusieurs colonnes."""
    return or_(*[ilike_unaccent(c, q) for c in columns])
