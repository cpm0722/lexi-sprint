"""Source ingestion ADK tools for Web URLs, PDF files, Markdown, and public Google Docs.

Every tool enforces strict input validation, SSRF protection, comprehensive Google-style
docstrings, explicit Pydantic output schemas, and guided error recovery payloads.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
import socket
from pathlib import Path
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

from agents.schemas.quiz_schemas import ExtractedSentenceChunk, SourceExtractionResult
from agents.tools.errors import build_guided_error

_GDOCS_ID_PATTERN = re.compile(r"/document/d/([a-zA-Z0-9_-]+)")
_SENTENCE_SPLIT_PATTERN = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'\(\[])")
_BLOCKED_HOSTNAMES = {
    "localhost",
    "metadata.google.internal",
    "metadata",
    "169.254.169.254",
}


def compute_reading_seconds(word_count: int, wpm: int = 180) -> int:
    """Calculate reading time in seconds based on word count and target WPM.

    Args:
        word_count: Number of words in the highlighted target sentence.
        wpm: Target reading speed in words per minute (default: 180).

    Returns:
        Clamped reading time in seconds between 6 and 35 seconds.
    """
    words_per_sec = max(wpm / 60.0, 1.0)
    raw_seconds = round(word_count / words_per_sec) + 3
    return max(6, min(35, raw_seconds))


def validate_public_https_url(url: str) -> tuple[bool, str | None]:
    """Validate that a URL is a safe public HTTP(S) target and not an SSRF vector.

    Blocks non-HTTP(S) schemes, localhost, link-local metadata endpoints, and private
    or loopback IP ranges.

    Args:
        url: Candidate URL string supplied by the user or agent.

    Returns:
        Tuple of ``(is_valid, error_message)``.
    """
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False, "Malformed URL syntax."

    if parsed.scheme not in {"http", "https"}:
        return False, f"Unsupported URL scheme '{parsed.scheme}'. Only https:// or http:// is allowed."

    hostname = (parsed.hostname or "").lower().strip()
    if not hostname:
        return False, "URL is missing a hostname."

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith(".internal") or hostname.endswith(".local"):
        return False, f"Access to internal or metadata host '{hostname}' is blocked by SSRF policy."

    try:
        ip_obj = ipaddress.ip_address(hostname)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
            return False, f"Access to non-public IP address '{hostname}' is blocked by SSRF policy."
    except ValueError:
        # Hostname is a domain name; attempt DNS check when resolvable
        try:
            resolved_ip = ipaddress.ip_address(socket.gethostbyname(hostname))
            if (
                resolved_ip.is_private
                or resolved_ip.is_loopback
                or resolved_ip.is_link_local
                or resolved_ip.is_reserved
            ):
                return False, f"Hostname '{hostname}' resolves to a private/internal IP address."
        except OSError:
            # Allow unresolved hostnames to fail naturally in httpx or mocked tests
            pass

    return True, None


def _clean_markdown_text(markdown_content: str) -> str:
    """Strip fenced code blocks, inline code, links, and markdown formatting."""
    text = re.sub(r"```[\s\S]*?```", " ", markdown_content)
    text = re.sub(r"`[^`]+`", " ", text)
    text = re.sub(r"!\[[^\]]*\]\([^\)]+\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", text)
    text = re.sub(r"^#{1,6}\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*+]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_~>|]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def split_text_into_sentence_chunks(
    raw_text: str,
    max_chunks: int = 25,
    wpm: int = 180,
) -> list[ExtractedSentenceChunk]:
    """Split raw prose into clean English sentences with 1-2 surrounding context sentences.

    Args:
        raw_text: Normalized plain text extracted from a source document.
        max_chunks: Maximum number of sentence chunks to return.
        wpm: Words-per-minute speed used to compute reading comprehension timers.

    Returns:
        List of ``ExtractedSentenceChunk`` models.
    """
    normalized = re.sub(r"\s+", " ", raw_text).strip()
    if not normalized:
        return []

    raw_sentences = _SENTENCE_SPLIT_PATTERN.split(normalized)
    sentences: list[str] = []
    for sent in raw_sentences:
        cleaned = sent.strip()
        words = cleaned.split()
        # Keep natural-language English sentences with meaningful length
        if 6 <= len(words) <= 65 and re.search(r"[a-zA-Z]{3,}", cleaned):
            sentences.append(cleaned)

    chunks: list[ExtractedSentenceChunk] = []
    for idx, sentence in enumerate(sentences[:max_chunks]):
        start = max(0, idx - 1)
        end = min(len(sentences), idx + 2)
        context_paragraph = " ".join(sentences[start:end])
        word_count = len(sentence.split())
        chunks.append(
            ExtractedSentenceChunk(
                sentence_index=idx,
                target_sentence=sentence,
                context_paragraph=context_paragraph,
                word_count=word_count,
                reading_seconds=compute_reading_seconds(word_count, wpm=wpm),
            )
        )
    return chunks


def _build_extraction_result(
    *,
    source_type: str,
    title: str,
    origin_ref: str,
    raw_text: str,
    max_chunks: int = 25,
) -> dict:
    """Validate and serialize extracted sentences into ``SourceExtractionResult``."""
    chunks = split_text_into_sentence_chunks(raw_text, max_chunks=max_chunks)
    if not chunks:
        return build_guided_error(
            error_code="NO_VALID_SENTENCES",
            message=f"No learnable English sentences could be extracted from '{title}'.",
            recovery_instruction=(
                "Ask the user to verify that the document contains readable English prose "
                "(at least 6 words per sentence) or try pasting the text as Markdown."
            ),
        )
    text_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
    result = SourceExtractionResult(
        source_type=source_type,  # type: ignore[arg-type]
        title=title[:250],
        origin_ref=origin_ref,
        text_hash=text_hash,
        total_sentences=len(chunks),
        chunks=chunks,
    )
    return result.model_dump()


async def extract_sentences_from_web_url(
    url: str,
    max_sentences: int = 20,
) -> dict:
    """Fetch a public web article URL and extract learnable English sentences with context.

    Validates the URL against SSRF rules before making an outbound HTTP request, strips
    boilerplate HTML tags (navigation, scripts, styles), and returns sentence chunks
    with word-count-based reading timers.

    Args:
        url: Public HTTP or HTTPS URL of a technical article or documentation page.
        max_sentences: Maximum number of sentence chunks to extract (1 to 50).

    Returns:
        Dictionary matching ``SourceExtractionResult`` on success, or ``ToolErrorResponse``
        with actionable ``recovery_instruction`` on validation, network, or parsing errors.
    """
    is_valid, err = validate_public_https_url(url)
    if not is_valid:
        return build_guided_error(
            error_code="SSRF_OR_INVALID_URL",
            message=err or "Invalid URL.",
            recovery_instruction=(
                "Inform the user that only public https:// URLs are permitted and ask them "
                "to provide a publicly accessible documentation link or upload Markdown/PDF."
            ),
        )

    bounded_max = max(1, min(50, max_sentences))
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(
                url,
                headers={"User-Agent": "LexiSprint-Learning-Agent/0.1 (+https://github.com)"},
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        return build_guided_error(
            error_code="HTTP_FETCH_FAILED",
            message=f"Web page returned HTTP {exc.response.status_code} for {url}.",
            recovery_instruction=(
                "Explain that the page could not be fetched (possibly behind authentication "
                "or rate limiting) and suggest copying the article text into Markdown mode."
            ),
        )
    except httpx.RequestError as exc:
        return build_guided_error(
            error_code="NETWORK_ERROR",
            message=f"Network error while fetching {url}: {type(exc).__name__}.",
            recovery_instruction=(
                "Ask the user to verify the URL spelling and connectivity, or upload a PDF/Markdown file."
            ),
        )

    soup = BeautifulSoup(response.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "noscript"]):
        tag.decompose()

    title = (soup.title.string.strip() if soup.title and soup.title.string else urlparse(url).netloc)
    paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all(["p", "li"]) if p.get_text(strip=True)]
    raw_text = " ".join(paragraphs) if paragraphs else soup.get_text(" ", strip=True)

    return _build_extraction_result(
        source_type="url",
        title=title,
        origin_ref=url,
        raw_text=raw_text,
        max_chunks=bounded_max,
    )


async def fetch_google_doc_plain_text(
    google_doc_url: str,
    max_sentences: int = 20,
) -> dict:
    """Extract English sentences from a publicly shared Google Docs link.

    Parses the Google Docs document ID and fetches plain text via the public export
    endpoint (``/export?format=txt``). If the document is private or requires login,
    returns a guided error instructing the user how to share or export it.

    Args:
        google_doc_url: Shareable Google Docs URL (e.g., ``https://docs.google.com/document/d/...``).
        max_sentences: Maximum number of sentence chunks to extract (1 to 50).

    Returns:
        Dictionary matching ``SourceExtractionResult`` on success, or ``ToolErrorResponse``
        with recovery instructions if the document is private or invalid.
    """
    is_valid, err = validate_public_https_url(google_doc_url)
    if not is_valid:
        return build_guided_error(
            error_code="INVALID_GDOCS_URL",
            message=err or "Invalid Google Docs URL.",
            recovery_instruction="Ask the user to provide a valid https://docs.google.com/document/d/... URL.",
        )

    match = _GDOCS_ID_PATTERN.search(google_doc_url)
    if not match:
        return build_guided_error(
            error_code="GDOCS_ID_NOT_FOUND",
            message="Could not find a Google Docs document ID in the provided URL.",
            recovery_instruction=(
                "Ask the user to paste a full Google Docs URL containing '/document/d/<DOC_ID>/'."
            ),
        )

    doc_id = match.group(1)
    export_url = f"https://docs.google.com/document/d/{doc_id}/export?format=txt"
    bounded_max = max(1, min(50, max_sentences))

    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            response = await client.get(export_url)
            if response.status_code in {401, 403} or "accounts.google.com" in str(response.url):
                return build_guided_error(
                    error_code="GDOCS_PRIVATE_ACCESS",
                    message="The Google Doc is private and requires Google OAuth authentication.",
                    recovery_instruction=(
                        "Instruct the user to either set sharing to 'Anyone with the link can view' "
                        "or download the document as PDF/Markdown and upload it directly."
                    ),
                )
            response.raise_for_status()
            raw_text = response.text
    except httpx.HTTPError as exc:
        return build_guided_error(
            error_code="GDOCS_FETCH_ERROR",
            message=f"Failed to export Google Doc {doc_id}: {type(exc).__name__}.",
            recovery_instruction=(
                "Ask the user to check link sharing permissions or upload the document as PDF/Markdown."
            ),
        )

    first_line = next((line.strip() for line in raw_text.splitlines() if line.strip()), f"Google Doc {doc_id[:8]}")
    return _build_extraction_result(
        source_type="gdocs",
        title=first_line[:120],
        origin_ref=google_doc_url,
        raw_text=raw_text,
        max_chunks=bounded_max,
    )


def parse_markdown_document(
    markdown_content: str,
    title: str = "Markdown Notes",
    max_sentences: int = 20,
) -> dict:
    """Parse raw Markdown content and extract clean English sentences for quiz generation.

    Strips fenced code blocks, inline code snippets, and Markdown syntax while preserving
    natural-language technical prose.

    Args:
        markdown_content: Raw Markdown text string.
        title: Human-readable title for the Markdown source.
        max_sentences: Maximum number of sentence chunks to extract (1 to 50).

    Returns:
        Dictionary matching ``SourceExtractionResult`` on success, or ``ToolErrorResponse``
        if the content is empty or contains no learnable sentences.
    """
    if not markdown_content or not markdown_content.strip():
        return build_guided_error(
            error_code="EMPTY_MARKDOWN",
            message="Provided Markdown content is empty.",
            recovery_instruction="Ask the user to paste or upload a non-empty Markdown document.",
        )

    cleaned = _clean_markdown_text(markdown_content)
    bounded_max = max(1, min(50, max_sentences))
    return _build_extraction_result(
        source_type="markdown",
        title=title or "Markdown Notes",
        origin_ref=f"markdown://{title or 'notes'}",
        raw_text=cleaned,
        max_chunks=bounded_max,
    )


def extract_sentences_from_pdf_file(
    file_path: str,
    title: str | None = None,
    max_sentences: int = 20,
) -> dict:
    """Extract English sentences from a local PDF file path.

    Reads text across all pages using ``pypdf`` and splits prose into contextualized
    sentence chunks with reading-time metadata.

    Args:
        file_path: Path to an uploaded or local ``.pdf`` file.
        title: Optional display title; defaults to the PDF filename stem.
        max_sentences: Maximum number of sentence chunks to extract (1 to 50).

    Returns:
        Dictionary matching ``SourceExtractionResult`` on success, or ``ToolErrorResponse``
        if the file is missing, corrupted, or scanned without selectable text.
    """
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        return build_guided_error(
            error_code="PDF_FILE_NOT_FOUND",
            message=f"PDF file not found at '{file_path}'.",
            recovery_instruction="Ask the user to re-upload the PDF file.",
        )

    try:
        reader = PdfReader(str(path))
        pages_text = [page.extract_text() or "" for page in reader.pages]
        raw_text = "\n".join(pages_text)
    except Exception as exc:  # noqa: BLE001
        return build_guided_error(
            error_code="PDF_PARSE_ERROR",
            message=f"Unable to parse PDF '{path.name}': {type(exc).__name__}.",
            recovery_instruction=(
                "Inform the user that the PDF may be encrypted or corrupted, and suggest "
                "uploading an unencrypted PDF or pasting the text as Markdown."
            ),
        )

    if not raw_text.strip():
        return build_guided_error(
            error_code="PDF_NO_TEXT_LAYER",
            message=f"PDF '{path.name}' has no extractable text layer (likely image-only scan).",
            recovery_instruction=(
                "Ask the user to upload a text-searchable PDF or paste the content as Markdown."
            ),
        )

    bounded_max = max(1, min(50, max_sentences))
    return _build_extraction_result(
        source_type="pdf",
        title=title or path.stem,
        origin_ref=f"pdf://{path.name}",
        raw_text=raw_text,
        max_chunks=bounded_max,
    )
