"""LangGraph StateGraph connecting Calling, Detail, RAG, Decision, and Human Handoff agents."""

from __future__ import annotations

from typing import Literal

from langgraph.graph import END, START, StateGraph
from langsmith import traceable

from src.config import VALID_SLOTS
from src.db.mongo_store import MongoStore
from src.db.postgres_store import PostgresStore
from src.llm_service import extract_visit_details
from src.models import AgentState
from src.rag import LocalFAQRAG

PROMPT_MENU = "Press 1 to confirm tomorrow's visit, 2 to cancel, 3 to reschedule."


def build_voice_agent_graph(
    pg: PostgresStore,
    mongo: MongoStore,
    rag: LocalFAQRAG | None = None,
):
    """Compile and return the LangGraph workflow bound to the given DB/RAG adapters."""
    rag_engine = rag or LocalFAQRAG()

    def _append_log(state: AgentState, speaker: str, text: str) -> list[dict]:
        logs = list(state.get("transcript") or [])
        logs.append({"speaker": speaker, "text": text})
        return logs

    # ------------------------------------------------------------------
    # Node 1: Calling Agent
    # ------------------------------------------------------------------
    @traceable(name="calling_agent")
    def calling_agent(state: AgentState) -> dict:
        if pg.customer_is_dnd(state["customer_id"]):
            return {"call_outcome": "dnd", "proceed_to_detail": False,
                    "agent_reply": "Outreach skipped: customer is on the Do Not Call list.",
                    "transcript": [], "extracted_details": {"is_dnd": True}}
        if state.get("simulate_failure"):
            raise RuntimeError(
                "Simulated telephony gateway timeout (503) for LangSmith failed-trace demo."
            )

        dtmf = str(state.get("dtmf_input", "")).strip().upper()
        name = state.get("customer_name", "Customer")
        slot = state.get("original_slot", "")
        appliance = state.get("appliance", "appliance")
        transcript = _append_log(
            state,
            "calling_agent",
            f"Hello {name}, this is Shramii regarding your {appliance} repair tomorrow ({slot}). {PROMPT_MENU}",
        )

        # Pre-check if customer pressed valid key vs wrong key vs no answer
        if dtmf == "1":
            reply = (
                "Thank you for confirming tomorrow's visit. "
                "Please share your appliance problem, nearby address landmark, and preferred time slot."
            )
            outcome = "confirmed"
            proceed = True
        elif dtmf == "2":
            reply = "Your repair visit for tomorrow has been cancelled. We will offer this slot to our waiting list."
            outcome = "cancelled"
            proceed = False
        elif dtmf == "3":
            reply = (
                "Sure, let's reschedule your visit. "
                "Please share your appliance problem, nearby landmark, and new preferred time slot."
            )
            outcome = "rescheduled"
            proceed = True
        elif dtmf in ("", "NO_ANSWER", "TIMEOUT"):
            reply = (
                "We tried reaching you for tomorrow's repair visit confirmation, but there was no answer. "
                "We will try calling again or you may contact Shramii support."
            )
            outcome = "no_answer"
            proceed = False
        else:
            reply = (
                f"Sorry, '{dtmf}' is not a valid option. "
                f"Please {PROMPT_MENU.lower()} We have logged this response and our team can follow up."
            )
            outcome = "wrong_key"
            proceed = False

        transcript.append({"speaker": "customer_dtmf", "text": dtmf or "NO_ANSWER"})
        transcript.append({"speaker": "calling_agent", "text": reply})

        return {
            "call_outcome": outcome,
            "calling_agent_reply": reply,
            "agent_reply": reply,
            "proceed_to_detail": proceed,
            "transcript": transcript,
        }

    # ------------------------------------------------------------------
    # Node 2: Detail Agent (Hindi / Hinglish / English -> Structured JSON)
    # ------------------------------------------------------------------
    @traceable(name="detail_agent")
    def detail_agent(state: AgentState) -> dict:
        reply_text = (state.get("customer_reply") or "").strip()
        appliance = state.get("appliance", "appliance")
        default_landmark = state.get("default_landmark", "")

        try:
            details = extract_visit_details(
                customer_reply=reply_text,
                appliance=appliance,
                default_landmark=default_landmark,
            )
        except Exception:
            return {"extracted_details": {"intent": "unclear"},
                    "handoff_reason": "Detail extraction failed; a human must verify the request.",
                    "transcript": _append_log(state, "customer_text", reply_text)}
        details_dict = details.model_dump()

        # Detect Case 3: Pressed 1 (confirm), then said "Actually, I will not be home"
        is_contradiction = (
            state.get("call_outcome") == "confirmed" and details.intent == "cancel"
        )

        transcript = _append_log(state, "customer_text", reply_text)
        return {
            "extracted_details": details_dict,
            "is_contradiction": is_contradiction,
            "transcript": transcript,
        }

    # ------------------------------------------------------------------
    # Node 3: RAG Node (FAQ & Price List Lookup)
    # ------------------------------------------------------------------
    @traceable(name="rag_node")
    def rag_node(state: AgentState) -> dict:
        question = state.get("customer_reply", "")
        ans = rag_engine.answer(question)
        transcript = _append_log(state, "rag_agent", ans.answer)
        return {
            "rag_answer": ans.model_dump(),
            "agent_reply": ans.answer,
            "transcript": transcript,
        }

    # ------------------------------------------------------------------
    # Node 4: Decision Agent (Schedule + Waitlist Backfill + One-line Reason)
    # ------------------------------------------------------------------
    def _pick_free_technician(
        appliance: str,
        visit_date: str,
        slot: str,
        exclude_visit_id: str = "",
    ) -> dict | None:
        booked = pg.get_booked_slots(visit_date, exclude_visit_id)
        techs = pg.list_technicians()
        # First pass: skill match + free slot
        for t in techs:
            skills = [s.strip().lower() for s in t["skills"].split(",")]
            if t["active"] and appliance.lower() in skills and (t["technician_id"], slot) not in booked:
                return t
        return None

    def _try_backfill_freed_slot(visit_date: str, freed_slot: str) -> dict | None:
        wait_row = pg.find_matching_waitlist(visit_date, freed_slot)
        if not wait_row:
            return None
        tech = _pick_free_technician(wait_row["appliance"], visit_date, freed_slot)
        if not tech:
            return None
        reason = (
            f"Backfilled freed slot {freed_slot} with waiting-list customer "
            f"{wait_row['customer_name']} ({wait_row['wait_id']}, priority {wait_row['priority']})."
        )
        pg.promote_waitlist_to_schedule(
            wait_row=wait_row,
            technician_id=tech["technician_id"],
            visit_date=visit_date,
            time_slot=freed_slot,
            reason=reason,
        )
        return {
            "wait_id": wait_row["wait_id"],
            "customer_name": wait_row["customer_name"],
            "appliance": wait_row["appliance"],
            "technician_id": tech["technician_id"],
            "technician_name": tech["name"],
            "slot": freed_slot,
            "reason": reason,
        }

    def _decide(state: AgentState) -> dict:
        outcome = state.get("call_outcome", "")
        details = state.get("extracted_details") or {}
        visit_date = state["visit_date"]
        existing = pg.visit_schedule(state["visit_id"])
        orig_slot = existing["time_slot"] if existing else state["original_slot"]
        appliance = details.get("appliance") or state["appliance"]

        # Branch A: DND opt-out (Case 8)
        if details.get("is_dnd"):
            pg.mark_dnd(state["customer_id"])
            reply = (
                "Understood. We have added your number to our Do Not Call list "
                "and will not call you again."
            )
            return {
                "final_status": "dnd",
                "handoff_required": False,
                "decision_reason": "Customer requested Do Not Call; opted out immediately and stopped outreach.",
                "agent_reply": reply,
                "waitlist_backfill": None,
                "transcript": _append_log(state, "decision_agent", reply),
            }

        # Branch B: Cancelled via DTMF 2 OR contradiction after pressing 1 (Case 3)
        if outcome == "cancelled" or details.get("intent") == "cancel":
            prior = pg._fetchall(f"SELECT status FROM visits WHERE visit_id = {pg._ph()}", (state["visit_id"],))
            pg.release_schedule(state["visit_id"])
            backfill = None if prior and prior[0]["status"] == "cancelled" else _try_backfill_freed_slot(visit_date, orig_slot)
            if state.get("is_contradiction"):
                reason = "Customer pressed 1 then said they won't be home; visit cancelled and slot freed for waitlist."
                reply = (
                    "Got it, thanks for letting us know! I have cancelled tomorrow's visit "
                    "so our technician doesn't arrive at a locked home."
                )
            else:
                reason = "Customer cancelled the visit; freed slot offered to waiting list."
                reply = "Your visit has been cancelled."
            pg.update_visit_status(state["visit_id"], "cancelled")
            return {
                "final_status": "cancelled",
                "handoff_required": False,
                "decision_reason": reason,
                "freed_slot": orig_slot,
                "waitlist_backfill": backfill,
                "agent_reply": reply,
                "transcript": _append_log(state, "decision_agent", reason),
            }

        # Branch C: No answer (Case 2) or Wrong key (Case 1)
        if outcome in ("no_answer", "wrong_key"):
            reason = (
                "No answer on confirmation call; recorded for follow-up."
                if outcome == "no_answer"
                else f"Invalid DTMF key '{state.get('dtmf_input')}'; recorded for follow-up."
            )
            return {
                "final_status": outcome,
                "handoff_required": False,
                "decision_reason": reason,
                "agent_reply": state.get("calling_agent_reply", ""),
                "transcript": _append_log(state, "decision_agent", reason),
            }

        # Branch D: Confirmed / Rescheduled -> check slot & assign technician
        if (details.get("intent") == "unclear" or details.get("is_vague_time")
                or not details.get("appliance_problem") or not details.get("address_landmark")
                or details.get("preferred_time_slot") not in VALID_SLOTS):
            return {"handoff_required": True,
                    "handoff_reason": "Missing or unclear appliance problem, landmark, or preferred time slot.",
                    "agent_reply": "A human coordinator will clarify the missing visit details."}
        target_slot = details.get("preferred_time_slot") or orig_slot
        if target_slot not in VALID_SLOTS:
            target_slot = orig_slot

        tech = _pick_free_technician(appliance, visit_date, target_slot, state["visit_id"])
        if tech is None:
            # Case 5: Requested slot is already full
            alt_slots = [s for s in VALID_SLOTS if _pick_free_technician(appliance, visit_date, s, state["visit_id"])]
            alt_text = ", ".join(alt_slots) if alt_slots else "none tomorrow"
            reply = (
                f"Sorry, the {target_slot} slot is already full. "
                f"Available slots tomorrow: {alt_text}. Passing to a human agent to confirm your choice."
            )
            return {
                "final_status": "needs_human",
                "handoff_required": True,
                "handoff_priority": "NORMAL",
                "handoff_reason": f"Requested slot {target_slot} is fully booked (alternatives: {alt_text}).",
                "decision_reason": f"Requested slot {target_slot} full for qualified technicians; escalated with alternatives.",
                "agent_reply": reply,
                "transcript": _append_log(state, "decision_agent", reply),
            }

        # Assign slot in PostgreSQL (UNIQUE constraint guarantees no double-booking)
        status = "rescheduled" if (outcome == "rescheduled" or target_slot != orig_slot) else "confirmed"
        reason = (
            f"Assigned {tech['name']} ({tech['technician_id']}) to {target_slot} "
            f"for {appliance} based on skill match and availability."
        )
        pg.assign_schedule(
            technician_id=tech["technician_id"],
            visit_id=state["visit_id"],
            customer_id=state["customer_id"],
            visit_date=visit_date,
            time_slot=target_slot,
            source="booked",
            decision_reason=reason,
        )

        # If customer moved to a different slot, backfill the old freed slot
        backfill = None
        if target_slot != orig_slot:
            backfill = _try_backfill_freed_slot(visit_date, orig_slot)

        reply = f"All set! {tech['name']} is confirmed for tomorrow {target_slot}."
        return {
            "final_status": status,
            "assigned_technician_id": tech["technician_id"],
            "assigned_technician_name": tech["name"],
            "assigned_slot": target_slot,
            "freed_slot": orig_slot if target_slot != orig_slot else None,
            "waitlist_backfill": backfill,
            "handoff_required": False,
            "decision_reason": reason,
            "agent_reply": reply,
            "transcript": _append_log(state, "decision_agent", reply),
        }

    @traceable(name="decision_agent")
    def decision_agent(state: AgentState) -> dict:
        try:
            with pg.transaction():
                result = _decide(state)
        except Exception:
            result = {"handoff_required": True,
                      "handoff_reason": "Schedule update failed; transaction rolled back for human review.",
                      "agent_reply": "A coordinator must verify your booking before it is confirmed."}
        faq = state.get("rag_answer") or {}
        if faq.get("found"):
            result["agent_reply"] = faq["answer"] + "\n" + result.get("agent_reply", "")
        return result

    # ------------------------------------------------------------------
    # Node 5: Human Handoff Node (Urgent safety, vague time, unknown RAG)
    # ------------------------------------------------------------------
    @traceable(name="human_handoff")
    def human_handoff(state: AgentState) -> dict:
        details = state.get("extracted_details") or {}
        rag_ans = state.get("rag_answer") or {}

        if details.get("is_urgent_safety"):
            priority = "URGENT"
            status = "urgent_human"
            handoff_reason = "Safety hazard reported (burning smell/smoke/spark)."
            reply = (
                "SAFETY ALERT: Please immediately turn off the main power switch and unplug the appliance. "
                "Do not use it. I am escalating this to our urgent human safety team right now."
            )
        elif rag_ans.get("needs_human"):
            priority = "NORMAL"
            status = "needs_human"
            handoff_reason = "Customer question not found in FAQ/price list."
            reply = rag_ans.get("answer") or "I do not have that answer and am passing you to a human agent."
        elif details.get("is_vague_time"):
            priority = "NORMAL"
            status = "needs_human"
            handoff_reason = "Customer provided a vague/unclear time slot."
            reply = (
                "I couldn't confirm an exact 2-hour slot from your reply. "
                "I am passing this to a human coordinator to finalize a time with you."
            )
        else:
            priority = state.get("handoff_priority") or "NORMAL"
            status = "needs_human"
            handoff_reason = state.get("handoff_reason") or "Unclear customer request requires human review."
            reply = state.get("agent_reply") or "Passing your request to a human support agent."

        decision_reason = f"Sent to human ({priority}): {handoff_reason}"
        faq = state.get("rag_answer") or {}
        if faq.get("found") and faq["answer"] not in reply:
            reply = faq["answer"] + "\n" + reply
        return {
            "final_status": status,
            "handoff_required": True,
            "handoff_priority": priority,
            "handoff_reason": handoff_reason,
            "decision_reason": decision_reason,
            "agent_reply": reply,
            "transcript": _append_log(state, "human_handoff", reply),
        }

    # ------------------------------------------------------------------
    # Node 6: Persist to PostgreSQL + MongoDB
    # ------------------------------------------------------------------
    @traceable(name="save_records")
    def save_records(state: AgentState) -> dict:
        details = state.get("extracted_details") or {}
        final_status = state.get("final_status", state.get("call_outcome", "scheduled"))

        # Update relational store (PostgreSQL)
        pg.save_call_response(
            visit_id=state["visit_id"],
            customer_id=state["customer_id"],
            dtmf_input=str(state.get("dtmf_input") or "NO_ANSWER"),
            outcome=state.get("call_outcome", "no_answer"),
            agent_reply=state.get("agent_reply", ""),
        )
        pg.update_visit_status(
            visit_id=state["visit_id"],
            status=final_status,
            issue_summary=details.get("appliance_problem"),
        )
        if details.get("address_landmark"):
            pg.update_customer_landmark(state["customer_id"], details["address_landmark"])

        # Save flexible document to MongoDB
        doc = {
            "visit_id": state["visit_id"],
            "customer_id": state["customer_id"],
            "customer_name": state["customer_name"],
            "visit_date": state["visit_date"],
            "dtmf_input": state.get("dtmf_input"),
            "call_outcome": state.get("call_outcome"),
            "final_status": final_status,
            "handoff_required": bool(state.get("handoff_required", False)),
            "handoff_priority": state.get("handoff_priority"),
            "handoff_reason": state.get("handoff_reason"),
            "decision_reason": state.get("decision_reason"),
            "assigned_technician": state.get("assigned_technician_name"),
            "assigned_slot": state.get("assigned_slot"),
            "freed_slot": state.get("freed_slot"),
            "waitlist_backfill": state.get("waitlist_backfill"),
            "extracted_json": details,
            "rag_answer": state.get("rag_answer"),
            "transcript": state.get("transcript", []),
        }
        mongo.save_run_document(doc)
        return {}

    # ------------------------------------------------------------------
    # Conditional Routing Edges
    # ------------------------------------------------------------------
    def route_after_calling(state: AgentState) -> Literal["detail_agent", "decision_agent"]:
        if state.get("proceed_to_detail"):
            return "detail_agent"
        return "decision_agent"

    def route_after_detail(
        state: AgentState,
    ) -> Literal["human_handoff", "rag_node", "decision_agent"]:
        details = state.get("extracted_details") or {}
        if details.get("is_dnd"):
            return "decision_agent"
        if details.get("is_urgent_safety"):
            return "human_handoff"
        if details.get("intent") == "cancel":
            return "decision_agent"
        if details.get("intent") == "question":
            return "rag_node"
        if details.get("is_vague_time") or details.get("intent") == "unclear":
            return "human_handoff"
        return "decision_agent"

    def route_after_rag(state: AgentState) -> Literal["human_handoff", "decision_agent"]:
        rag_ans = state.get("rag_answer") or {}
        if rag_ans.get("needs_human") or not rag_ans.get("found"):
            return "human_handoff"
        return "decision_agent"

    def route_after_decision(state: AgentState) -> Literal["human_handoff", "save_records"]:
        if state.get("handoff_required"):
            return "human_handoff"
        return "save_records"

    # ------------------------------------------------------------------
    # Assemble Graph
    # ------------------------------------------------------------------
    builder = StateGraph(AgentState)
    builder.add_node("calling_agent", calling_agent)
    builder.add_node("detail_agent", detail_agent)
    builder.add_node("rag_node", rag_node)
    builder.add_node("decision_agent", decision_agent)
    builder.add_node("human_handoff", human_handoff)
    builder.add_node("save_records", save_records)

    builder.add_edge(START, "calling_agent")
    builder.add_conditional_edges("calling_agent", route_after_calling)
    builder.add_conditional_edges("detail_agent", route_after_detail)
    builder.add_conditional_edges("rag_node", route_after_rag)
    builder.add_conditional_edges("decision_agent", route_after_decision)
    builder.add_edge("human_handoff", "save_records")
    builder.add_edge("save_records", END)

    return builder.compile()
