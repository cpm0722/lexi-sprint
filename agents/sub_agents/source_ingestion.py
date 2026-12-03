"""Sequential multi-step SourceIngestionAgent running on the FAST model tier."""

from __future__ import annotations

from google.adk.agents import LlmAgent, SequentialAgent

from agents.config import ModelTier, route_model
from agents.prompts.constitutions import SOURCE_INGESTION_CONSTITUTION
from agents.tools.ingestion_tools import (
    extract_sentences_from_pdf_file,
    extract_sentences_from_web_url,
    fetch_google_doc_plain_text,
    parse_markdown_document,
)


def build_source_ingestion_agent() -> SequentialAgent:
    """Build a SequentialAgent pipeline for extracting and normalizing source sentences."""
    routing = route_model(
        ModelTier.FAST,
        rationale="Low-latency tool routing and text normalization for source ingestion.",
    )

    extractor_agent = LlmAgent(
        name="source_extractor_step",
        model=routing.model_name,
        description="Selects and calls the appropriate extraction tool for URL, PDF, Markdown, or Google Docs.",
        instruction=SOURCE_INGESTION_CONSTITUTION,
        tools=[
            extract_sentences_from_web_url,
            fetch_google_doc_plain_text,
            parse_markdown_document,
            extract_sentences_from_pdf_file,
        ],
        output_key="extracted_source_payload",
    )

    quality_filter_agent = LlmAgent(
        name="sentence_quality_filter_step",
        model=routing.model_name,
        description="Filters noisy boilerplate and verifies learnable domain sentences.",
        instruction=(
            "Review {extracted_source_payload}. Confirm the extracted chunks contain clean "
            "domain-relevant English prose suitable for vocabulary and reading comprehension "
            "quizzes, and summarize the source title and sentence count."
        ),
        output_key="filtered_source_summary",
    )

    return SequentialAgent(
        name="source_ingestion_pipeline",
        description="Sequential pipeline that extracts and filters learnable sentences from external sources.",
        sub_agents=[extractor_agent, quality_filter_agent],
    )
