from evidence_ingestion.evidence_store import DOCUMENT_TYPES, FIELD_LABELS


def candidates(docs):
    items = []
    for doc in docs:
        details = "; ".join(f"{FIELD_LABELS[key]}: {value}" for key, value in doc["fields"].items() if value)
        common = {"document_id": doc["id"], "filename": doc["filename"]}
        items.append(common | {"label": f"{doc['filename']} · observed fields",
                               "text": f"{DOCUMENT_TYPES[doc['kind']]} | {doc['source']} | "
                                       f"{details or 'No observed fields'} | {doc['extraction_note']}"})
        for number, page in enumerate(doc["pages"], 1):
            for offset in range(0, len(page), 750):
                excerpt = page[offset:offset + 900].strip()
                if excerpt:
                    items.append(common | {"label": f"{doc['filename']} · page {number}", "text": excerpt})
    return items
