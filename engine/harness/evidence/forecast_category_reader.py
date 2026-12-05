"""The forecast category of each opportunity as known at a time T.

A category row is known from its own `CreatedDate` (the timestamp of the image that caused it), not
from the extract that carried it: the history is repeated in every later extract, and a snapshot
assertion would be stamped with the extract's time. So this reads the raw history rows across all
extracts, keeps each row once by its Id, orders them by (CreatedDate, Id) and replays those dated
at or before T.
"""

from datetime import datetime

from .store import Store


def read_categories(store: Store, known_at: datetime) -> dict[str, str]:
    """OpportunityId -> category, from the history rows with CreatedDate <= `known_at` (naive or
    UTC); a deal with no such row is absent."""
    rows = store.con.execute(
        """SELECT "OpportunityId", "NewValue" FROM (
               SELECT DISTINCT ON ("Id") "Id", "OpportunityId", "NewValue", "CreatedDate"
               FROM "raw_OpportunityForecastCategoryHistory" WHERE "CreatedDate" <= ?
               ORDER BY "Id")
           ORDER BY "CreatedDate", "Id\"""",
        [known_at.replace(tzinfo=None)],
    ).fetchall()
    return dict(rows)
