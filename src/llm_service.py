"""LangChain model calls, prompts, and structured output extraction.

Uses LangChain's ChatPromptTemplate + with_structured_output() when an API key
(OPENAI_API_KEY, GEMINI_API_KEY, or GROQ_API_KEY) is configured.
Deterministic extraction is available only in explicit offline regression mode.
Model errors require human verification.
"""

from __future__ import annotations

import re
import os
from typing import Optional

from langchain_core.prompts import ChatPromptTemplate

from src.config import (
    GEMINI_API_KEY,
    GEMINI_MODEL,
    GROQ_API_KEY,
    GROQ_MODEL,
    OPENAI_API_KEY,
    OPENAI_MODEL,
    active_llm_provider,
)
from src.models import ExtractedVisitDetails

EXTRACTION_PROMPT = ChatPromptTemplate.from_messages(
    [
        (
            "system",
            "You are a home appliance repair call assistant in India. "
            "Extract structured visit details from customer text in English, Hindi, or Hinglish. "
            "Detect urgency (burning smell, smoke, sparks, shock), DND ('do not call me again'), "
            "cancellation contradictions ('will not be home'), and vague times ('after lunch, maybe'). "
            "Valid slots are ONLY: 09:00-11:00, 11:00-13:00, 14:00-16:00, 16:00-18:00. "
            "Do NOT guess a slot if the customer is vague. Missing problem, landmark or slot "
            "must be null; never treat an empty reply as confirmation. For questions, "
            "extract only an explicitly stated appliance problem, not the question itself.",
        ),
        (
            "human",
            "Booked appliance: {appliance}\n"
            "Default landmark: {default_landmark}\n"
            "Customer reply: {customer_reply}",
        ),
    ]
)


def _build_chat_model():
    provider = active_llm_provider()
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(model=OPENAI_MODEL, api_key=OPENAI_API_KEY, temperature=0)
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=GEMINI_MODEL, google_api_key=GEMINI_API_KEY, temperature=0
        )
    if provider == "groq":
        from langchain_groq import ChatGroq

        return ChatGroq(model=GROQ_MODEL, api_key=GROQ_API_KEY, temperature=0)
    return None


def _detect_language(text: str) -> str:
    if re.search(r"[\u0900-\u097F]", text):
        return "hi"
    hinglish_markers = [
        "nahi", "karni", "kar", "raha", "rahi", "mera", "meri", "mere",
        "saamne", "paas", "peeche", "baje", "subah", "sham", "dopahar",
        "aa jao", "aa jaana", "kal", "mujhe", "kitna", "awaz", "pani",
    ]
    lower = text.lower()
    if any(re.search(rf"\b{m}\b", lower) for m in hinglish_markers):
        return "hinglish"
    return "en"


def _extract_slot(text: str) -> tuple[Optional[str], bool]:
    lower = text.lower()
    vague_patterns = [
        r"\bmaybe\b",
        r"\bsometime\b",
        r"\bafter lunch\b",
        r"\bwhenever\b",
        r"\banytime\b",
        r"\bshaam ko kabhi\b",
        r"\bdopahar ke baad\b",
        r"कभी भी",
        r"शायद",
        r"दोपहर के बाद",
    ]
    is_vague = any(re.search(p, lower) for p in vague_patterns)
    if is_vague:
        return None, True

    # Explicit slot formats
    if "09:00-11:00" in lower or re.search(r"\b9\b.*\b11\b", lower) or "सुबह 9" in lower:
        return "09:00-11:00", False
    if "11:00-13:00" in lower or re.search(r"\b11\b.*\b1\b", lower) or "11 से 1" in lower:
        return "11:00-13:00", False
    if "14:00-16:00" in lower or re.search(r"\b2\b.*\b4\b", lower) or "2 से 4" in lower:
        return "14:00-16:00", False
    if "16:00-18:00" in lower or re.search(r"\b4\b.*\b6\b", lower) or "4 से 6" in lower:
        return "16:00-18:00", False
    return None, False


def _extract_landmark(text: str, default_landmark: str) -> Optional[str]:
    patterns = [
        r"((?:near|opposite|behind|next to)\s+[A-Za-z0-9\s]+?)(?:\.|,|between|from|works|at\s+\d|$)",
        r"([A-Za-z0-9\s]+?\s+(?:ke\s+saamne|ke\s+paas|ke\s+peeche))",
        r"([^\s,।]+(?:\s+[^\s,।]+){0,3}\s+(?:के\s+पीछे|के\s+पास|के\s+सामने))",
    ]
    for p in patterns:
        m = re.search(p, text, flags=re.IGNORECASE)
        if m:
            return m.group(1).strip(" ,.।")
    return default_landmark or None


