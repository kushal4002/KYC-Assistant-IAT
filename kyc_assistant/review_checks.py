from datetime import date

from evidence_ingestion.evidence_store import (
    DOCUMENT_TYPES, FIELD_LABELS, POLICY, REQUIRED_FIELDS, documents, normal,
)


def analyze(case, docs, today=None):
    today = today or date.today()
    findings = []
    doc_results = {}
    due_offset = (date.fromisoformat(case["review_due"]) - today).days

    def finding(code, level, title, detail, question, doc=None):
        findings.append({"code": code, "severity": level, "title": title, "detail": detail,
                         "question": question, "document_id": doc["id"] if doc else None})

    if due_offset < 0:
        finding("overdue", "high", "KYC review overdue", f"The scheduled review was due {case['review_due']}.",
                "When can the current KYC refresh be completed?")
    elif due_offset <= POLICY["review_due_soon_days"]:
        finding("due_soon", "warning", "KYC review due soon", f"The scheduled review is due {case['review_due']}.",
                "Who will own the upcoming KYC refresh?")

    for kind in POLICY["required_document_types"]:
        if not any(doc["kind"] == kind and not doc["archived"] for doc in docs):
            label = DOCUMENT_TYPES[kind].lower()
            finding("missing", "high", f"Missing {label}", "No evidence of this type has been uploaded.",
                    f"Can the customer provide a current {label}?")

    for doc in docs:
        if doc["archived"]:
            doc_results[doc["id"]] = "Archived"
            continue
        start = len(findings)
        kind, fields = doc["kind"], doc["fields"]
        ref = doc["filename"]
        missing = [FIELD_LABELS[key] for key in REQUIRED_FIELDS[kind] if not fields.get(key)]
        if missing:
            finding("incomplete", "warning", "Evidence fields need verification",
                    f"{ref} has no recorded value for {', '.join(missing)}.",
                    f"What does the original evidence show for {', '.join(missing)}?", doc)
        for key in ("name", "dob", "address"):
            if fields.get(key) and normal(fields[key]) != normal(case[key]):
                label = FIELD_LABELS[key]
                finding("conflict", "high", f"{label.capitalize()} differs",
                        f"Customer record: {case[key]}. {ref}: {fields[key]}.",
                        f"Which {label} is correct, and what evidence confirms it?", doc)
        expiry = fields.get("expiry")
        if expiry:
            remaining = (date.fromisoformat(expiry) - today).days
            if remaining < 0:
                finding("expired", "high", "Document expired", f"{ref} expired on {expiry}.",
                        "Can the customer provide a valid replacement document?", doc)
            elif remaining <= POLICY["identity_expiring_soon_days"]:
                finding("expiring", "warning", "Document expiring soon", f"{ref} expires on {expiry}.",
                        "When will renewed identification be available?", doc)
        issued = fields.get("issued")
        if issued:
            age = (today - date.fromisoformat(issued)).days
            if age < 0 or (expiry and date.fromisoformat(expiry) < date.fromisoformat(issued)):
                finding("date_conflict", "high", "Document dates conflict", f"{ref} contains inconsistent issue or expiry dates.",
                        "What are the dates shown on the original document?", doc)
            elif kind == "address" and age > POLICY["address_max_age_days"]:
                finding("stale_address", "warning", "Proof of address is out of date",
                        f"{ref} was issued {age} days ago. The configured limit is {POLICY['address_max_age_days']} days.",
                        "Can the customer provide a more recent proof of address?", doc)
        levels = {item["severity"] for item in findings[start:]}
        doc_results[doc["id"]] = ("Follow up" if "high" in levels else "Check needed" if levels
                                  else "Reviewed fields" if fields and any(fields.values()) else "Stored")

    state = "Action required" if any(f["severity"] == "high" for f in findings) else "Needs review" if findings else "Up to date"
    return {"status": state, "days_to_review": due_offset, "findings": findings, "document_status": doc_results}


def overview(db):
    cases = []
    for row in db.execute("SELECT * FROM customers"):
        case = dict(row)
        docs = documents(db, case["id"])
        verdict = analyze(case, docs)
        cases.append({key: case[key] for key in ("id", "name", "risk", "segment", "review_due", "demo")} |
                     verdict | {"document_count": len(docs)})
    priority = {"Action required": 0, "Needs review": 1, "Up to date": 2}
    return sorted(cases, key=lambda case: (priority[case["status"]], case["review_due"], case["id"]))


def summary(case, docs, verdict):
    names = {doc["id"]: doc["filename"] for doc in docs}
    lines = [f"# KYC refresh review — {case['id']}", "",
             f"Customer: {case['name']}", f"Risk tier: {case['risk']}", f"Status: {verdict['status']}",
             f"Prepared: {date.today()}", f"Scheduled review: {case['review_due']}",
             "Draft for compliance analyst review.", ""]
    if case["demo"]:
        lines.extend(["Synthetic demonstration case.", ""])
    lines.extend(["## Evidence on file", "", "Customer master record"])
    for doc in docs:
        fields = " | ".join(f"{FIELD_LABELS[key]}: {value}" for key, value in doc["fields"].items() if value)
        archived = ", archived" if doc["archived"] else ""
        lines.append(f"- {doc['filename']} ({DOCUMENT_TYPES[doc['kind']]}, {doc['source']}, {doc['id']}{archived})"
                     + (f" — {fields}" if fields else " — no observed fields"))
    lines.extend(["", "## Findings", ""])
    for item in verdict["findings"]:
        source = names.get(item["document_id"], "Customer record / evidence inventory")
        lines.append(f"- **{item['title']}** — {item['detail']} (Evidence: {source})")
    if not verdict["findings"]:
        lines.append("No issues found in the recorded fields and documents checked.")
    lines.extend(["", "## Outstanding questions", ""])
    lines.extend(f"- {question}" for question in dict.fromkeys(f["question"] for f in verdict["findings"]))
    if not verdict["findings"]:
        lines.append("No outstanding questions from the configured checks.")
    return "\n".join(lines) + "\n"
