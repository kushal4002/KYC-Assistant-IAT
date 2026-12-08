from kyc_assistant.review_checks import analyze
from evidence_ingestion.evidence_store import documents


def load_customer(db, case_id):
    row = db.execute("SELECT * FROM customers WHERE id=?", (case_id,)).fetchone()
    if not row:
        raise LookupError("Customer case not found.")
    return dict(row)


def load_evidence(db, customer, *, include_pages=False):
    evidence = documents(db, customer["id"], include_pages=include_pages)
    return evidence, analyze(customer, evidence)
