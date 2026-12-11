import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from app.access import Actor
from app.domain.contracts import RECORDS
from app.errors import BusinessError, Conflict, Forbidden
from app.service import CatalogService


class DeltaTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = CatalogService(Path(folder.name) / "catalog.db")
        self.staff = Actor("release-desk", "publisher")
        self.release = self.service.seed()
        self.seed_ceiling = self.release["high_water"]

    def draft(self, key="delta-fixture", sequence=1, withdrawn=False):
        event = {"id": key, "sequence": sequence, "withdrawn": withdrawn,
                 "record": {"id": key, "title": "输入游标复核件"}}
        return self.service.edit(self.staff, "ingest", {"events": [event]}, f"{key}-{sequence}")

    def test_page_bounds_do_not_move_with_new_writes(self):
        first = self.service.deltas(self.staff, limit=1)
        self.draft()
        remaining = self.service.deltas(self.staff, first["after"], first["ceiling"], 100)
        self.assertEqual(remaining["after"], first["ceiling"])
        self.assertNotIn("delta-fixture", {record["id"] for record in remaining["changes"]})

    def test_page_exposes_sequences_and_tombstones(self):
        self.draft()
        self.draft(sequence=2, withdrawn=True)
        page = self.service.deltas(self.staff, self.seed_ceiling)
        self.assertEqual([(row["sequence"], row["withdrawn"]) for row in page["changes"]],
                         [(1, False), (2, True)])
        self.assertTrue(all("record" not in row for row in page["changes"]))

    def test_draft_ahead_is_reset_after_publish(self):
        key = RECORDS[0]["id"]
        current = self.service.deltas(self.staff, self.seed_ceiling)
        self.assertFalse(current["changes"])
        self.service.edit(self.staff, "ingest", {"events": [{"id": key, "sequence": 2,
                          "record": RECORDS[0]}]}, "retake-ingest")
        page = self.service.deltas(self.staff, self.seed_ceiling)
        self.assertTrue(page["changes"][0]["after_publication"])
        published = self.service.edit(self.staff, "publish", {"expected_generation": self.release["generation"],
                                      "revision": self.release["revision"]}, "retake-publish")
        again = self.service.deltas(self.staff, self.seed_ceiling, page["ceiling"])
        self.assertFalse(again["changes"][0]["after_publication"])
        self.assertEqual(again["published_generation"], published["generation"])

    def test_bad_cursor_and_limit_fail_structurally(self):
        with self.assertRaises(Conflict):
            self.service.deltas(self.staff, after=self.seed_ceiling + 1)
        with self.assertRaises(BusinessError):
            self.service.deltas(self.staff, limit=101)

    def test_viewer_cannot_read_draft_metadata(self):
        with self.assertRaises(Forbidden):
            self.service.deltas(Actor("reader", "viewer"))

    def test_rollback_requires_explicit_existing_target(self):
        with self.assertRaises(BusinessError):
            self.service.edit(self.staff, "rollback", {"expected_generation": self.release["generation"]}, "bad")


