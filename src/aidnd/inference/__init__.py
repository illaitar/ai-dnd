"""Inference — model client, routing by role, structured output.

Project rule: no offline fallbacks. No model → LLMUnavailable; could not parse
response → LLMBadOutput. Both errors honestly reach the player (503 at server boundary).

Key functions
-------------
ModelManager: Central inference router, routes requests by role/model.
OllamaClient: Direct Ollama client with Anthropic API compatibility.
extract(response, tool_name) -> dict | None: Parse structured output.
coerce(obj, required) -> dict | None: Validate required schema fields.
LLMUnavailable: Raised when model unavailable (no offline fallback).
LLMBadOutput: Raised when model output cannot be parsed/validated.
"""

from .client import LLMBadOutput, LLMUnavailable, ModelManager, OllamaClient, OllamaError
from .schemas import (
    ConsequenceSchema,
    ContractOfferSchema,
    ContractStepSchema,
    IntentPlanSchema,
    IntentStepSchema,
    NpcDecisionSchema,
    PersonaSchema,
    SpellLawSchema,
    VerdictSchema,
    WildMagicSchema,
    parse_json_object,
    validate_contract_offer,
    validate_intent_plan,
    validate_npc_decision,
    validate_persona,
    validate_spell_law,
    validate_wild_magic,
)
from .structured import coerce, extract

__all__ = [
    "ConsequenceSchema",
    "ContractOfferSchema",
    "ContractStepSchema",
    "IntentPlanSchema",
    "IntentStepSchema",
    "LLMBadOutput",
    "LLMUnavailable",
    "ModelManager",
    "NpcDecisionSchema",
    "OllamaClient",
    "OllamaError",
    "PersonaSchema",
    "SpellLawSchema",
    "VerdictSchema",
    "WildMagicSchema",
    "coerce",
    "extract",
    "parse_json_object",
    "validate_contract_offer",
    "validate_intent_plan",
    "validate_npc_decision",
    "validate_persona",
    "validate_spell_law",
    "validate_wild_magic",
]
