"""Pydantic schemas and LangGraph state definition."""

from __future__ import annotations

from typing import Literal, Optional, TypedDict
from pydantic import BaseModel, Field


class ExtractedVisitDetails(BaseModel):
    """Structured JSON extracted from Hindi, Hinglish, or English customer reply."""

    language: Literal["en", "hi", "hinglish"] = Field(
        default="en",
        description="Detected language of the customer reply.",
    )
    appliance: str = Field(
        default="unknown",
        description="Appliance type (e.g., AC, Fridge, Washing Machine, Microwave, Geyser).",
    )
    appliance_problem: Optional[str] = Field(
        default=None,
        description="Clear description of the appliance fault.",
    )
    address_landmark: Optional[str] = Field(
        default=None,
        description="Landmark near the customer's address.",
    )
    preferred_time_slot: Optional[str] = Field(
        default=None,
        description="Normalized slot from 09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00.",
    )
    intent: Literal[
        "confirm",
        "cancel",
        "reschedule",
        "question",
        "urgent_safety",
        "dnd",
        "unclear",
    ] = Field(
        default="confirm",
        description="Customer intent inferred from the text.",
    )
    is_vague_time: bool = Field(
        default=False,
        description="True if customer gave a vague time like 'after lunch, maybe'.",
    )
    is_urgent_safety: bool = Field(
        default=False,
        description="True if customer reports burning smell, smoke, sparks, or shock.",
    )
    is_dnd: bool = Field(
        default=False,
        description="True if customer asks not to be called again (Do Not Call).",
    )
    confidence: float = Field(
        default=0.9,
        ge=0.0,
        le=1.0,
        description="Extraction confidence between 0 and 1.",
    )


class RAGAnswer(BaseModel):
    """Grounded answer from the FAQ & price list."""

    found: bool
    answer: str
    source_section: Optional[str] = None
    score: float = 0.0
    needs_human: bool = False


class AgentState(TypedDict, total=False):
    """Shared state passed through the LangGraph StateGraph."""

    # Input context
    visit_id: str
    customer_id: str
    customer_name: str
    phone: str
    address: str
    default_landmark: str
    appliance: str
    visit_date: str
    original_slot: str
    dtmf_input: str
    customer_reply: str

    # Calling agent output
    call_outcome: str
    calling_agent_reply: str
    proceed_to_detail: bool

    # Detail agent output
    extracted_details: dict
    is_contradiction: bool

    # RAG output
    rag_answer: dict

    # Decision & handoff output
    final_status: str
    assigned_technician_id: Optional[str]
    assigned_technician_name: Optional[str]
    assigned_slot: Optional[str]
    freed_slot: Optional[str]
    decision_reason: str
    handoff_required: bool
    handoff_priority: Optional[str]
    handoff_reason: Optional[str]
    agent_reply: str

    # Waitlist backfill tracking
    waitlist_backfill: Optional[dict]

    # Observability
    transcript: list[dict]
    errors: list[str]
    simulate_failure: bool
