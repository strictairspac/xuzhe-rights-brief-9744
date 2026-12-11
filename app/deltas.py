from threading import Lock

from app.errors import BusinessError, Conflict
from app.inventory import change_number
from app.jsoncodec import integer
from app.releases import active, get_release

# A document counts as reflected in a publication only when that publication actually carries
# the document at the same or a later sequence. The release high-water alone is not enough: a
# rollback, or a publication that only carries unrelated documents, advances the input counter
# past drafts that never entered the catalog. Comparing only high-water would then make unsent
# attachments look available to the distribution desk, which still cannot find them, and would
# silently drop them from the pending list when an older catalog was restored.
REFLECTED = "rd.sequence IS NOT NULL AND rd.sequence>=c.sequence"

# Range-wide newest change per document, restricted to the pinned ceiling. An older revision of
# one attachment is history, not another item to chase: counting revisions would make the
# pending list depend on how far the reader happened to page.
NEWEST = ("JOIN (SELECT document_id, MAX(change_no) AS change_no FROM changes"
          " WHERE change_no<=:ceiling GROUP BY document_id) AS latest"
          " ON latest.change_no=c.change_no")

JOIN = ("LEFT JOIN release_documents AS rd"
        " ON rd.generation=:published_generation AND rd.document_id=c.document_id")

# Is this row the newest change of its document inside the ceiling?
IS_NEWEST = ("NOT EXISTS (SELECT 1 FROM changes AS c2"
             " WHERE c2.document_id=c.document_id AND c2.change_no>c.change_no"
             " AND c2.change_no<=:ceiling)")

# Totals depend only on the pinned ceiling and publication. Changes are append-only and a
# release snapshot is immutable, so the aggregate can be memoized per database file; without
# this a full traversal re-scans the range once per page, which is what makes small pages slow.
_TOTALS = {}
_TOTALS_LOCK = Lock()
_TOTALS_LIMIT = 128


def _database_file(db):
    return db.execute("PRAGMA database_list").fetchone()["file"]


def _edition(db, generation):
    # The handoff sheet names the publication its pending list was measured against. Sending
    # that generation back keeps every page of the traversal on the same basis, even when a
    # newer catalog is published while the reader is still paging.
    if generation is None:
        return active(db)
    generation = integer(generation, "generation")
    return None if generation == 0 else get_release(db, generation)


def _basis(generation, published_generation):
    # The same pin may arrive under the name the response used. Reject disagreement instead of
    # silently picking one, so a sheet cannot be resumed against the wrong edition.
    if generation is not None and published_generation is not None and generation != published_generation:
        raise BusinessError("Conflicting publication generations")
    return generation if generation is not None else published_generation


def _totals(db, ceiling, published):
    generation = published["generation"] if published else 0
    # The release checksum identifies the snapshot contents, so a recreated database cannot
    # inherit a stale count that merely shares a file name and generation number.
    key = (_database_file(db), ceiling, generation, published["checksum"] if published else "")
    with _TOTALS_LOCK:
        cached = _TOTALS.get(key)
    if cached is not None:
        return cached
    row = db.execute(
        "SELECT COALESCE(SUM(CASE WHEN c.withdrawn=0 AND NOT (" + REFLECTED + ")"
        "             THEN 1 ELSE 0 END),0) AS pending,"
        "       COALESCE(SUM(CASE WHEN c.withdrawn=1 THEN 1 ELSE 0 END),0) AS withdrawn"
        f" FROM changes AS c {NEWEST} {JOIN}",
        {"ceiling": ceiling, "published_generation": generation},
    ).fetchone()
    result = (row["pending"], row["withdrawn"])
    with _TOTALS_LOCK:
        if len(_TOTALS) >= _TOTALS_LIMIT:
            _TOTALS.clear()
        _TOTALS[key] = result
    return result


def _findings(db, ceiling, published):
    """Item numbers to chase, and this shift's withdrawals, for one pinned edition."""
    pending = [row[0] for row in db.execute(
        "SELECT c.document_id FROM changes AS c " + NEWEST + " " + JOIN +
        " WHERE c.withdrawn=0 AND NOT (" + REFLECTED + ") ORDER BY c.change_no",
        {"ceiling": ceiling, "published_generation": published["generation"] if published else 0})]
    withdrawn = [row[0] for row in db.execute(
        "SELECT c.document_id FROM changes AS c " + NEWEST +
        " WHERE c.withdrawn=1 ORDER BY c.change_no", {"ceiling": ceiling})]
    return pending, withdrawn


def changes_page(db, after, ceiling=None, limit=25, generation=None, published_generation=None):
    cursor = integer(after, "after")
    limit = integer(limit, "limit", 1, 100)
    head = change_number(db)
    ceiling = head if ceiling is None else integer(ceiling, "ceiling")
    if cursor > ceiling or ceiling > head:
        raise Conflict("Change cursor does not belong to this draft")
    published = _edition(db, _basis(generation, published_generation))
    pinned = published["generation"] if published else 0
    events = db.execute(
        "SELECT c.change_no, c.document_id, c.sequence, c.withdrawn,"
        " rd.sequence AS published_sequence, "
        f"{IS_NEWEST} AS is_newest"
        f" FROM changes AS c {JOIN}"
        " WHERE c.change_no>:cursor AND c.change_no<=:ceiling"
        " ORDER BY c.change_no LIMIT :page_size",
        {"published_generation": pinned, "ceiling": ceiling,
         "cursor": cursor, "page_size": limit + 1},
    ).fetchall()
    page, pending, withdrawn = [], [], []
    for row in events[:limit]:
        reflected = (row["published_sequence"] is not None
                     and row["published_sequence"] >= row["sequence"])
        is_newest = bool(row["is_newest"])
        # At most one pending entry per attachment per traversal, on its newest change inside
        # the ceiling. Resuming an interrupted page therefore neither repeats nor drops an item.
        pending_item = is_newest and not reflected and not row["withdrawn"]
        page.append({"change": row["change_no"], "id": row["document_id"],
                     "sequence": row["sequence"], "withdrawn": bool(row["withdrawn"]),
                     "after_publication": not reflected, "pending": pending_item})
        if pending_item:
            pending.append(row["document_id"])
        if is_newest and row["withdrawn"]:
            withdrawn.append(row["document_id"])
    pending_total, withdrawn_total = _totals(db, ceiling, published)
    return {"changes": page, "after": page[-1]["change"] if page else cursor,
            "ceiling": ceiling, "has_more": len(events) > limit,
            "published_generation": pinned,
            # Page members plus range-wide counts; the counts stay the same for every page size.
            "pending": pending, "pending_total": pending_total,
            "withdrawn": withdrawn, "withdrawn_total": withdrawn_total}


def handoff(db, ceiling=None, generation=None, published_generation=None):
    """The full handoff sheet for one edition: every item to chase and every withdrawal."""
    head = change_number(db)
    ceiling = head if ceiling is None else integer(ceiling, "ceiling")
    if ceiling > head:
        raise Conflict("Change ceiling does not belong to this draft")
    published = _edition(db, _basis(generation, published_generation))
    pinned = published["generation"] if published else 0
    pending, withdrawn = _findings(db, ceiling, published)
    return {"published_generation": pinned, "ceiling": ceiling,
            "pending": pending, "pending_total": len(pending),
            "withdrawn": withdrawn, "withdrawn_total": len(withdrawn)}
