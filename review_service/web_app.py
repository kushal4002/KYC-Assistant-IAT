import argparse
import base64
import hashlib
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

from kyc_assistant.case_context import load_customer, load_evidence
from kyc_assistant.review_checks import overview, summary
from kyc_assistant.ask_case import answer
from evidence_ingestion import evidence_store as store
from ollama_client import model_status

FRONTEND = store.ROOT / "review_dashboard" / "workspace.html"
INLINE_SCRIPT = re.compile(rb"<script>(.*?)</script>", re.DOTALL)


class Handler(BaseHTTPRequestHandler):
    # Keeping URLs and names out of development logs avoids incidental exposure of case identifiers.
    def log_request(self, code="-", size="-"):
        pass

    def respond(self, code, body, content_type, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        policy = ("default-src 'self'; style-src 'self' 'unsafe-inline'; "
                  "img-src 'self' data:; object-src 'none'; frame-ancestors 'none'; form-action 'self'")
        if content_type.startswith("text/html"):
            match = INLINE_SCRIPT.search(body)
            if match:
                digest = base64.b64encode(hashlib.sha256(match[1]).digest()).decode("ascii")
                policy += f"; script-src 'self' 'sha256-{digest}'"
        self.send_header("Content-Security-Policy", policy)
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def json(self, body, code=200):
        self.respond(code, json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def download(self, filename, body, content_type):
        self.respond(200, body, content_type,
                     {"Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe="")})

    def read_body(self, maximum):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("Invalid request length.") from None
        if not 0 < length <= maximum:
            self.close_connection = True
            raise ValueError("The request is empty or exceeds the size limit.")
        return self.rfile.read(length)

    def payload(self):
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Expected a JSON request.")
        try:
            value = json.loads(self.read_body(32_000))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise ValueError("Invalid JSON request.") from None
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object.")
        return value

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_PUT(self):
        self.dispatch("PUT")

    def dispatch(self, method):
        host = self.headers.get("Host", "")
        allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
        origin = self.headers.get("Origin")
        if host not in allowed or (origin and origin != f"http://{host}"):
            self.json({"error": "Use the local workspace URL."}, 403)
            return
        url = urlsplit(self.path)
        path = url.path
        try:
            if method == "GET" and path == "/":
                self.respond(200, FRONTEND.read_bytes(), "text/html; charset=utf-8")
            elif method == "GET" and path == "/api/model":
                self.json(model_status())
            elif path == "/api/cases" and method in {"GET", "POST"}:
                with store.database() as db:
                    if method == "GET":
                        result = {"cases": overview(db), "policy": store.POLICY,
                                  "today": store.date.today().isoformat()}
                    else:
                        result = {"id": store.save_customer(db, self.payload())}
                self.json(result, 200 if method == "GET" else 201)
            else:
                match = re.fullmatch(r"/api/cases/(KYC-[A-F0-9]{4,8})(?:/(summary|ask|documents)(?:/([a-f0-9]{32}))?)?", path)
                if not match:
                    raise LookupError("This page was not found.")
                self.case_route(method, *match.groups(), parse_qs(url.query))
        except LookupError as exc:
            self.json({"error": str(exc)}, 404)
        except ValueError as exc:
            self.json({"error": str(exc)}, 400)
        except RuntimeError as exc:
            self.json({"error": str(exc)}, 503)
        except Exception as exc:
            self.log_error("Request failed (%s)", type(exc).__name__)
            self.json({"error": "The request could not be completed."}, 500)

    def case_route(self, method, case_id, action, document_id, query):
        if document_id and action != "documents":
            raise LookupError("This action was not found.")
        with store.database() as db:
            case = load_customer(db, case_id)
            if method == "PUT" and action is None:
                result = {"id": store.save_customer(db, self.payload(), case_id)}
            elif method == "POST" and action == "documents" and not document_id:
                if self.headers.get_content_type() != "application/octet-stream":
                    raise ValueError("Upload the selected file as binary evidence.")
                filename = query.get("filename", [""])[0]
                kind = query.get("kind", [""])[0]
                contents = self.read_body(store.MAX_UPLOAD)
                result = {"id": store.add_document(db, case_id, kind, filename, contents)}
            elif action == "documents" and document_id and method in {"GET", "PUT"}:
                if method == "PUT":
                    payload = self.payload()
                    fields = store.field_values(payload)
                    changed = db.execute("""UPDATE documents SET archived=?,
                                          source=CASE WHEN fields = ? THEN source ELSE 'Analyst observed' END,
                                          fields=? WHERE id=? AND case_id=?""",
                                         (int(payload.get("archived") is True), json.dumps(fields),
                                          json.dumps(fields), document_id, case_id)).rowcount
                    if not changed:
                        raise LookupError("Evidence file not found.")
                    result = {"id": document_id}
                else:
                    document = db.execute("SELECT filename,data FROM documents WHERE id=? AND case_id=?",
                                          (document_id, case_id)).fetchone()
                    if not document:
                        raise LookupError("Evidence file not found.")
                    return self.download(document["filename"], document["data"], "application/octet-stream")
            elif (method == "GET" and action in {None, "summary"}) or (method == "POST" and action == "ask"):
                docs, verdict = load_evidence(db, case, include_pages=action == "ask")
                result = {"customer": case, "documents": docs, **verdict}
                if action == "summary":
                    report = summary(case, docs, verdict)
                    return self.download(f"{case_id}-review.md", report.encode(), "text/markdown; charset=utf-8")
            else:
                raise LookupError("This action was not found.")
        if action == "ask":
            question = self.payload().get("question")
            if not isinstance(question, str) or not 1 <= len(question.strip()) <= 1000:
                raise ValueError("Enter a question between 1 and 1,000 characters.")
            result = answer(question.strip(), case, [doc for doc in docs if not doc["archived"]], verdict)
        self.json(result, 201 if action == "documents" and method == "POST" else 200)


def main():
    parser = argparse.ArgumentParser(description="Run the local KYC Refresh workspace.")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    store.init()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"KYC Refresh is running at http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
