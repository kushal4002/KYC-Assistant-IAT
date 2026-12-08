from evidence_ingestion.evidence_store import DB_PATH, init


if __name__ == "__main__":
    init(schema_only=True)
    print(f"KYC ingestion tables ready at {DB_PATH}.")
