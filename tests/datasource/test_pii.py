"""`PiiGuard` (F48): kolom hasil yang diturunkan dari kolom `pii` ditandai untuk di-mask.

Keputusan user F48: `count(...)`, `IS NULL`, `WHERE`, dan `JOIN` pada kolom `pii` tetap boleh, dan
query yang alurnya tidak bisa dipastikan ditolak.
"""

import pytest

from agent_service.datasource.inspector import SchemaSnapshot
from agent_service.datasource.model import QueryRejectedError
from agent_service.datasource.pii import PiiGuard

SNAPSHOT = SchemaSnapshot(
    {
        "public.people": ("person_id", "email", "city"),
        "public.visits": ("visit_id", "person_id", "visited_at"),
    }
)


@pytest.fixture
def guard() -> PiiGuard:
    return PiiGuard(SNAPSHOT, frozenset({("public.people", "email")}))


@pytest.mark.parametrize(
    ("sql", "masked"),
    [
        ("SELECT email, city FROM people", (True, False)),
        ("SELECT * FROM people", (False, True, False)),
        ("SELECT p.* FROM people AS p", (False, True, False)),
        ("SELECT p.email AS contact FROM public.people AS p", (True,)),
        ("SELECT upper(email) || '!' AS shout FROM people", (True,)),
        ("SELECT max(email) FROM people", (True,)),
        ("SELECT string_agg(email, ',') FROM people", (True,)),
        ("WITH x AS (SELECT email AS m FROM people) SELECT m FROM x", (True,)),
        ("SELECT t.e FROM (SELECT email AS e, city FROM people) AS t", (True,)),
        ("SELECT * FROM (SELECT * FROM people) AS t", (False, True, False)),
        ("SELECT city FROM people UNION SELECT email FROM people", (True,)),
        ("SELECT (SELECT max(q.email) FROM people AS q) AS top", (True,)),
        (
            "SELECT v.visit_id, p.email FROM visits AS v JOIN people AS p USING (person_id)",
            (False, True),
        ),
        ("SELECT u.x FROM people AS p, unnest(ARRAY[p.email]) AS u(x)", (True,)),
        (
            "WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 3) "
            "SELECT n FROM r",
            (False,),
        ),
        (
            "WITH RECURSIVE r(n, e) AS (SELECT 1, email FROM people "
            "UNION ALL SELECT n + 1, e FROM r WHERE n < 3) SELECT n, e FROM r",
            (False, True),
        ),
        (
            "WITH RECURSIVE r(n, e) AS (SELECT 1, '' UNION ALL "
            "SELECT r.n + 1, p.email FROM r JOIN people AS p ON p.person_id = r.n WHERE r.n < 3) "
            "SELECT n, e FROM r",
            (False, True),
        ),
    ],
)
def test_outputs_derived_from_pii_columns_are_masked(
    guard: PiiGuard, sql: str, masked: tuple[bool, ...]
) -> None:
    assert guard.inspect(sql).masked_outputs == masked


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT city, count(email) AS with_email FROM people GROUP BY city",
        "SELECT count(DISTINCT email) FROM people",
        "SELECT avg((email IS NULL)::int) AS missing_share FROM people",
        "SELECT email IS NOT NULL AS has_email FROM people",
        "SELECT person_id FROM people WHERE email LIKE '%@example.com'",
        "SELECT v.visit_id FROM visits AS v JOIN people AS p ON p.email = 'x' AND p.person_id = 1",
        "SELECT x FROM generate_series(1, 3) AS g(x)",
        "SELECT v.x FROM (VALUES (1), (2)) AS v(x)",
    ],
)
def test_counts_null_tests_and_filters_on_pii_are_not_masked(guard: PiiGuard, sql: str) -> None:
    assert not any(guard.inspect(sql).masked_outputs)


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("SELECT row_to_json(p) FROM people AS p", "whole-row reference"),
        ("SELECT most_common_vals FROM pg_stats", "could not be resolved"),
        ("SELECT * FROM pg_stats", "could not be expanded"),
        ("SELECT * FROM information_schema.columns", "could not be expanded"),
        ("SELECT p FROM people AS p", "whole-row reference"),
    ],
)
def test_queries_that_cannot_be_traced_are_rejected(guard: PiiGuard, sql: str, reason: str) -> None:
    with pytest.raises(QueryRejectedError, match=reason):
        guard.inspect(sql)


def test_rejection_explains_how_to_rewrite_the_query(guard: PiiGuard) -> None:
    with pytest.raises(QueryRejectedError, match="Select columns explicitly"):
        guard.inspect("SELECT row_to_json(p) FROM people AS p")


@pytest.mark.parametrize(
    ("sql", "reads_pii"),
    [
        ("SELECT person_id FROM people WHERE email = 'x'", True),
        ("SELECT count(email) FROM people", True),
        ("SELECT city FROM people", False),
        ("SELECT visit_id FROM visits", False),
    ],
)
def test_reads_pii_covers_any_reference(guard: PiiGuard, sql: str, reads_pii: bool) -> None:
    assert guard.inspect(sql).reads_pii is reads_pii