class HandoffTests(unittest.TestCase):
    """Pending lists for the shift handoff sheet.

    The white shift holds twenty-four newly received attachments: two were withdrawn during the
    shift, and the other twenty-two were still not in the distribution catalog. Five minutes
    before handoff the desk takes six of them into the new catalog. The sheet names the edition
    it was measured against, so the night editor can chase sixteen against the new catalog or
    the full twenty-two against the previous one. Whatever the page size, the same edition must
    report the same batch of items.
    """

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.service = CatalogService(Path(folder.name) / "catalog.db")
        self.staff = Actor("release-desk", "publisher")
        self.release = self.service.seed()
        self.started = self.release["generation"]

    def arrival(self, count=24, withdrawn=(7, 9), prefix="att"):
        batches = []
        for start in range(0, count, 2000):
            events = [{"id": f"{prefix}{index}", "sequence": 1,
                       "record": {"id": f"{prefix}{index}", "title": f"附件 {index}"}}
                      for index in range(start, min(start + 2000, count))]
            events += [{"id": f"{prefix}{index}", "sequence": 2, "withdrawn": True}
                       for index in withdrawn if start <= index < start + 2000]
            batches.append(events)
        for number, events in enumerate(batches):
            result = self.service.edit(self.staff, "ingest", {"events": events},
                                       f"arrival-{prefix}-{number}")
        return result

    def publish(self, expected, key="catalog"):
        return self.service.edit(self.staff, "publish",
                                 {"expected_generation": expected, "revision": 1}, key)

    def traverse(self, limit, generation=None):
        first = self.service.deltas(self.staff, 0, None, limit, generation)
        ceiling, pinned, after, ids, withdrawn = first["ceiling"], first["published_generation"], 0, [], []
        while True:
            page = self.service.deltas(self.staff, after, ceiling, limit, pinned)
            ids.extend(page["pending"])
            withdrawn.extend(page["withdrawn"])
            total = page["pending_total"]
            if not page["has_more"]:
                return ids, withdrawn, total
            after = page["after"]

    def test_pending_list_does_not_depend_on_page_size(self):
        self.arrival()
        small = self.traverse(6)
        large = self.traverse(12)
        # Twenty-four attachments arrived, two were withdrawn, so the same batch is twenty-two
        # items to chase whether the reader takes six or twelve at a time.
        self.assertEqual(small[2], 22)
        self.assertEqual(large[2], 22)
        self.assertEqual(sorted(small[0]), sorted(large[0]))
        self.assertEqual(len(small[0]), 22)
        self.assertEqual(small[1], ["att7", "att9"])
        self.assertFalse(set(small[1]) & set(small[0]))
        # A publication that actually carries the attachments clears them from the list.
        self.publish(self.started, "catalog-all")
        settled = self.traverse(6)
        self.assertEqual(settled[2], 0)
        self.assertEqual(settled[1], ["att7", "att9"])

    def test_withdrawn_items_are_listed_once_on_their_newest_change(self):
        self.arrival()
        sheet = self.service.handoff(self.staff)
        self.assertEqual(sheet["withdrawn"], ["att7", "att9"])
        self.assertEqual(sheet["withdrawn_total"], 2)
        self.assertNotIn("att7", sheet["pending"])
        self.assertNotIn("att9", sheet["pending"])

    def test_pinned_edition_survives_publication_mid_traversal(self):
        self.arrival()
        first = self.service.deltas(self.staff, 0, None, 6)
        pinned, ceiling = first["published_generation"], first["ceiling"]
        # A new catalog is published while the editor is still on the first page. It carries
        # every attachment, but the handoff sheet names the earlier edition, so its pending
        # list must keep reading the batch against that earlier edition.
        self.publish(self.started, "mid-traversal")
        after = first["after"]
        seen = list(first["pending"])
        while True:
            page = self.service.deltas(self.staff, after, ceiling, 6, pinned)
            seen.extend(page["pending"])
            self.assertEqual(page["published_generation"], pinned)
            if not page["has_more"]:
                break
            after = page["after"]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(set(seen), {f"att{index}" for index in range(24)} - {"att7", "att9"})
        self.assertEqual(self.service.handoff(self.staff, ceiling, pinned)["pending_total"], 22)

    def test_rollback_does_not_hide_unpublished_attachments(self):
        self.arrival()
        cataloged = self.publish(self.started, "catalog-all")
        self.service.edit(self.staff, "rollback",
                          {"expected_generation": cataloged["generation"],
                           "target_generation": self.started}, "restore-old")
        sheet = self.service.handoff(self.staff)
        self.assertEqual(sheet["pending_total"], 22)
        self.assertEqual(sheet["withdrawn_total"], 2)

    def test_resume_after_interruption_neither_repeats_nor_drops_items(self):
        self.arrival(count=2400, withdrawn=(), prefix="bulk")
        first = self.service.deltas(self.staff, 0, None, 100)
        ceiling, pinned = first["ceiling"], first["published_generation"]
        collected = self.service.handoff(self.staff, ceiling, pinned)
        seen, after = [], 0
        while True:
            page = self.service.deltas(self.staff, after, ceiling, 100, pinned)
            seen.extend(page["pending"])
            if not page["has_more"]:
                break
            after = page["after"]
        self.assertEqual(len(seen), len(set(seen)))
        self.assertEqual(seen, collected["pending"])
        self.assertEqual(len(seen), 2400)
        # Replaying the full traversal yields the same items, in the same order.
        self.assertEqual(self.traverse(100, pinned)[0], seen)

    def test_unknown_edition_and_conflicting_pins_are_rejected(self):
        self.arrival()
        with self.assertRaises(BusinessError):
            self.service.handoff(self.staff, generation=99)
        with self.assertRaises(BusinessError):
            self.service.handoff(self.staff, generation=self.started,
                                 published_generation=self.started + 1)

    def test_six_cataloged_at_handoff_leave_sixteen_to_chase(self):
        # Six of the new attachments are taken into the catalog five minutes before handoff.
        # The remaining eighteen arrive during the half hour, two of them withdrawn, leaving
        # exactly sixteen items to chase against the newest edition.
        six = [{"id": f"att{index}", "sequence": 1,
                "record": {"id": f"att{index}", "title": f"附件 {index}"}} for index in range(6)]
        self.service.edit(self.staff, "ingest", {"events": six}, "first-six")
        cataloged = self.publish(self.started, "catalog-six")
        rest = [{"id": f"att{index}", "sequence": 1,
                 "record": {"id": f"att{index}", "title": f"附件 {index}"}}
                for index in range(6, 24)]
        rest += [{"id": "att8", "sequence": 2, "withdrawn": True},
                 {"id": "att11", "sequence": 2, "withdrawn": True}]
        self.service.edit(self.staff, "ingest", {"events": rest}, "remaining")
        latest = self.service.handoff(self.staff)
        self.assertEqual(latest["published_generation"], cataloged["generation"])
        self.assertEqual(latest["pending_total"], 16)
        self.assertEqual(latest["withdrawn"], ["att8", "att11"])
        self.assertFalse({f"att{index}" for index in range(6)} & set(latest["pending"]))
        # The previous edition did not carry any of the twenty-four yet, so the same range
        # reports all twenty-two challenges and no cataloged items.
        previous = self.service.handoff(self.staff, generation=self.started)
        self.assertEqual(previous["published_generation"], self.started)
        self.assertEqual(previous["pending_total"], 22)
        self.assertEqual(previous["withdrawn_total"], 2)
        # Resuming the same traversal on either pin returns the same numbers for every page size.
        self.assertEqual(self.traverse(6)[2], 16)
        self.assertEqual(self.traverse(12)[2], 16)
        self.assertEqual(self.traverse(6, self.started)[2], 22)
