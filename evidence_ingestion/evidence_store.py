import json
import os
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = Path(os.environ.get("KYC_DB", ROOT / "data" / "kyc.sqlite3"))
KB = ROOT / "demo_evidence"
DEMO_ENABLED = os.environ.get("KYC_DEMO", "1") == "1"
POLICY = json.loads(Path(os.environ.get("KYC_POLICY", ROOT / "evidence_ingestion" / "review_policy.yaml")).read_text(encoding="utf-8"))
DOCUMENT_TYPES = {"identity": "Identity document", "address": "Proof of address", "other": "Supporting evidence"}
FIELDS = ("name", "dob", "address", "expiry", "issued")
FIELD_LABELS = {"name": "full name", "dob": "date of birth", "address": "address",
                "expiry": "expiry date", "issued": "issue date"}
REQUIRED_FIELDS = {"identity": ("name", "dob", "expiry"), "address": ("name", "address", "issued"), "other": ()}
MAX_UPLOAD = 10 * 1024 * 1024


@contextmanager
def database():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    try:
        with db:
            yield db
    finally:
        db.close()

# Initialize the database schema and optionally fill it with demo data.
def init(*, schema_only=False):
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS customers (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, dob TEXT NOT NULL,
                address TEXT NOT NULL, risk TEXT NOT NULL, review_due TEXT NOT NULL,
                segment TEXT NOT NULL, demo INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY, case_id TEXT REFERENCES customers(id) NOT NULL,
                kind TEXT NOT NULL, filename TEXT NOT NULL, data BLOB NOT NULL,
                uploaded TEXT NOT NULL, pages TEXT NOT NULL, fields TEXT NOT NULL,
                source TEXT NOT NULL, extraction_note TEXT NOT NULL,
                archived INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_documents_case ON documents(case_id);
            CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY);
        """)
        db.execute("BEGIN IMMEDIATE")
        if "archived" not in {row["name"] for row in db.execute("PRAGMA table_info(documents)")}:
            db.execute("ALTER TABLE documents ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        if schema_only:
            return
        if not db.execute("SELECT 1 FROM settings WHERE key='initialized'").fetchone():
            if DEMO_ENABLED:
                seed(db)
            db.execute("INSERT INTO settings VALUES ('initialized')")

# Validate that a string is in the ISO date format (YYYY-MM-DD) and return a date object.
def isodate(value, label):
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"Enter {label} as YYYY-MM-DD.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"Enter a valid {label}.") from None

# Validate and normalize the fields from the payload, ensuring they meet length and format requirements.
def field_values(payload):
    values = {key: str(payload.get(key) or "").strip() for key in FIELDS}
    for key, value in values.items():
        if len(value) > (500 if key == "address" else 160):
            raise ValueError(f"The {FIELD_LABELS[key]} is too long.")
        if value and key in {"dob", "expiry", "issued"}:
            isodate(value, FIELD_LABELS[key])
    return values

# Save or update a customer record in the database, validating required fields and formats.
def save_customer(db, payload, case_id=None):
    values = field_values(payload)
    due = str(payload.get("review_due") or "").strip()
    risk = payload.get("risk", "Standard")
    segment = str(payload.get("segment") or "Individual").strip()
    if not all(values[key] for key in ("name", "dob", "address")):
        raise ValueError("Enter the customer's full name, date of birth and address.")
    if date.fromisoformat(values["dob"]) > date.today():
        raise ValueError("Date of birth cannot be in the future.")
    isodate(due, "review due date")
    if risk not in ("Standard", "Elevated", "High") or not segment or len(segment) > 60:
        raise ValueError("Enter a valid risk tier and customer segment.")
    arguments = (values["name"], values["dob"], values["address"], risk, due, segment)
    if case_id:
        db.execute("UPDATE customers SET name=?,dob=?,address=?,risk=?,review_due=?,segment=? WHERE id=?",
                   (*arguments, case_id))
    else:
        case_id = "KYC-" + uuid4().hex[:8].upper()
        db.execute("INSERT INTO customers VALUES (?,?,?,?,?,?,?,0)", (case_id, *arguments))
    return case_id

def normal(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.findall(r"\w+", value))


def seed(db):
    sources = json.loads((KB / "demo_manifest.json").read_text(encoding="utf-8"))
    fixtures = [
        fixture
        for source in sources
        for fixture in json.loads((KB / source["path"]).read_text(encoding="utf-8"))
    ]
    today = date.today()
    for idx, fixture in enumerate(fixtures, 1):
        name, risk, due, identity, proof = (
            fixture[key] for key in ("name", "risk", "review_offset", "identity", "proof")
        )
        case_id = f"KYC-{1040 + idx}"
        dob = date(1980 + idx, idx, 11 + idx).isoformat()
        address = f"{10 + idx} Juniper Lane, Example City"
        db.execute("INSERT INTO customers VALUES (?,?,?,?,?,?,?,1)",
                   (case_id, name, dob, address, risk, (today + timedelta(days=due)).isoformat(), "Individual"))
        if identity != "missing":
            expiry = today + timedelta(days={"expired": -34, "soon": 27}.get(identity, 450 + idx))
            evidence_name = "Noah J Williams" if identity == "conflict" else name
            body = f"SYNTHETIC DEMO EVIDENCE\nFull name: {evidence_name}\nDate of birth: {dob}\nExpiry date: {expiry}\n"
            add_document(db, case_id, "identity", "identity-record.txt", body.encode())
        if proof != "missing":
            issued = today - timedelta(days=114 if proof == "old" else 20 + idx)
            evidence_address = "72 Willow Avenue, Example City" if proof == "mismatch" else address
            body = f"SYNTHETIC DEMO EVIDENCE\nFull name: {name}\nAddress: {evidence_address}\nIssue date: {issued}\n"
            add_document(db, case_id, "address", "address-statement.txt", body.encode())


def documents(db, case_id, include_pages=False):
    columns = """id,case_id,kind,filename,length(data) AS size,uploaded,
                 fields,source,extraction_note,archived""" + (",pages" if include_pages else "")
    result = [dict(row) for row in db.execute(
        f"SELECT {columns} FROM documents WHERE case_id=? ORDER BY uploaded DESC,rowid DESC", (case_id,))]
    for item in result:
        item["fields"] = json.loads(item["fields"])
        if include_pages:
            item["pages"] = json.loads(item["pages"])
    return result

#  This is parser function that extracts text from PDF and TXT files, and validates PNG/JPEG files. It also attempts to extract certain fields based on regex patterns.
def extract_document(filename, contents, kind):   
    suffix = Path(filename).suffix.lower()
    note = ""
    if suffix == ".pdf" and contents.startswith(b"%PDF-"):
        try:
            from pypdf import PdfReader
            from io import BytesIO

            reader = PdfReader(BytesIO(contents))
            if reader.is_encrypted:
                raise ValueError("Upload an unlocked PDF to extract its text.")
            pages = [(reader.pages[i].extract_text() or "").strip()[:12000] for i in range(min(len(reader.pages), 40))]
            if len(reader.pages) > 40:
                note = "Indexed the first 40 PDF pages."
        except ImportError:
            raise ValueError("Install the dependencies in requirements.txt to process PDFs.") from None
        except ValueError:
            raise
        except Exception:
            raise ValueError("This PDF could not be read. Try exporting a fresh copy.") from None
    elif suffix == ".txt":
        try:
            pages = [contents.decode("utf-8-sig")[:120000]]
        except UnicodeDecodeError:
            raise ValueError("Save text evidence as UTF-8 and upload it again.") from None
        if len(contents) > 120000:
            note = "Text extraction is limited to the first 120,000 characters."
    elif (suffix == ".png" and contents.startswith(b"\x89PNG\r\n\x1a\n")) or (
        suffix in (".jpg", ".jpeg") and contents.startswith(b"\xff\xd8\xff")
    ):
        pages = []
    else:
        raise ValueError("Choose a valid PDF, UTF-8 TXT, PNG or JPEG file.")
    if not any(page.strip() for page in pages):
        note = "No readable text was extracted. Enter observed fields from the original document."

    aliases = {
        "name": r"customer name|full name|holder name|name",
        "dob": r"date of birth|birth date|dob",
        "address": r"residential address|mailing address|address",
        "expiry": r"date of expiry|expiry date|expiration date|expires on|expiry|expiration",
        "issued": r"date of issue|issue date|statement date|issued on|issued",
    }
    joined = "\n".join(pages)
    fields = {}
    if kind == "other":
        return pages, fields, note
    for key, labels in aliases.items():
        matches = re.findall(rf"^[ \t]*(?:{labels})[ \t]*[:=][ \t]*([^\r\n]+)", joined, re.I | re.M)
        if len({normal(match) for match in matches}) != 1:
            continue
        value = matches[0].strip()
        try:
            fields.update({key: field_values({key: value})[key]})
        except ValueError:
            continue
    return pages, fields, note


def add_document(db, case_id, kind, filename, contents):
    if kind not in DOCUMENT_TYPES:
        raise ValueError("Select a supported document type.")
    filename = re.split(r"[/\\]", filename)[-1].strip()
    if not filename or len(filename) > 180 or any(ord(char) < 32 for char in filename):
        raise ValueError("Choose a file with a valid name.")
    if not contents or len(contents) > MAX_UPLOAD:
        raise ValueError("Upload a file between 1 byte and 10 MB.")
    pages, fields, note = extract_document(filename, contents, kind)
    doc_id = uuid4().hex
    db.execute("""INSERT INTO documents (id,case_id,kind,filename,data,uploaded,pages,fields,source,extraction_note)
                  VALUES (?,?,?,?,?,strftime('%Y-%m-%dT%H:%M:%SZ','now'),?,?,?,?)""",
               (doc_id, case_id, kind, filename, contents, json.dumps(pages), json.dumps(fields), "Extracted", note))
    return doc_id
