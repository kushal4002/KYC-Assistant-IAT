from evidence_ingestion.evidence_store import DB_PATH, database, init


def main():
    init()
    with database() as db:
        customers = db.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        evidence = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    print(f"KYC ingestion ready at {DB_PATH}. {customers} customers and {evidence} evidence files.")


if __name__ == "__main__":
    main()
