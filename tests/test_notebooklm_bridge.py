import json
import tempfile
import unittest
from pathlib import Path

from tools.notebooklm_bridge import NotebookLMBridge


class FakeProvider:
    def __init__(self):
        self.notebooks = [{"id": "nb-1", "title": "CryptoBot DeFi Research"}]
        self.sources = {}
        self.created = 0
        self.added = 0

    def list_notebooks(self):
        return list(self.notebooks)

    def create_notebook(self, title):
        self.created += 1
        row = {"id": "nb-new", "title": title}
        self.notebooks.append(row)
        return row

    def list_sources(self, notebook_id):
        return list(self.sources.get(notebook_id, []))

    def add_source_file(self, notebook_id, file_path, title):
        self.added += 1
        row = {"id": "source-{}".format(self.added), "title": title, "state": "ACTIVE"}
        self.sources.setdefault(notebook_id, []).append(row)
        return row

    def add_source_url(self, notebook_id, url, title):
        return self._add(notebook_id, title)

    def add_source_text(self, notebook_id, text, title):
        return self._add(notebook_id, title)

    def _add(self, notebook_id, title):
        self.added += 1
        row = {"id": "source-{}".format(self.added), "title": title, "state": "ACTIVE"}
        self.sources.setdefault(notebook_id, []).append(row)
        return row

    def source_details(self, source_id):
        for rows in self.sources.values():
            for row in rows:
                if row["id"] == source_id:
                    return row
        raise AssertionError("unknown source")

    def query(self, notebook_id, question):
        return {"answer": "Supported answer", "citations": [{"source_id": "source-1"}]}

    def usage(self):
        return {"plan": "Pro", "remaining": 10}


class NotebookLMBridgeTests(unittest.TestCase):
    def test_curated_catalog_sources_pass_publication_preflight(self):
        bridge = NotebookLMBridge()
        catalog = bridge._catalog()
        paths = [row["path"] for row in catalog["documents"]]
        sizes = [bridge._safe_source_file(bridge.repository_root / path).stat().st_size
                 for path in paths]
        self.assertEqual(len(paths), 11)
        self.assertGreater(sum(sizes), 0)

    def _fixture(self, root):
        root = Path(root)
        report_dir = root / "docs" / "quant-lab"
        report_dir.mkdir(parents=True)
        report = report_dir / "pilot.md"
        report.write_text("Consolidated experiment result.\n", encoding="utf-8")
        catalog = root / "catalog.json"
        catalog.write_text(json.dumps({
            "schema_version": 1,
            "notebooks": [{"slug": "defi", "title": "CryptoBot DeFi Research", "notebook_id": "nb-1"}],
            "documents": [{"path": "docs/quant-lab/pilot.md", "published": {}}],
        }), encoding="utf-8")
        provider = FakeProvider()
        bridge = NotebookLMBridge(catalog_path=catalog, provider=provider, repository_root=root)
        return bridge, provider, catalog, report

    def test_notebook_creation_reuses_exact_existing_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge, provider, _, _ = self._fixture(tmp)
            result = bridge.create_notebook("CryptoBot DeFi Research")
            self.assertTrue(result["reused"])
            self.assertEqual(result["id"], "nb-1")
            self.assertEqual(provider.created, 0)

    def test_publish_is_idempotent_and_verified_before_catalog_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge, provider, catalog_path, report = self._fixture(tmp)
            first = bridge.publish_report("defi", report)
            second = bridge.publish_report("defi", report)
            self.assertTrue(first["verified"])
            self.assertFalse(first["duplicate"])
            self.assertTrue(second["duplicate"])
            self.assertEqual(provider.added, 1)
            saved = json.loads(catalog_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["documents"][0]["published"]["defi"], "source-1")

    def test_sensitive_extension_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge, _, _, _ = self._fixture(tmp)
            private_db = Path(tmp) / "docs" / "quant-lab" / "operations.sqlite"
            private_db.write_bytes(b"private")
            with self.assertRaises(ValueError):
                bridge.publish_report("defi", private_db)

    def test_credential_like_source_content_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge, _, _, report = self._fixture(tmp)
            report.write_text("API_KEY=abcd12345678901234567890\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                bridge.publish_report("defi", report)

    def test_private_or_credential_bearing_urls_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge, _, _, _ = self._fixture(tmp)
            with self.assertRaises(ValueError):
                bridge.add_source("defi", "bad", url="https://example.org/doc?api_key=secret")

    def test_query_preserves_answer_and_citations(self):
        with tempfile.TemporaryDirectory() as tmp:
            bridge, _, _, _ = self._fixture(tmp)
            result = bridge.ask("defi", "Summarize the frozen D02 hypothesis.")
            self.assertEqual(result["citations"][0]["source_id"], "source-1")

    def test_cli_parser_exposes_notebooklm_commands(self):
        from tools_cli import build_parser
        parser = build_parser()
        for argv in (["notebooklm", "status"], ["notebooklm", "search", "defi", "frozen signal"],
                     ["notebooklm", "publish", "defi", "research/quant_lab/reports/pilot.md"],
                     ["notebooklm", "usage"]):
            self.assertIsNotNone(parser.parse_args(argv).func)


if __name__ == "__main__":
    unittest.main()
