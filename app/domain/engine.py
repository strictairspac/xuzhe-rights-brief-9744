from .clauses import Clause, EFFECT_ORDER, compact, criterion, day, revision


def work_documents(records, key):
    exact, abbreviations = [], []
    for row in records:
        if row.get("kind") != "contract":
            continue
        try:
            if key == compact(row.get("work")) or key == compact(row["id"]):
                exact.append(row)
            elif key in {compact(alias) for alias in row.get("aliases", [])}:
                abbreviations.append(row)
        except (ValueError, TypeError):
            continue
    return exact or abbreviations


def select_clauses(records, document, policy, scope):
    relevant, malformed = [], 0
    for row in records:
        if row.get("kind") != "clause" or row.get("contract") != document["id"] or row.get("version") != document["revision"]:
            continue
        try:
            clause = Clause.parse(row, document, policy)
        except ValueError:
            malformed += 1
            continue
        specificity = clause.scope.specificity(*scope)
        if specificity is not None:
            relevant.append((specificity, clause))
    return relevant, malformed


def evaluate(query, records, policy, context):
    key = compact(query.get("text", ""))
    if not key or not {"territory", "language", "format"} <= query.keys():
        return {"items": [], "status": "clarify", "required": ["text", "territory", "language", "format"]}
    territory = criterion(query["territory"], policy["countries"], "distribution territory")
    language = criterion(query["language"], policy["languages"], "distribution language")
    medium = policy["formats"][criterion(query["format"], policy["formats"], "distribution medium")]
    as_of = day(query.get("day", policy["date"]))
    scope = (territory, language, medium, as_of)
    citation = query.get("citation")
    if citation is not None and (not isinstance(citation, str) or len(citation) > 100):
        raise ValueError("invalid citation request")
    documents = work_documents(records, key)
    if len(documents) != 1:
        return {"items": [], "status": "ask_for_title" if not documents else "ambiguous_work"}
    document = documents[0]
    revision(document.get("revision"))
    if as_of < day(document.get("version_day")):
        return {"items": [], "status": "current_contract_not_yet_effective"}
    relevant, malformed = select_clauses(records, document, policy, scope)
    if malformed:
        return {"items": [], "status": "require_contract_review"}
    if not relevant:
        return {"items": [], "status": "insufficient_disclosable_evidence"}
    winning_scope = max(scope_key for scope_key, _ in relevant)
    decisive = [row for scope_key, row in relevant if scope_key == winning_scope]
    precedence = max(EFFECT_ORDER[row.effect] for row in decisive)
    winners = [row for row in decisive if EFFECT_ORDER[row.effect] == precedence]
    role = context["role"]
    visible = [row for row in winners if role in row.summary_roles]
    if not visible:
        return {"items": [], "status": "insufficient_disclosable_evidence"}
    if citation is not None:
        visible = [row for row in visible if row.key == citation]
        if not visible:
            return {"items": [], "status": "citation_unavailable"}
    visible.sort(key=lambda row: (row.locator, row.key))
    citations = [row.evidence(role, document) for row in visible]
    effect = visible[0].effect
    summaries = list(dict.fromkeys(row.reason for row in visible))
    return {"items": citations, "status": {"allow": "allowed", "reserve": "reserved", "deny": "denied"}[effect],
            "scope": {"territory": territory, "language": language, "format": medium, "day": as_of},
            "work": document["work"], "answer": " ".join(summaries), "contract_revision": document["revision"]}
