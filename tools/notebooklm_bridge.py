"""Small provider-neutral bridge to NotebookLM's installed CLI.

The bridge deliberately delegates NotebookLM operations to the upstream CLI/MCP
instead of reimplementing its protocol. Credentials remain in the CLI's OS
protected store; subprocess output is never logged on failures.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, Sequence, Tuple
from urllib.parse import urlparse

ROOT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG_PATH = ROOT_DIR / "research" / "knowledge" / "notebooklm_catalog.json"
MAX_SOURCE_BYTES = 300_000
MAX_QUERY_OUTPUT_CHARS = 20_000


class NotebookLMError(RuntimeError):
    """Safe public error message without CLI stdout/stderr or credentials."""


class NotebookLMProvider(Protocol):
    """Provider contract. A first-party Google API adapter can implement this later."""

    def list_notebooks(self) -> List[Dict[str, Any]]: ...

    def list_sources(self, notebook_id: str) -> List[Dict[str, Any]]: ...

    def create_notebook(self, title: str) -> Dict[str, Any]: ...

    def add_source_file(self, notebook_id: str, file_path: Path, title: str) -> Dict[str, Any]: ...

    def add_source_url(self, notebook_id: str, url: str, title: str) -> Dict[str, Any]: ...

    def add_source_text(self, notebook_id: str, text: str, title: str) -> Dict[str, Any]: ...

    def source_details(self, source_id: str) -> Dict[str, Any]: ...

    def query(self, notebook_id: str, question: str) -> Dict[str, Any]: ...


def _sensitive_free(value: Any) -> Any:
    """Remove credential-like fields from structured CLI responses."""
    sensitive = re.compile(r"cookie|token|credential|secret|authorization|password", re.I)
    if isinstance(value, dict):
        return {k: _sensitive_free(v) for k, v in value.items() if not sensitive.search(str(k))}
    if isinstance(value, list):
        return [_sensitive_free(v) for v in value]
    return value


def _extract_rows(payload: Any, keys: Sequence[str]) -> List[Dict[str, Any]]:
    if isinstance(payload, list):
        return [row for row in payload if isinstance(row, dict)]
    if isinstance(payload, dict):
        for key in keys:
            value = payload.get(key)
            if isinstance(value, list):
                return [row for row in value if isinstance(row, dict)]
    return []


def _notebook_id(row: Dict[str, Any]) -> Optional[str]:
    value = row.get("id") or row.get("notebook_id") or row.get("notebookId") or row.get("name")
    if isinstance(value, str) and value:
        return value.rsplit("/", 1)[-1]
    return None


def _source_id(row: Dict[str, Any]) -> Optional[str]:
    value = row.get("id") or row.get("source_id") or row.get("sourceId") or row.get("name")
    if isinstance(value, str) and value:
        return value.rsplit("/", 1)[-1]
    return None


class NotebookLMCLIProvider:
    """Provider adapter for `nlm`, installed with uv tool install."""

    def __init__(self, executable: Optional[str] = None, profile: Optional[str] = None,
                 timeout: int = 60):
        self.executable = executable or self._find_executable()
        self.profile = profile
        self.timeout = timeout

    @staticmethod
    def _find_executable() -> str:
        found = shutil.which("nlm")
        if found:
            return found
        home = Path.home()
        for candidate in (home / ".local" / "bin" / "nlm.exe",
                          home / ".local" / "bin" / "nlm"):
            if candidate.is_file():
                return str(candidate)
        raise NotebookLMError("nlm CLI is not installed; install notebooklm-mcp-cli with uv.")

    def _command(self, args: Sequence[str]) -> List[str]:
        command = [self.executable, *[str(arg) for arg in args]]
        if self.profile and args and args[0] not in {"--version", "doctor"}:
            command.extend(["--profile", self.profile])
        return command

    def _run(self, args: Sequence[str], *, timeout: Optional[int] = None,
             max_chars: int = MAX_QUERY_OUTPUT_CHARS) -> Tuple[int, str]:
        env = os.environ.copy()
        env.pop("NOTEBOOKLM_COOKIES", None)
        local_bin = str(Path(self.executable).resolve().parent)
        env["PATH"] = local_bin + os.pathsep + env.get("PATH", "")
        try:
            result = subprocess.run(
                self._command(args), capture_output=True, text=True, timeout=timeout or self.timeout,
                check=False, env=env,
            )
        except subprocess.TimeoutExpired as exc:
            raise NotebookLMError("NotebookLM CLI timed out; no automatic retry was made.") from exc
        except OSError as exc:
            raise NotebookLMError("NotebookLM CLI could not be started.") from exc
        output = result.stdout.strip()
        if len(output) > max_chars:
            raise NotebookLMError("NotebookLM response exceeded the configured output limit.")
        return result.returncode, output

    def _json(self, args: Sequence[str], action: str,
              max_chars: int = MAX_QUERY_OUTPUT_CHARS,
              timeout: Optional[int] = None) -> Any:
        code, output = self._run(args, timeout=timeout, max_chars=max_chars)
        if code:
            raise NotebookLMError("NotebookLM {} failed (exit {}).".format(action, code))
        try:
            return _sensitive_free(json.loads(output))
        except (json.JSONDecodeError, TypeError) as exc:
            raise NotebookLMError("NotebookLM {} returned invalid JSON.".format(action)) from exc

    def cli_version(self) -> Optional[str]:
        code, output = self._run(["--version"], max_chars=1000)
        return output if code == 0 else None

    def authenticated(self) -> bool:
        try:
            code, _ = self._run(["login", "--check"], max_chars=2000, timeout=8)
            return code == 0
        except NotebookLMError:
            # Keep status usable offline and without a profile; network/API checks
            # are intentionally bounded and never retried.
            return False

    def doctor_ok(self) -> bool:
        code, _ = self._run(["doctor"], max_chars=5000)
        return code == 0

    def usage(self) -> Any:
        return self._json(["usage", "--json"], "usage", max_chars=10_000)

    def list_notebooks(self) -> List[Dict[str, Any]]:
        payload = self._json(["notebook", "list", "--json"], "list notebooks")
        rows = _extract_rows(payload, ("notebooks", "items", "results"))
        return [{"id": _notebook_id(row),
                 "title": row.get("title") or row.get("display_name") or row.get("displayName") or row.get("name"),
                 "raw": row} for row in rows]

    def create_notebook(self, title: str) -> Dict[str, Any]:
        payload = self._json(["notebook", "create", title, "--json"], "create notebook")
        if isinstance(payload, list) and payload:
            payload = payload[0]
        if not isinstance(payload, dict) or not _notebook_id(payload):
            raise NotebookLMError("NotebookLM create notebook response had no notebook id.")
        return {"id": _notebook_id(payload), "title": payload.get("title") or payload.get("display_name") or title,
                "raw": payload}

    def list_sources(self, notebook_id: str) -> List[Dict[str, Any]]:
        payload = self._json(["source", "list", notebook_id, "--json"], "list sources")
        rows = _extract_rows(payload, ("sources", "items", "results"))
        return [{"id": _source_id(row),
                 "title": row.get("title") or row.get("display_name") or row.get("displayName") or row.get("name"),
                 "state": row.get("status") or row.get("state"),
                 "raw": row} for row in rows]

    def add_source_file(self, notebook_id: str, file_path: Path, title: str) -> Dict[str, Any]:
        payload = self._json(["source", "add", notebook_id, "--file", str(file_path), "--title", title,
                              "--wait", "--wait-timeout", "120", "--json"], "add source", max_chars=5000,
                             timeout=150)
        if isinstance(payload, list) and payload:
            payload = payload[0]
        if not isinstance(payload, dict):
            raise NotebookLMError("NotebookLM add source returned an unexpected response.")
        return {"id": _source_id(payload), "title": payload.get("title") or payload.get("display_name") or title,
                "state": payload.get("status") or payload.get("state"), "raw": payload}

    def add_source_url(self, notebook_id: str, url: str, title: str) -> Dict[str, Any]:
        payload = self._json(["source", "add", notebook_id, "--url", url, "--title", title,
                              "--wait", "--wait-timeout", "120", "--json"], "add source", max_chars=5000,
                             timeout=150)
        if isinstance(payload, list) and payload:
            payload = payload[0]
        if not isinstance(payload, dict):
            raise NotebookLMError("NotebookLM add source returned an unexpected response.")
        return {"id": _source_id(payload), "title": payload.get("title") or payload.get("display_name") or title,
                "state": payload.get("status") or payload.get("state"), "raw": payload}

    def add_source_text(self, notebook_id: str, text: str, title: str) -> Dict[str, Any]:
        temp_path: Optional[Path] = None
        try:
            with tempfile.NamedTemporaryFile(prefix="cryptobot-notebooklm-", suffix=".md", delete=False) as temp:
                temp.write(text.encode("utf-8"))
                temp_path = Path(temp.name)
            payload = self._json(["source", "add", notebook_id, "--file", str(temp_path), "--title", title,
                                  "--wait", "--wait-timeout", "120", "--json"], "add source",
                                 max_chars=5000, timeout=150)
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass
        if isinstance(payload, list) and payload:
            payload = payload[0]
        if not isinstance(payload, dict):
            raise NotebookLMError("NotebookLM add source returned an unexpected response.")
        return {"id": _source_id(payload), "title": payload.get("title") or payload.get("display_name") or title,
                "state": payload.get("status") or payload.get("state"), "raw": payload}

    def source_details(self, source_id: str) -> Dict[str, Any]:
        payload = self._json(["source", "get", source_id, "--json"], "verify source")
        if not isinstance(payload, dict):
            raise NotebookLMError("NotebookLM source verification returned an unexpected response.")
        return {"id": _source_id(payload), "state": payload.get("status") or payload.get("state"),
                "title": payload.get("title") or payload.get("display_name") or payload.get("displayName"),
                "raw": payload}

    def query(self, notebook_id: str, question: str) -> Dict[str, Any]:
        return self._json(["notebook", "query", notebook_id, question,
                           "--json", "--new-conversation"], "query notebook", max_chars=MAX_QUERY_OUTPUT_CHARS)


class NotebookLMBridge:
    """Catalog-backed facade used by the CryptoBot CLI and research code."""

    def __init__(self, catalog_path: Path = DEFAULT_CATALOG_PATH,
                 provider: Optional[NotebookLMProvider] = None,
                 repository_root: Path = ROOT_DIR):
        self.catalog_path = Path(catalog_path)
        self.repository_root = Path(repository_root).resolve()
        self.provider = provider or NotebookLMCLIProvider()

    def _catalog(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"schema_version": 1, "provider": "notebooklm-mcp-cli", "notebooks": [],
                    "documents": [], "pending_authentication": True}
        except (OSError, json.JSONDecodeError) as exc:
            raise NotebookLMError("Local NotebookLM catalog is unreadable.") from exc
        if not isinstance(data, dict):
            raise NotebookLMError("Local NotebookLM catalog must be a JSON object.")
        return data

    def _save_catalog(self, data: Dict[str, Any]) -> None:
        self.catalog_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.catalog_path.with_suffix(self.catalog_path.suffix + ".tmp")
        temp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp_path.replace(self.catalog_path)

    def status(self) -> Dict[str, Any]:
        authenticated = self.provider.authenticated()
        return {
            "provider": "gemini-notebook-mcp-cli",
            "cli_version": self.provider.cli_version() if isinstance(self.provider, NotebookLMCLIProvider) else "custom",
            "authenticated": authenticated,
            "notebooks_in_local_catalog": len(self._catalog().get("notebooks", [])),
            "codex_mcp_configured": _codex_mcp_configured(),
        }

    def list_notebooks(self) -> List[Dict[str, Any]]:
        return self.provider.list_notebooks()

    def create_notebook(self, title: str) -> Dict[str, Any]:
        title = title.strip()
        if not title:
            raise ValueError("Notebook title is required.")
        match = next((row for row in self.provider.list_notebooks()
                      if str(row.get("title", "")).strip().casefold() == title.casefold()), None)
        if match:
            result = match
            result["reused"] = True
        else:
            result = self.provider.create_notebook(title)
            result["reused"] = False
        catalog = self._catalog()
        for record in catalog.get("notebooks", []):
            if str(record.get("title", "")).casefold() == title.casefold():
                record["notebook_id"] = result.get("id")
                break
        self._save_catalog(catalog)
        return result

    def ensure_seed_notebooks(self) -> List[Dict[str, Any]]:
        catalog = self._catalog()
        results = []
        for item in catalog.get("notebooks", []):
            results.append(self.create_notebook(item["title"]))
        return results

    def list_sources(self, notebook_id: str) -> List[Dict[str, Any]]:
        return self.provider.list_sources(notebook_id)

    def _resolve_notebook_id(self, notebook_ref: str) -> str:
        for item in self._catalog().get("notebooks", []):
            if item.get("slug") == notebook_ref or item.get("title") == notebook_ref:
                if item.get("notebook_id"):
                    return str(item["notebook_id"])
                raise NotebookLMError("Notebook '{}' has not been provisioned yet.".format(notebook_ref))
        return notebook_ref

    def _safe_source_file(self, file_path: Path) -> Path:
        path = Path(file_path).expanduser().resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt", ".pdf"}:
            raise ValueError("Only Markdown, text, and PDF research documents may be published.")
        try:
            relative = path.relative_to(self.repository_root)
        except ValueError as exc:
            raise ValueError("Source must be a curated document inside the repository.") from exc
        allowed = (self.repository_root / "docs" / "quant-lab").resolve()
        allowed_reports = (self.repository_root / "research" / "quant_lab" / "reports").resolve()
        allowed_catalog = (self.repository_root / "TRADING_TOOLS_CATALOG.md").resolve()
        if not (path.is_relative_to(allowed) or path.is_relative_to(allowed_reports) or path == allowed_catalog):
            raise ValueError("Source path is outside the allowlisted scientific documentation folders.")
        if any(part.startswith(".") or re.search(r"secret|credential|cookie|token|key|database", part, re.I)
               for part in relative.parts):
            raise ValueError("Hidden or sensitive-looking paths cannot be published.")
        if path.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError("Source exceeds the {} byte publication limit.".format(MAX_SOURCE_BYTES))
        _assert_no_credentials(path.read_bytes())
        return path

    def publish_report(self, notebook_ref: str, file_path: Path) -> Dict[str, Any]:
        path = self._safe_source_file(file_path)
        return self.add_source(notebook_ref, path.stem, file_path=path)

    def add_source(self, notebook_ref: str, title: str, *, url: Optional[str] = None,
                   file_path: Optional[Path] = None, text: Optional[str] = None) -> Dict[str, Any]:
        chosen = sum(value is not None for value in (url, file_path, text))
        if chosen != 1:
            raise ValueError("Provide exactly one of url, file_path, or text.")
        notebook_id = self._resolve_notebook_id(notebook_ref)
        path: Optional[Path] = None
        if file_path is not None:
            path = self._safe_source_file(file_path)
            source_identity = path.read_bytes()
        elif url is not None:
            parsed = urlparse(url)
            if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("Source URL must be a credential-free HTTPS URL.")
            if re.search(r"token|api[_-]?key|secret|password|cookie|session|auth", parsed.query, re.I):
                raise ValueError("Credential-bearing URL query parameters cannot be published.")
            source_identity = url.encode("utf-8")
        else:
            if len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
                raise ValueError("Text source exceeds the {} byte publication limit.".format(MAX_SOURCE_BYTES))
            source_identity = text.encode("utf-8")
            _assert_no_credentials(source_identity)
        digest = hashlib.sha256(source_identity).hexdigest()
        marker = "[cryptobot-sha256:{}]".format(digest)
        remote_title = "{} {}".format(title.strip(), marker)
        sources = self.provider.list_sources(notebook_id)
        prior = next((row for row in sources if marker in str(row.get("title", ""))), None)
        if prior and prior.get("id"):
            verification = self.verify_source(notebook_id, str(prior["id"]))
            result = {"source_id": prior["id"], "sha256": digest, "duplicate": True,
                      "verified": verification.get("verified", False), "state": verification.get("state")}
        else:
            if file_path is not None and path is not None:
                added = self.provider.add_source_file(notebook_id, path, remote_title)
            elif url is not None:
                added = self.provider.add_source_url(notebook_id, url, remote_title)
            else:
                added = self.provider.add_source_text(notebook_id, text, remote_title)
            source_id = added.get("id")
            if not source_id:
                raise NotebookLMError("NotebookLM source was submitted but no source id was returned.")
            verification = self.verify_source(notebook_id, str(source_id))
            result = {"source_id": source_id, "sha256": digest, "duplicate": False,
                      "verified": verification.get("verified", False), "state": verification.get("state")}
        if result["verified"]:
            catalog = self._catalog()
            catalog.setdefault("published_sources", {})[digest] = {
                "title": title.strip(), "source_id": result["source_id"],
                "notebook_ref": notebook_ref,
                "path": relative_posix(path, self.repository_root) if path else None,
                "url": url,
            }
            for doc in catalog.get("documents", []):
                if path and doc.get("path") == relative_posix(path, self.repository_root):
                    doc["sha256"] = digest
                    doc.setdefault("published", {})[notebook_ref] = result["source_id"]
            self._save_catalog(catalog)
        return result

    def seed_knowledge(self, pause_seconds: float = 3.1) -> List[Dict[str, Any]]:
        """Create/reuse the five private notebooks, then publish only catalogued docs."""
        self.ensure_seed_notebooks()
        catalog = self._catalog()
        results: List[Dict[str, Any]] = []
        for document in catalog.get("documents", []):
            path = self.repository_root / document["path"]
            for notebook_slug in document.get("notebooks", []):
                result = self.publish_report(notebook_slug, path)
                result["path"] = document["path"]
                result["notebook"] = notebook_slug
                results.append(result)
                if not result["duplicate"] and pause_seconds > 0:
                    time.sleep(pause_seconds)
        return results

    def verify_source(self, notebook_id: str, source_id: str) -> Dict[str, Any]:
        details = self.provider.source_details(source_id)
        state = str(details.get("state") or "UNKNOWN").upper()
        listed = any(row.get("id") == source_id for row in self.provider.list_sources(notebook_id))
        return {"source_id": source_id, "state": state, "listed": listed,
                "verified": listed and state in {"ACTIVE", "READY", "COMPLETED"}}

    def search(self, notebook_ref: str, question: str) -> Dict[str, Any]:
        return self.ask(notebook_ref, question)

    def ask(self, notebook_ref: str, question: str) -> Dict[str, Any]:
        if not question.strip():
            raise ValueError("Question is required.")
        return self.provider.query(self._resolve_notebook_id(notebook_ref), question.strip())

    def usage(self) -> Any:
        usage_method = getattr(self.provider, "usage", None)
        if not callable(usage_method):
            raise NotebookLMError("Usage reporting is not supported by the active provider.")
        return usage_method()


def relative_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _codex_mcp_configured() -> bool:
    config = Path.home() / ".codex" / "config.toml"
    try:
        text = config.read_text(encoding="utf-8")
    except OSError:
        return False
    return "[mcp_servers.gemini-notebook-mcp]" in text


def _assert_no_credentials(data: bytes) -> None:
    text = data.decode("utf-8", errors="ignore")
    patterns = (
        r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----",
        r"(?im)^\s*(?:api[_-]?key|access[_-]?token|refresh[_-]?token|client_secret|password|cookie|authorization)\s*[:=]\s*\S+",
        r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{24,}",
        r"\bAKIA[0-9A-Z]{16}\b",
    )
    if any(re.search(pattern, text) for pattern in patterns):
        raise ValueError("Credential-like material detected; source was not published.")


__all__ = ["NotebookLMBridge", "NotebookLMCLIProvider", "NotebookLMProvider", "NotebookLMError"]
