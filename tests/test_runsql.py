"""RunSQL odrzuca wiecej niz jedno zdanie i obejscia prefiksu. Parser DuckDB, nie substring."""
from __future__ import annotations

import pytest

from app.core.policy import PolicyError, RunSQL

_ALLOWED = (
    "SELECT 1",
    "  \n SeLeCt 1 \n",
    "SELECT 1;",
    "/* leading */ SELECT 1",
    "SELECT /* COPY */ 1",
    "SELECT ';'",
    "SELECT '; DROP TABLE x'",
    "SELECT 'copy '",
    "SELECT $$copy$$",
    "WITH x AS (SELECT 1) SELECT * FROM x",
    "SELECT attachment FROM t",
    'SELECT "attachment" FROM t',
    "SELECT 'pragma_version'",
)

_REJECTED = (
    "SELECT 1; DROP TABLE x",
    "select 1; drop table x",
    "SELECT 1;/*c*/DROP TABLE x",
    "SELECT 1\n; DROP TABLE x",
    "SELECT 1; SELECT 2",
    "SELECT ';' ; DROP TABLE x",
    "DROP TABLE x",
    "WITH x AS (SELECT 1) DELETE FROM t",
    "COPY (SELECT 1) TO 'out.csv'",
    "ATTACH 'x'",
    "PRAGMA version",
    "INSTALL httpfs",
    "LOAD httpfs",
    "EXPORT DATABASE 'out'",
    "",
    "   ",
    "-- only a comment",
    "EXPLAIN SELECT 1",
    "SELECT load FROM t",
    "SELECT * FROM pragma_version()",
    'SELECT * FROM "pragma_version"()',
)


@pytest.mark.parametrize("query", _ALLOWED)
def test_single_read_query_is_accepted(query: str):
    assert RunSQL(query=query).query == query


@pytest.mark.parametrize("query", _REJECTED)
def test_multi_statement_and_bypass_are_rejected(query: str):
    with pytest.raises(PolicyError):
        RunSQL(query=query)
