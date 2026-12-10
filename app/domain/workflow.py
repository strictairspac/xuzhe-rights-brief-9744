from hashlib import sha256
import json
import re

from .clauses import Clause, ID, day, revision


CODE = re.compile(r"[a-z][a-z0-9-]{1,30}")


def document_for(records, key):
    if not isinstance(key, str) or not ID.fullmatch(key):
        raise ValueError("invalid contract ID")
    doc = next((row for row in records if row["id"] == key and row.get("kind") == "contract"), None)
    if doc is None:
        raise ValueError("contract is unavailable")
    return doc


def canonical_proof(document, rows, context):
    serialized = json.dumps({"contract": document, "clauses": rows, "generation": context["generation"]},
                            sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
    return sha256(serialized).hexdigest()


def build_amendment(payload, records, policy, context):
    document = document_for(records, payload.get("contract"))
    old = revision(payload.get("base_revision"))
    if document["revision"] != old:
        raise ValueError("contract changed after amendment was prepared")
    activation = day(payload.get("version_day"))
    if activation <= day(document["version_day"]) or activation > day(policy["date"]):
        raise ValueError("amendment effective day must advance the active contract and already have arrived")
    next_doc = {**document, "revision": old + 1, "version_day": activation}
    supplied = payload.get("clauses")
    if not isinstance(supplied, list) or not 1 <= len(supplied) <= 20:
        raise ValueError("supply the complete replacement schedule of one to twenty clauses")
    draft, locators = {}, set()
    mandatory = {"code", "territory", "language", "format", "from_day", "until_day", "effect", "locator",
                 "summary_roles", "quote_roles", "public_reason", "excerpt"}
    for fields in supplied:
        if not isinstance(fields, dict) or set(fields) != mandatory:
            raise ValueError("clause does not match the amendment schema")
        code = fields["code"]
        if not isinstance(code, str) or not CODE.fullmatch(code) or code in draft:
            raise ValueError("use a unique short citation code for each document amendment")
        row = {key: value for key, value in fields.items() if key != "code"}
        row.update(id=f"{document['id']}:v{next_doc['revision']}:{code}", kind="clause", contract=document["id"],
                   version=next_doc["revision"])
        clause = Clause.parse(row, next_doc, policy)
        if clause.scope.until_day <= activation or clause.locator in locators:
            raise ValueError("clause section is repeated or expires before amendment publication")
        locators.add(clause.locator)
        draft[code] = row
    ordered = [draft[code] for code in sorted(draft)]
    return next_doc, ordered, canonical_proof(next_doc, ordered, context)


def apply(command, payload, records, policy, context):
    if command not in {"verify_amendment", "publish_amendment"}:
        raise ValueError("unknown rights amendment action")
    if context["role"] != "publisher":
        raise ValueError("copyright publisher required to handle replacement contract quotes")
    document, rows, checksum = build_amendment(payload, records, policy, context)
    current = [row for row in records if row.get("kind") == "clause" and row.get("contract") == document["id"]
               and row.get("version") == document["revision"] - 1]
    response = {"contract": document["id"], "revision": document["revision"], "checksum": checksum,
                "active_citations": [row["id"] for row in rows], "superseded": len(current)}
    if command == "verify_amendment":
        return {"response": response}
    if payload.get("checksum") != checksum:
        raise ValueError("amendment checksum does not match the current verified schedule")
    return {"changes": [document, *rows], "response": response}
