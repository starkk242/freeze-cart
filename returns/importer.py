import csv
from collections import Counter
from itertools import batched
from pathlib import Path

from django.db import connection, reset_queries

from config.errors import DomainError

from .cleaning import clean_row

COLUMNS = [
    "order_id", "email", "sku", "extra_code", "channel", "created_at", "total_cents", "returned",
]  # fmt: skip

# Arrays keep each batch to one round trip and one short statement. rowcount /
# RETURNING report exactly what was new, even with another import running.
MARK_SEEN = """
    INSERT INTO import_seen SELECT unnest(%s::text[])
    ON CONFLICT DO NOTHING RETURNING order_id
"""
INSERT_ORDERS = f"""
    INSERT INTO returns_historicalorder ({", ".join(COLUMNS)})
    SELECT * FROM unnest(
        %s::text[], %s::text[], %s::text[], %s::text[],
        %s::text[], %s::timestamptz[], %s::int[], %s::bool[]
    )
    ON CONFLICT (order_id) DO NOTHING
"""


def import_history(path, rejects_path, batch_size=5000):
    """Stream the file into HistoricalOrder. Memory use is bounded by batch_size.

    Batches commit one by one, so an interrupted import is resumed by running
    it again: rows already stored are skipped.
    """
    if Path(path).resolve() == Path(rejects_path).resolve():
        raise ValueError("the rejects file would overwrite the input file")

    created = skipped = 0
    rejected = Counter()
    with open(path, newline="", encoding="utf-8-sig") as source, connection.cursor() as cursor:
        rows = csv.reader(source)
        if next(rows, None) != COLUMNS:
            raise ValueError(f"expected the header {','.join(COLUMNS)}")

        # Order ids seen in this file live in Postgres, not in a Python set,
        # which would need several GB for 50 million rows.
        cursor.execute("DROP TABLE IF EXISTS pg_temp.import_seen")
        cursor.execute("CREATE TEMP TABLE import_seen (order_id text PRIMARY KEY)")

        with open(rejects_path, "w", newline="", encoding="utf-8") as rejects_file:
            rejects = csv.writer(rejects_file, lineterminator="\n")
            rejects.writerow([*COLUMNS, "reason"])

            for batch in batched(filter(None, rows), batch_size):  # filter: blank lines
                reset_queries()  # with DEBUG on, Django keeps past queries in memory
                batch = [pad(row) for row in batch]
                cursor.execute(MARK_SEEN, [[row[0] for row in batch]])
                first_seen = {order_id for (order_id,) in cursor.fetchall()}

                valid = []
                for row in batch:
                    try:
                        if row[0] not in first_seen:
                            raise DomainError("duplicate_order_id")
                        first_seen.remove(row[0])
                        valid.append(clean_row(row))
                    except DomainError as exc:
                        rejected[exc.code] += 1
                        rejects.writerow([*row, exc.code])

                if valid:
                    cursor.execute(
                        INSERT_ORDERS, [list(column) for column in zip(*valid, strict=True)]
                    )
                    created += cursor.rowcount
                    skipped += len(valid) - cursor.rowcount

        cursor.execute("DROP TABLE import_seen")
    return {"created": created, "skippedExisting": skipped, "rejected": dict(rejected)}


def pad(row):
    """Exactly one value per column, so a short row fails a check instead of crashing."""
    return (row + [""] * len(COLUMNS))[: len(COLUMNS)]