def _extract_appliance(text: str, fallback: str) -> str:
    lower = text.lower()
    if any(k in lower for k in ["washing machine", "वॉशिंग मशीन", "washer"]):
        return "Washing Machine"
    if any(k in lower for k in ["fridge", "refrigerator", "फ्रिज"]):
        return "Fridge"
    if any(k in lower for k in ["microwave", "माइक्रोवेव"]):
        return "Microwave"
    if any(k in lower for k in ["geyser", "गीजर", "water heater"]):
        return "Geyser"
    if re.search(r"\bac\b", lower) or "air conditioner" in lower or "एसी" in lower:
        return "AC"
    return fallback


def _deterministic_extract(
    customer_reply: str,
    appliance: str,
    default_landmark: str,
) -> ExtractedVisitDetails:
    text = (customer_reply or "").strip()
    if not text:
        return ExtractedVisitDetails(appliance=appliance, intent="unclear", confidence=0)
    lower = text.lower()
    lang = _detect_language(text)
    detected_app = _extract_appliance(text, appliance)
    slot, is_vague = _extract_slot(text)
    landmark = _extract_landmark(text, default_landmark)

    # 1. DND check
    dnd_patterns = [
        r"do not call",
        r"don't call",
        r"stop calling",
        r"remove my number",
        r"mat call",
        r"call mat karo",
        r"कॉल मत",
    ]
    if any(re.search(p, lower) for p in dnd_patterns):
        return ExtractedVisitDetails(
            language=lang,
            appliance=detected_app,
            intent="dnd",
            is_dnd=True,
            confidence=0.99,
        )

    # 2. Safety urgency check
    safety_patterns = [
        r"burning smell",
        r"\bsmoke\b",
        r"\bspark",
        r"fire",
        r"shock",
        r"जलने की बदबू",
        r"धुआं",
        r"चिंगारी",
        r"jalne ki badbu",
        r"dhuan",
    ]
    if any(re.search(p, lower) for p in safety_patterns):
        return ExtractedVisitDetails(
            language=lang,
            appliance=detected_app,
            appliance_problem="burning smell / potential electrical safety hazard",
            address_landmark=landmark,
            intent="urgent_safety",
            is_urgent_safety=True,
            confidence=0.99,
        )

    # 3. Cancellation / contradiction check
    cancel_patterns = [
        r"will not be home",
        r"won't be home",
        r"not at home",
        r"not home",
        r"\bcancel\b",
        r"travelling",
        r"out of town",
        r"ghar par nahi",
        r"घर पर नहीं",
        r"कैंसिल",
    ]
    if any(re.search(p, lower) for p in cancel_patterns):
        return ExtractedVisitDetails(
            language=lang,
            appliance=detected_app,
            appliance_problem=None,
            address_landmark=landmark,
            preferred_time_slot=None,
            intent="cancel",
            confidence=0.97,
        )

    # 4. Question check (sent to RAG)
    if "?" in text or any(
        w in lower
        for w in ["how much", "price", "cost", "warranty", "fee", "charge", "kitna", "कितना"]
    ):
        return ExtractedVisitDetails(
            language=lang,
            appliance=detected_app,
            appliance_problem=text,
            address_landmark=landmark,
            preferred_time_slot=slot,
            intent="question",
            is_vague_time=is_vague,
            confidence=0.9,
        )

    # 5. Reschedule vs confirm
    intent = "reschedule" if any(k in lower for k in ["reschedule", "shift", "change slot", "move"]) else "confirm"
    problem = text or None

    return ExtractedVisitDetails(
        language=lang,
        appliance=detected_app,
        appliance_problem=problem,
        address_landmark=landmark,
        preferred_time_slot=slot,
        intent=intent,
        is_vague_time=is_vague,
        confidence=0.88 if not is_vague else 0.72,
    )


def extract_visit_details(
    customer_reply: str,
    appliance: str,
    default_landmark: str = "",
) -> ExtractedVisitDetails:
    """Extract model-validated JSON; offline regression mode is explicitly opt-in."""
    if not customer_reply.strip():
        return ExtractedVisitDetails(appliance=appliance, intent="unclear", confidence=0)
    model = None if os.getenv("SHRAMII_OFFLINE_TESTS") == "1" else _build_chat_model()
    if model is not None:
        try:
            chain = EXTRACTION_PROMPT | model.with_structured_output(ExtractedVisitDetails)
            result = chain.invoke(
                {
                    "appliance": appliance,
                    "default_landmark": default_landmark,
                    "customer_reply": customer_reply,
                }
            )
            if isinstance(result, ExtractedVisitDetails):
                return result
        except Exception as exc:
            raise RuntimeError("Model extraction failed; human verification required.") from exc
        raise RuntimeError("Model did not return valid structured details.")
    if os.getenv("SHRAMII_OFFLINE_TESTS") == "1":
        return _deterministic_extract(customer_reply, appliance, default_landmark)
    raise RuntimeError("Configure a supported LLM API key for the assignment demo.")
