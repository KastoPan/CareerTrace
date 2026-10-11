"""Add Career Copilot conversation, run, trace, guard, and proposal schema.

Revision ID: 20260915_0008
Revises: 20260915_0007
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20260915_0008"
down_revision = "20260915_0007"
branch_labels = None
depends_on = None


conversation_status = postgresql.ENUM(
    "active", "archived", "deleting", name="conversation_status", create_type=False
)
conversation_focus_type = postgresql.ENUM(
    "none",
    "resume_target",
    "analysis",
    "match",
    "suggestion",
    name="conversation_focus_type",
    create_type=False,
)
conversation_turn_role = postgresql.ENUM(
    "user", "assistant", "system_notice", name="conversation_turn_role", create_type=False
)
conversation_turn_delivery_status = postgresql.ENUM(
    "queued",
    "streaming",
    "completed",
    "failed",
    name="conversation_turn_delivery_status",
    create_type=False,
)
agent_intent = postgresql.ENUM(
    "targeted_resume_advice",
    "evidence_qa",
    "jd_collaboration",
    "clarification",
    "suggestion_collaboration",
    "unsupported",
    name="agent_intent",
    create_type=False,
)
agent_run_state = postgresql.ENUM(
    "created",
    "routing",
    "planning",
    "retrieving",
    "executing",
    "validating",
    "awaiting_user",
    "responding",
    "completed",
    "failed",
    "cancelled",
    name="agent_run_state",
    create_type=False,
)
agent_step_type = postgresql.ENUM(
    "route",
    "plan",
    "retrieve",
    "tool",
    "guard",
    "respond",
    "wait",
    name="agent_step_type",
    create_type=False,
)
copilot_execution_status = postgresql.ENUM(
    "pending",
    "running",
    "succeeded",
    "failed",
    "cancelled",
    name="copilot_execution_status",
    create_type=False,
)
tool_permission_level = postgresql.ENUM(
    "read",
    "task_create",
    "propose",
    "user_action",
    "commit",
    name="tool_permission_level",
    create_type=False,
)
memory_proposal_type = postgresql.ENUM(
    "career_fact", "preference_rule", name="memory_proposal_type", create_type=False
)
memory_proposal_status = postgresql.ENUM(
    "draft",
    "pending_confirmation",
    "confirmed",
    "edited_confirmed",
    "ignored",
    "expired",
    "cancelled",
    name="memory_proposal_status",
    create_type=False,
)
guard_overall_status = postgresql.ENUM(
    "pass", "revise", "block", "stale", name="guard_overall_status", create_type=False
)
guard_verdict = postgresql.ENUM(
    "entailed",
    "partially_supported",
    "unsupported",
    "contradicted",
    name="guard_verdict",
    create_type=False,
)
guard_source_role = postgresql.ENUM(
    "supporting", "conflicting", name="guard_source_role", create_type=False
)


COPILOT_ENUMS = (
    conversation_status,
    conversation_focus_type,
    conversation_turn_role,
    conversation_turn_delivery_status,
    agent_intent,
    agent_run_state,
    agent_step_type,
    copilot_execution_status,
    tool_permission_level,
    memory_proposal_type,
    memory_proposal_status,
    guard_overall_status,
    guard_verdict,
    guard_source_role,
)


def upgrade() -> None:
    bind = op.get_bind()
    for enum in COPILOT_ENUMS:
        enum.create(bind, checkfirst=True)

    op.add_column("suggestions", sa.Column("target_locator_json", postgresql.JSONB()))
    op.add_column("suggestions", sa.Column("target_text_hash", sa.String(64)))
    op.add_column("suggestions", sa.Column("preference_revision", sa.Integer()))
    op.add_column(
        "suggestions", sa.Column("revision", sa.Integer(), server_default="1", nullable=False)
    )
    op.add_column("suggestions", sa.Column("guard_status", guard_overall_status))
    op.add_column("suggestion_feedback", sa.Column("idempotency_key", sa.String(160)))
    op.create_unique_constraint(
        "uq_suggestion_feedback_idempotency",
        "suggestion_feedback",
        ["profile_id", "idempotency_key"],
    )

    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("status", conversation_status, server_default="active", nullable=False),
        sa.Column("focus_type", conversation_focus_type, server_default="none", nullable=False),
        sa.Column("focus_ref_id", postgresql.UUID(as_uuid=True)),
        sa.Column(
            "focus_snapshot_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
    )
    op.create_index("ix_conversations_profile_id", "conversations", ["profile_id"])

    op.create_table(
        "conversation_turns",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("role", conversation_turn_role, nullable=False),
        sa.Column("content_json", postgresql.JSONB(), nullable=False),
        sa.Column(
            "delivery_status",
            conversation_turn_delivery_status,
            server_default="queued",
            nullable=False,
        ),
        sa.Column("reply_to_turn_id", postgresql.UUID(as_uuid=True)),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column(
            "source_summary_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["reply_to_turn_id"], ["conversation_turns.id"]),
        sa.UniqueConstraint(
            "conversation_id", "sequence_no", name="uq_conversation_turn_sequence"
        ),
    )
    op.create_index("ix_conversation_turns_profile_id", "conversation_turns", ["profile_id"])
    op.create_index(
        "ix_conversation_turns_conversation_id", "conversation_turns", ["conversation_id"]
    )
    op.create_index("ix_conversation_turns_agent_run_id", "conversation_turns", ["agent_run_id"])

    op.create_table(
        "agent_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("trigger_turn_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("retry_of_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("intent", agent_intent),
        sa.Column(
            "goal_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("state", agent_run_state, server_default="created", nullable=False),
        sa.Column(
            "plan_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("current_step_key", sa.String(120)),
        sa.Column("resume_target_step", sa.String(120)),
        sa.Column("waiting_reason", sa.String(80)),
        sa.Column(
            "waiting_payload_schema_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "budget_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "usage_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "input_revision_snapshot_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("lease_owner", sa.String(120)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(80)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["trigger_turn_id"], ["conversation_turns.id"]),
        sa.ForeignKeyConstraint(["retry_of_run_id"], ["agent_runs.id"]),
        sa.UniqueConstraint("profile_id", "idempotency_key", name="uq_agent_runs_idempotency"),
    )
    op.create_index("ix_agent_runs_profile_id", "agent_runs", ["profile_id"])
    op.create_index("ix_agent_runs_conversation_id", "agent_runs", ["conversation_id"])
    op.create_index("ix_agent_runs_state", "agent_runs", ["state"])
    op.create_index(
        "uq_agent_runs_active_conversation",
        "agent_runs",
        ["conversation_id"],
        unique=True,
        postgresql_where=sa.text(
            "state IN ('created','routing','planning','retrieving','executing',"
            "'validating','awaiting_user','responding')"
        ),
    )
    op.create_foreign_key(
        "fk_conversation_turns_agent_run_id",
        "conversation_turns",
        "agent_runs",
        ["agent_run_id"],
        ["id"],
    )

    op.create_table(
        "agent_steps",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("step_key", sa.String(120), nullable=False),
        sa.Column("step_type", agent_step_type, nullable=False),
        sa.Column("attempt_no", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", copilot_execution_status, server_default="pending", nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column(
            "input_revision_snapshot_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "plan_summary_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "output_summary_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(80)),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.UniqueConstraint(
            "agent_run_id", "step_key", "attempt_no", name="uq_agent_step_attempt"
        ),
    )
    op.create_index("ix_agent_steps_profile_id", "agent_steps", ["profile_id"])
    op.create_index("ix_agent_steps_agent_run_id", "agent_steps", ["agent_run_id"])

    op.create_table(
        "tool_calls",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_step_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tool_name", sa.String(120), nullable=False),
        sa.Column("tool_version", sa.String(40), nullable=False),
        sa.Column("permission_level", tool_permission_level, nullable=False),
        sa.Column(
            "input_json_redacted",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column(
            "output_json_redacted",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("output_hash", sa.String(64)),
        sa.Column("status", copilot_execution_status, server_default="pending", nullable=False),
        sa.Column("side_effect_committed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("idempotency_key", sa.String(160)),
        sa.Column("confirmation_grant_id", postgresql.UUID(as_uuid=True)),
        sa.Column("latency_ms", sa.Integer()),
        sa.Column("error_code", sa.String(80)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["agent_step_id"], ["agent_steps.id"]),
        sa.UniqueConstraint("profile_id", "idempotency_key", name="uq_tool_calls_idempotency"),
    )
    op.create_index("ix_tool_calls_profile_id", "tool_calls", ["profile_id"])
    op.create_index("ix_tool_calls_agent_run_id", "tool_calls", ["agent_run_id"])
    op.create_index("ix_tool_calls_agent_step_id", "tool_calls", ["agent_step_id"])

    op.create_table(
        "context_packages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_step_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("schema_version", sa.String(40), nullable=False),
        sa.Column("package_hash", sa.String(64), nullable=False),
        sa.Column("intent", agent_intent, nullable=False),
        sa.Column("task_json", postgresql.JSONB(), nullable=False),
        sa.Column("public_plan_summary", sa.Text()),
        sa.Column(
            "conversation_window_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("conversation_summary_ref", postgresql.UUID(as_uuid=True)),
        sa.Column(
            "fact_refs_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evidence_refs_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "analysis_refs_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "preference_refs_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "target_context_json",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("prompt_version", sa.String(40), nullable=False),
        sa.Column("model_config_json", postgresql.JSONB(), nullable=False),
        sa.Column("budget_json", postgresql.JSONB(), nullable=False),
        sa.Column("token_estimate", sa.Integer(), server_default="0", nullable=False),
        sa.Column("stop_reason", sa.String(80)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["agent_step_id"], ["agent_steps.id"]),
        sa.UniqueConstraint("profile_id", "package_hash", name="uq_context_package_hash"),
    )
    op.create_index("ix_context_packages_profile_id", "context_packages", ["profile_id"])
    op.create_index("ix_context_packages_agent_run_id", "context_packages", ["agent_run_id"])
    op.create_index("ix_context_packages_agent_step_id", "context_packages", ["agent_step_id"])

    op.create_table(
        "memory_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_type", memory_proposal_type, nullable=False),
        sa.Column("payload_json", postgresql.JSONB(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column(
            "source_turn_ids_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "evidence_ids_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("status", memory_proposal_status, server_default="draft", nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("confirmation_grant_id", postgresql.UUID(as_uuid=True)),
        sa.Column("result_object_type", sa.String(80)),
        sa.Column("result_object_id", postgresql.UUID(as_uuid=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
    )
    op.create_index("ix_memory_proposals_profile_id", "memory_proposals", ["profile_id"])
    op.create_index(
        "ix_memory_proposals_conversation_id", "memory_proposals", ["conversation_id"]
    )
    op.create_index("ix_memory_proposals_agent_run_id", "memory_proposals", ["agent_run_id"])

    op.create_table(
        "confirmation_grants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("proposal_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("allowed_action", sa.String(40), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("issued_for_turn_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("nonce_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["proposal_id"], ["memory_proposals.id"]),
        sa.ForeignKeyConstraint(["issued_for_turn_id"], ["conversation_turns.id"]),
        sa.UniqueConstraint("nonce_hash", name="uq_confirmation_grant_nonce_hash"),
    )
    op.create_index("ix_confirmation_grants_profile_id", "confirmation_grants", ["profile_id"])
    op.create_index("ix_confirmation_grants_proposal_id", "confirmation_grants", ["proposal_id"])
    op.create_foreign_key(
        "fk_memory_proposals_confirmation_grant_id",
        "memory_proposals",
        "confirmation_grants",
        ["confirmation_grant_id"],
        ["id"],
    )
    op.create_foreign_key(
        "fk_tool_calls_confirmation_grant_id",
        "tool_calls",
        "confirmation_grants",
        ["confirmation_grant_id"],
        ["id"],
    )

    op.create_table(
        "guard_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_step_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_type", sa.String(40), nullable=False),
        sa.Column("target_ref_id", postgresql.UUID(as_uuid=True)),
        sa.Column("context_package_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supersedes_report_id", postgresql.UUID(as_uuid=True)),
        sa.Column("guard_version", sa.String(40), nullable=False),
        sa.Column("overall_status", guard_overall_status, nullable=False),
        sa.Column("rewrite_attempt", sa.Integer(), server_default="0", nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["agent_step_id"], ["agent_steps.id"]),
        sa.ForeignKeyConstraint(["context_package_id"], ["context_packages.id"]),
        sa.ForeignKeyConstraint(["supersedes_report_id"], ["guard_reports.id"]),
    )
    op.create_index("ix_guard_reports_profile_id", "guard_reports", ["profile_id"])
    op.create_index("ix_guard_reports_agent_run_id", "guard_reports", ["agent_run_id"])

    op.create_table(
        "guard_claims",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("guard_report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("claim_text_hash", sa.String(64), nullable=False),
        sa.Column("claim_type", sa.String(40), nullable=False),
        sa.Column("requested_strength", sa.String(40)),
        sa.Column("verdict", guard_verdict, nullable=False),
        sa.Column("max_strength", sa.String(40)),
        sa.Column("reason_code", sa.String(80)),
        sa.Column("safe_rewrite_constraint", sa.Text()),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["guard_report_id"], ["guard_reports.id"]),
    )
    op.create_index("ix_guard_claims_profile_id", "guard_claims", ["profile_id"])
    op.create_index("ix_guard_claims_guard_report_id", "guard_claims", ["guard_report_id"])

    op.create_table(
        "guard_claim_sources",
        sa.Column("guard_claim_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("source_type", sa.String(40), primary_key=True),
        sa.Column("source_ref_id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("role", guard_source_role, nullable=False),
        sa.ForeignKeyConstraint(["guard_claim_id"], ["guard_claims.id"]),
    )

    op.create_table(
        "suggestion_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("analysis_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_material_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("supersedes_plan_id", postgresql.UUID(as_uuid=True)),
        sa.Column("target_content_hash", sa.String(64), nullable=False),
        sa.Column("corpus_revision", sa.Integer(), nullable=False),
        sa.Column("preference_revision", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.String(40), nullable=False),
        sa.Column("budget_json", postgresql.JSONB(), nullable=False),
        sa.Column("input_snapshot_json", postgresql.JSONB(), nullable=False),
        sa.Column("status", copilot_execution_status, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.ForeignKeyConstraint(["analysis_id"], ["analyses.id"]),
        sa.ForeignKeyConstraint(["target_material_version_id"], ["material_versions.id"]),
        sa.ForeignKeyConstraint(["supersedes_plan_id"], ["suggestion_plans.id"]),
    )
    op.create_index("ix_suggestion_plans_profile_id", "suggestion_plans", ["profile_id"])
    op.create_index("ix_suggestion_plans_agent_run_id", "suggestion_plans", ["agent_run_id"])
    op.create_index("ix_suggestion_plans_analysis_id", "suggestion_plans", ["analysis_id"])

    op.create_table(
        "suggestion_plan_items",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("suggestion_plan_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("target_locator_json", postgresql.JSONB(), nullable=False),
        sa.Column("target_text_hash", sa.String(64), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("character_budget", sa.Integer()),
        sa.Column("dedupe_group", sa.String(80)),
        sa.Column("conflict_status", sa.String(40)),
        sa.Column(
            "source_refs_json",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["suggestion_plan_id"], ["suggestion_plans.id"]),
    )
    op.create_index("ix_suggestion_plan_items_profile_id", "suggestion_plan_items", ["profile_id"])
    op.create_index(
        "ix_suggestion_plan_items_suggestion_plan_id",
        "suggestion_plan_items",
        ["suggestion_plan_id"],
    )

    op.create_table(
        "agent_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("profile_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("agent_run_id", postgresql.UUID(as_uuid=True)),
        sa.Column("sequence_no", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(80), nullable=False),
        sa.Column(
            "payload_json_redacted",
            postgresql.JSONB(),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(["profile_id"], ["profiles.id"]),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"]),
        sa.ForeignKeyConstraint(["agent_run_id"], ["agent_runs.id"]),
        sa.UniqueConstraint("conversation_id", "sequence_no", name="uq_agent_event_sequence"),
    )
    op.create_index("ix_agent_events_profile_id", "agent_events", ["profile_id"])
    op.create_index("ix_agent_events_conversation_id", "agent_events", ["conversation_id"])
    op.create_index("ix_agent_events_agent_run_id", "agent_events", ["agent_run_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_events_agent_run_id", table_name="agent_events")
    op.drop_index("ix_agent_events_conversation_id", table_name="agent_events")
    op.drop_index("ix_agent_events_profile_id", table_name="agent_events")
    op.drop_table("agent_events")

    op.drop_index(
        "ix_suggestion_plan_items_suggestion_plan_id", table_name="suggestion_plan_items"
    )
    op.drop_index("ix_suggestion_plan_items_profile_id", table_name="suggestion_plan_items")
    op.drop_table("suggestion_plan_items")
    op.drop_index("ix_suggestion_plans_analysis_id", table_name="suggestion_plans")
    op.drop_index("ix_suggestion_plans_agent_run_id", table_name="suggestion_plans")
    op.drop_index("ix_suggestion_plans_profile_id", table_name="suggestion_plans")
    op.drop_table("suggestion_plans")

    op.drop_table("guard_claim_sources")
    op.drop_index("ix_guard_claims_guard_report_id", table_name="guard_claims")
    op.drop_index("ix_guard_claims_profile_id", table_name="guard_claims")
    op.drop_table("guard_claims")
    op.drop_index("ix_guard_reports_agent_run_id", table_name="guard_reports")
    op.drop_index("ix_guard_reports_profile_id", table_name="guard_reports")
    op.drop_table("guard_reports")

    op.drop_constraint(
        "fk_tool_calls_confirmation_grant_id", "tool_calls", type_="foreignkey"
    )
    op.drop_constraint(
        "fk_memory_proposals_confirmation_grant_id", "memory_proposals", type_="foreignkey"
    )
    op.drop_index("ix_confirmation_grants_proposal_id", table_name="confirmation_grants")
    op.drop_index("ix_confirmation_grants_profile_id", table_name="confirmation_grants")
    op.drop_table("confirmation_grants")
    op.drop_index("ix_memory_proposals_agent_run_id", table_name="memory_proposals")
    op.drop_index("ix_memory_proposals_conversation_id", table_name="memory_proposals")
    op.drop_index("ix_memory_proposals_profile_id", table_name="memory_proposals")
    op.drop_table("memory_proposals")

    op.drop_index("ix_context_packages_agent_step_id", table_name="context_packages")
    op.drop_index("ix_context_packages_agent_run_id", table_name="context_packages")
    op.drop_index("ix_context_packages_profile_id", table_name="context_packages")
    op.drop_table("context_packages")
    op.drop_index("ix_tool_calls_agent_step_id", table_name="tool_calls")
    op.drop_index("ix_tool_calls_agent_run_id", table_name="tool_calls")
    op.drop_index("ix_tool_calls_profile_id", table_name="tool_calls")
    op.drop_table("tool_calls")
    op.drop_index("ix_agent_steps_agent_run_id", table_name="agent_steps")
    op.drop_index("ix_agent_steps_profile_id", table_name="agent_steps")
    op.drop_table("agent_steps")

    op.drop_constraint(
        "fk_conversation_turns_agent_run_id", "conversation_turns", type_="foreignkey"
    )
    op.drop_index("uq_agent_runs_active_conversation", table_name="agent_runs")
    op.drop_index("ix_agent_runs_state", table_name="agent_runs")
    op.drop_index("ix_agent_runs_conversation_id", table_name="agent_runs")
    op.drop_index("ix_agent_runs_profile_id", table_name="agent_runs")
    op.drop_table("agent_runs")
    op.drop_index("ix_conversation_turns_agent_run_id", table_name="conversation_turns")
    op.drop_index("ix_conversation_turns_conversation_id", table_name="conversation_turns")
    op.drop_index("ix_conversation_turns_profile_id", table_name="conversation_turns")
    op.drop_table("conversation_turns")
    op.drop_index("ix_conversations_profile_id", table_name="conversations")
    op.drop_table("conversations")

    op.drop_constraint(
        "uq_suggestion_feedback_idempotency", "suggestion_feedback", type_="unique"
    )
    op.drop_column("suggestion_feedback", "idempotency_key")
    op.drop_column("suggestions", "guard_status")
    op.drop_column("suggestions", "revision")
    op.drop_column("suggestions", "preference_revision")
    op.drop_column("suggestions", "target_text_hash")
    op.drop_column("suggestions", "target_locator_json")

    bind = op.get_bind()
    for enum in reversed(COPILOT_ENUMS):
        enum.drop(bind, checkfirst=True)
