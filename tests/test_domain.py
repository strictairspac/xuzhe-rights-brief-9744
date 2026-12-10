from copy import deepcopy
from unittest import TestCase

from app.domain.contracts import ALL, DEMOS, POLICY, PRIMARY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply


PUBLISHER = {"actor": "rights-wu", "role": "publisher", "generation": 1}
VIEWER = {"actor": "distribution-ai", "role": "viewer", "generation": 1}
AMENDMENT = {
    "contract": "DOC-MAP", "base_revision": 1, "version_day": 68,
    "clauses": [{"code": "canada", "territory": "CA", "language": "en", "format": "audio", "from_day": 68,
                 "until_day": 365, "effect": "reserve", "locator": "C.1", "summary_roles": ALL,
                 "quote_roles": ["publisher"], "public_reason": "Canada audio rights require separate clearance.",
                 "excerpt": "Amendment C reserves Canadian audio for a separately negotiated schedule."}],
}


def join(records, changes):
    data = {row["id"]: row for row in records}
    data.update({row["id"]: row for row in changes})
    return list(data.values())


def approve(payload, records=RECORDS, context=PUBLISHER):
    draft = apply("verify_amendment", payload, records, POLICY, context)
    return {**payload, "checksum": draft["response"]["checksum"]}


class RightsBriefTests(TestCase):
    def test_seed_queries_respect_dates_and_format(self):
        for query, expected in DEMOS:
            with self.subTest(query=query):
                result = evaluate(query, RECORDS, POLICY, VIEWER)
                self.assertEqual(next((item["id"] for item in result["items"]), None), expected)

    def test_summary_viewer_cannot_read_raw_quote(self):
        limited = evaluate(PRIMARY, RECORDS, POLICY, VIEWER)
        legal = evaluate(PRIMARY, RECORDS, POLICY, PUBLISHER)
        self.assertEqual(limited["status"], legal["status"])
        self.assertIsNone(limited["items"][0]["quote"])
        self.assertIn("financial term", legal["items"][0]["quote"])
        self.assertNotIn("financial term", str(limited))

    def test_hidden_territory_reservation_blocks_global_grant_without_leaking_locator(self):
        request = {**PRIMARY, "territory": "FR"}
        limited = evaluate(request, RECORDS, POLICY, VIEWER)
        legal = evaluate(request, RECORDS, POLICY, PUBLISHER)
        self.assertEqual(limited, {"items": [], "status": "insufficient_disclosable_evidence"})
        self.assertEqual(legal["status"], "reserved")
        self.assertEqual(legal["items"][0]["section"], "B.3")

    def test_citation_is_invalidated_atomically_with_new_active_contract(self):
        write = apply("publish_amendment", approve(AMENDMENT), RECORDS, POLICY, PUBLISHER)
        rows = join(RECORDS, write["changes"])
        latest = evaluate(PRIMARY, rows, POLICY, VIEWER)
        self.assertEqual(latest["contract_revision"], 2)
        self.assertEqual(latest["status"], "reserved")
        self.assertEqual(latest["items"][0]["id"], "DOC-MAP:v2:canada")
        stale = evaluate({**PRIMARY, "citation": "DOC-MAP:v1:canada"}, rows, POLICY, VIEWER)
        self.assertEqual(stale, {"items": [], "status": "citation_unavailable"})

    def test_amendment_proof_binds_both_generation_and_clause_body(self):
        proof = approve(AMENDMENT)
        with self.assertRaisesRegex(ValueError, "checksum"):
            apply("publish_amendment", proof, RECORDS, POLICY, {**PUBLISHER, "generation": 2})
        update = deepcopy(proof)
        update["clauses"][0]["effect"] = "allow"
        with self.assertRaisesRegex(ValueError, "checksum"):
            apply("publish_amendment", update, RECORDS, POLICY, PUBLISHER)

    def test_unrelated_locale_stays_separate_in_duplicate_work_review(self):
        foil = {**RECORDS[0], "id": "DOC-AAA", "work": "Maple Letter"}
        result = evaluate(PRIMARY, [*RECORDS, foil], POLICY, VIEWER)
        self.assertEqual(result["status"], "ambiguous_work")
        self.assertFalse(result["items"])

    def test_malformed_active_clause_holds_answer_instead_of_broadening_scope(self):
        broken = {**RECORDS[4], "until_day": 1}
        rows = join(RECORDS, [broken])
        result = evaluate(PRIMARY, rows, POLICY, VIEWER)
        self.assertEqual(result, {"items": [], "status": "require_contract_review"})

    def test_a_deny_overrides_allow_at_equal_specificity(self):
        deny = {**RECORDS[3], "id": "DOC-MAP:v1:exception", "effect": "deny", "locator": "B.9"}
        result = evaluate(PRIMARY, [*RECORDS, deny], POLICY, VIEWER)
        self.assertEqual(result["status"], "denied")
        self.assertEqual(result["items"][0]["section"], "B.9")

    def test_quote_acl_cannot_outreach_summary_acl(self):
        update = deepcopy(AMENDMENT)
        update["clauses"][0]["summary_roles"] = ["publisher"]
        update["clauses"][0]["quote_roles"] = ALL
        with self.assertRaisesRegex(ValueError, "quote roles"):
            approve(update)
