import math
import re
from collections import Counter
from urllib.error import HTTPError, URLError

from ollama_client import EMBED_MODEL, ollama
from evidence_retrieval.document_chunks import candidates

STOP = set("a for and in it is to of this are be the which can on or with what was has my".split())


def tokens(value):
    return Counter(word for word in re.findall(r"[^\W_]+", value.casefold()) if word not in STOP)


def cosine(first, second):
    norm = math.sqrt(sum(value * value for value in first) * sum(value * value for value in second))
    return sum(a * b for a, b in zip(first, second, strict=True)) / norm if norm else 0


def retrieve(question, docs):
    query = tokens(question)

    def overlap(item):
        words = tokens(f"{item['label']} {item['text']}")
        return sum(min(count, words[word]) for word, count in query.items()) / max(1, sum(query.values()))

    pool = sorted(candidates(docs), key=overlap, reverse=True)
    # Keep lexical matches and at least one candidate from each available evidence file where possible.
    first_by_doc = {}
    for item in pool:
        first_by_doc.setdefault(item["document_id"], item)
    pool = pool[:22] + [item for item in first_by_doc.values() if item not in pool[:22]][:10]
    if not pool:
        return [], "Case records"
    try:
        embedded = ollama("/api/embed", {"model": EMBED_MODEL,
                                        "input": [question, *(f"{i['label']}\n{i['text']}" for i in pool)]}, timeout=28)
        query_vector, *vectors = embedded["embeddings"]
        rankings = [0.55 * cosine(query_vector, v) + 0.45 * overlap(item)
                    for item, v in zip(pool, vectors, strict=True)]
        mode = "Hybrid retrieval"
    except (HTTPError, URLError, TimeoutError, KeyError, ValueError, TypeError):
        rankings = [overlap(item) for item in pool]
        mode = "Keyword retrieval"
    selected, counts = [], Counter()
    for _, item in sorted(zip(rankings, pool), key=lambda entry: entry[0], reverse=True):
        if counts[item["document_id"]] < 3:
            selected.append(item)
            counts[item["document_id"]] += 1
        if len(selected) == 6:
            break
    return selected, mode
