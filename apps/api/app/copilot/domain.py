from enum import StrEnum


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"
    DELETING = "deleting"


class ConversationFocusType(StrEnum):
    NONE = "none"
    RESUME_TARGET = "resume_target"
    ANALYSIS = "analysis"
    MATCH = "match"
    SUGGESTION = "suggestion"


class TurnRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM_NOTICE = "system_notice"


class TurnDeliveryStatus(StrEnum):
    QUEUED = "queued"
    STREAMING = "streaming"
    COMPLETED = "completed"
    FAILED = "failed"


class AgentIntent(StrEnum):
    TARGETED_RESUME_ADVICE = "targeted_resume_advice"
    EVIDENCE_QA = "evidence_qa"
    JD_COLLABORATION = "jd_collaboration"
    CLARIFICATION = "clarification"
    SUGGESTION_COLLABORATION = "suggestion_collaboration"
    UNSUPPORTED = "unsupported"


class AgentRunState(StrEnum):
    CREATED = "created"
    ROUTING = "routing"
    PLANNING = "planning"
    RETRIEVING = "retrieving"
    EXECUTING = "executing"
    VALIDATING = "validating"
    AWAITING_USER = "awaiting_user"
    RESPONDING = "responding"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


TERMINAL_RUN_STATES = frozenset(
    {AgentRunState.COMPLETED, AgentRunState.FAILED, AgentRunState.CANCELLED}
)

ALLOWED_RUN_TRANSITIONS: dict[AgentRunState, frozenset[AgentRunState]] = {
    AgentRunState.CREATED: frozenset(
        {AgentRunState.ROUTING, AgentRunState.FAILED, AgentRunState.CANCELLED}
    ),
    AgentRunState.ROUTING: frozenset(
        {
            AgentRunState.PLANNING,
            AgentRunState.RESPONDING,
            AgentRunState.FAILED,
            AgentRunState.CANCELLED,
        }
    ),
    AgentRunState.PLANNING: frozenset(
        {
            AgentRunState.RETRIEVING,
            AgentRunState.EXECUTING,
            AgentRunState.AWAITING_USER,
            AgentRunState.RESPONDING,
            AgentRunState.FAILED,
            AgentRunState.CANCELLED,
        }
    ),
    AgentRunState.RETRIEVING: frozenset(
        {
            AgentRunState.EXECUTING,
            AgentRunState.VALIDATING,
            AgentRunState.AWAITING_USER,
            AgentRunState.RESPONDING,
            AgentRunState.FAILED,
            AgentRunState.CANCELLED,
        }
    ),
    AgentRunState.EXECUTING: frozenset(
        {
            AgentRunState.RETRIEVING,
            AgentRunState.VALIDATING,
            AgentRunState.AWAITING_USER,
            AgentRunState.RESPONDING,
            AgentRunState.FAILED,
            AgentRunState.CANCELLED,
        }
    ),
    AgentRunState.VALIDATING: frozenset(
        {
            AgentRunState.EXECUTING,
            AgentRunState.RESPONDING,
            AgentRunState.AWAITING_USER,
            AgentRunState.FAILED,
            AgentRunState.CANCELLED,
        }
    ),
    AgentRunState.AWAITING_USER: frozenset(
        {
            AgentRunState.PLANNING,
            AgentRunState.RETRIEVING,
            AgentRunState.EXECUTING,
            AgentRunState.VALIDATING,
            AgentRunState.FAILED,
            AgentRunState.CANCELLED,
        }
    ),
    AgentRunState.RESPONDING: frozenset(
        {AgentRunState.COMPLETED, AgentRunState.FAILED, AgentRunState.CANCELLED}
    ),
    AgentRunState.COMPLETED: frozenset(),
    AgentRunState.FAILED: frozenset(),
    AgentRunState.CANCELLED: frozenset(),
}


class InvalidAgentRunTransition(ValueError):
    pass


def validate_run_transition(current: AgentRunState, target: AgentRunState) -> None:
    if target not in ALLOWED_RUN_TRANSITIONS[current]:
        raise InvalidAgentRunTransition(f"AgentRun cannot transition from {current} to {target}")


class AgentStepType(StrEnum):
    ROUTE = "route"
    PLAN = "plan"
    RETRIEVE = "retrieve"
    TOOL = "tool"
    GUARD = "guard"
    RESPOND = "respond"
    WAIT = "wait"


class ExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ToolPermissionLevel(StrEnum):
    READ = "read"
    TASK_CREATE = "task_create"
    PROPOSE = "propose"
    USER_ACTION = "user_action"
    COMMIT = "commit"


class MemoryProposalType(StrEnum):
    CAREER_FACT = "career_fact"
    PREFERENCE_RULE = "preference_rule"


class MemoryProposalStatus(StrEnum):
    DRAFT = "draft"
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    EDITED_CONFIRMED = "edited_confirmed"
    IGNORED = "ignored"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class GuardOverallStatus(StrEnum):
    PASS = "pass"
    REVISE = "revise"
    BLOCK = "block"
    STALE = "stale"


class GuardVerdict(StrEnum):
    ENTAILED = "entailed"
    PARTIALLY_SUPPORTED = "partially_supported"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"


class GuardSourceRole(StrEnum):
    SUPPORTING = "supporting"
    CONFLICTING = "conflicting"
