import unittest
from unittest.mock import patch
from urllib.error import URLError

from evidence_retrieval.case_search import retrieve


class EvidenceRetrievalTest(unittest.TestCase):
    def test_keyword_fallback_keeps_matching_case_evidence(self):
        docs = [{
            "id": "1", "kind": "identity", "filename": "identity.txt", "source": "Extracted",
            "fields": {"expiry": "2026-11-03"}, "pages": ["Expiry date: 2026-11-03"], "extraction_note": "",
        }]
        with patch("evidence_retrieval.case_search.ollama", side_effect=URLError("offline")):
            results, mode = retrieve("What is the expiry date?", docs)
        self.assertEqual(mode, "Keyword retrieval")
        self.assertTrue(results)
        self.assertTrue(all(item["document_id"] == "1" for item in results))
        self.assertIn("2026-11-03", results[0]["text"])


if __name__ == "__main__":
    unittest.main()
