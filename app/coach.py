"""Premium coaching workflow: Gemini-first reasoning, durable learner memory, and feedback."""
import re
from typing import TypedDict

from . import ai, db

try:
    from langgraph.graph import END, START, StateGraph
except ImportError:  # The API remains usable while an installation is being upgraded.
    END = START = StateGraph = None


class CoachState(TypedDict, total=False):
    profile_id: str
    language: str
    mode: str
    level: str
    topic: str
    notes: str
    history: list[dict]
    learner_text: str
    result: dict


def _coaching_topic(topic: str, profile_id: str) -> str:
    memory = db.coaching_context(profile_id)
    if not memory:
        return topic
    return f"{topic or 'General practice'}\nLearner context: {memory}"


async def _respond(state: CoachState) -> dict:
    history = [*state.get("history", []), {"role": "user", "content": state["learner_text"]}]
    result = await ai.reply(
        state["language"], state["mode"], state["level"],
        _coaching_topic(state.get("topic", ""), state["profile_id"]), state.get("notes", "en"), history,
    )
    return {"result": result}


def _graph():
    if StateGraph is None:
        return None
    workflow = StateGraph(CoachState)
    workflow.add_node("gemini_coach", _respond)
    workflow.add_edge(START, "gemini_coach")
    workflow.add_edge("gemini_coach", END)
    return workflow.compile()


WORKFLOW = _graph()


def _improvement(feedback: str) -> str:
    clean = re.sub(r"\s+", " ", feedback).strip()
    return clean[:500] if clean else "Keep practising short, clear answers and listen for the next question."


async def coach_turn(profile_id: str, language: str, mode: str, level: str, topic: str, notes: str,
                     learner_text: str, history: list[dict]) -> dict:
    state: CoachState = {
        "profile_id": profile_id,
        "language": language,
        "mode": mode,
        "level": level,
        "topic": topic,
        "notes": notes,
        "history": history,
        "learner_text": learner_text,
    }
    result = (await WORKFLOW.ainvoke(state))["result"] if WORKFLOW else (await _respond(state))["result"]
    feedback = str(result.get("note", "")).strip()
    improvement = _improvement(feedback)
    turn_id = db.add_coaching_turn(profile_id, language, mode, level, topic, learner_text,
                                   str(result.get("say", "")), feedback, improvement, str(result.get("provider", "")))
    db.save_memory(profile_id, "latest_coaching_feedback", improvement)
    return {**result, "turn_id": turn_id, "improvement": improvement}


def uses_langgraph() -> bool:
    return WORKFLOW is not None
