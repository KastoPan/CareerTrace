import re
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.copilot.db_models import (
    AgentRun,
    AgentStep,
    ContextPackage,
    Conversation,
    ConversationTurn,
    GuardClaim,
    MemoryProposal,
    PreferenceRule,
    SuggestionPlan,
    SuggestionPlanItem,
    SuggestionPlanItemDecision,
    SuggestionPlanItemRequirement,
)
from app.copilot.domain import (
    AgentIntent,
    AgentRunState,
    AgentStepType,
    ConversationFocusType,
    ExecutionStatus,
    GuardOverallStatus,
    GuardVerdict,
    MemoryProposalType,
    TurnDeliveryStatus,
    TurnRole,
)
from app.copilot.guard import evaluate_suggestion
from app.copilot.hashing import payload_hash
from app.copilot.services.events import append_event
from app.copilot.services.memory import proposal_payload_hash
from app.copilot.services.plans import (
    latest_conversation_plan,
    plan_stale_reasons,
)
from app.copilot.services.runs import merge_run_usage, transition_run
from app.copilot.tools import ToolExecutor
from app.copilot.tools import c1 as c1_tools  # noqa: F401 - register C1 tools
from app.copilot.tools import c2 as c2_tools  # noqa: F401 - register C2 tools
from app.copilot.tools import c3 as c3_tools  # noqa: F401
from app.copilot.tools import c4 as c4_tools  # noqa: F401
from app.copilot.tools import guard_repair as guard_repair_tools  # noqa: F401
from app.db.models import (
    DEFAULT_PROFILE_ID,
    Analysis,
    AnalysisStatus,
    CareerFact,
    CareerFactReviewStatus,
    CareerFactSupportStatus,
    Evidence,
    Match,
    MatchConclusion,
    MatchEvidence,
    MatchFact,
    MaterialVersion,
    Profile,
    Requirement,
    Suggestion,
)
from app.providers.moonshot import ProviderError


class C1CopilotRunner:
    def __init__(self) -> None:
        self.tools = ToolExecutor()

    def run_once(self, session: Session, run_id: UUID, *, profile_id: UUID = DEFAULT_PROFILE_ID):
        existing_run = session.get(AgentRun, run_id)
        if existing_run is not None and (
            existing_run.state == AgentRunState.AWAITING_USER
            or (existing_run.state == AgentRunState.PLANNING and (existing_run.resume_target_step or (existing_run.goal_json or {}).get("pending_confirmation") or (existing_run.goal_json or {}).get("pending_proposal_ignored") or (existing_run.goal_json or {}).get("pending_proposal_cancelled")))
        ):
            return self._resume_c3(session, existing_run, profile_id)
        run = transition_run(session, run_id, AgentRunState.ROUTING, event_type="run.started", changes={"current_step_key": "route"}, profile_id=profile_id)
        trigger = session.get(ConversationTurn, run.trigger_turn_id)
        conversation = session.get(Conversation, run.conversation_id)
        user_text = self._turn_text(trigger)
        route_step = self._start_step(session, run, "route", AgentStepType.ROUTE, {"purpose": "识别定点简历协作任务"}, payload_hash(user_text))
        run.intent = self._route_intent(user_text, conversation)
        self._finish_step(session, run, route_step, {"intent": run.intent.value})
        if run.intent == AgentIntent.SUGGESTION_COLLABORATION:
            return self._run_suggestion_collaboration(
                session, run, conversation, user_text, profile_id
            )
        if run.intent == AgentIntent.EVIDENCE_QA:
            return self._run_evidence_qa(session, run, user_text, profile_id)
        if run.intent == AgentIntent.JD_COLLABORATION:
            return self._run_global_collaboration(
                session, run, conversation, user_text, profile_id
            )

        transition_run(session, run.id, AgentRunState.PLANNING, changes={"current_step_key": "plan"}, profile_id=profile_id)
        plan_step = self._start_step(session, run, "plan", AgentStepType.PLAN, {"purpose": "确定 Analysis、简历版本与检索计划"}, payload_hash({"text": user_text, "goal": run.goal_json}))
        analysis = self._resolve_analysis(session, run, conversation, profile_id)
        if analysis is None:
            self._finish_step(session, run, plan_step, {"status": "needs_analysis"})
            return self._respond_early(session, run, "我还没有找到可复用的岗位匹配分析。请先在“岗位分析”中选择 JD 和目标简历完成一次匹配，再回来告诉我想修改哪个项目或 bullet。", profile_id)
        plan = {"analysis_id": str(analysis.id), "target_material_version_id": str(analysis.target_material_version_id), "steps": ["resolve_target", "load_matches", "retrieve_evidence", "generate", "guard", "respond"]}
        run.plan_json = plan
        self._finish_step(session, run, plan_step, plan)

        transition_run(session, run.id, AgentRunState.RETRIEVING, changes={"current_step_key": "retrieve"}, profile_id=profile_id)
        retrieve_step = self._start_step(session, run, "retrieve", AgentStepType.RETRIEVE, {"purpose": "定位目标并构建最小证据上下文"}, payload_hash(plan))
        resume_result = self._call(session, run, retrieve_step, "get_resume_version", {"material_version_id": str(analysis.target_material_version_id)})
        if resume_result.status != "ok":
            return self._tool_failure(session, run, retrieve_step, resume_result, profile_id)
        if not resume_result.data.is_active:
            self._finish_step(session, run, retrieve_step, {"status": "target_version_inactive"})
            return self._respond_early(session, run, "这次 Analysis 绑定的简历版本已经不是当前活动版本。请针对当前版本重新执行岗位匹配后再生成建议。", profile_id)
        client_context = run.goal_json.get("client_context") or {}
        locator_hint = client_context.get("target_locator")
        if client_context.get("target_evidence_id"):
            locator_hint = {**(locator_hint or {}), "evidence_id": client_context["target_evidence_id"]}
        target_result = self._call(session, run, retrieve_step, "resolve_resume_target", {"material_version_id": str(analysis.target_material_version_id), "target_description": user_text, "locator_hint": locator_hint})
        if target_result.status != "ok":
            return self._tool_failure(session, run, retrieve_step, target_result, profile_id)
        if target_result.data.status != "resolved" or target_result.data.evidence_id is None:
            candidates = "\n".join(f"- {item['text_preview']}" for item in target_result.data.candidates)
            self._finish_step(session, run, retrieve_step, {"status": target_result.data.status, "candidates": len(target_result.data.candidates)})
            message = "我还不能唯一确定你指的是哪一条简历内容。请补充项目名称、栏目和第几条 bullet。"
            if candidates:
                message += f"\n\n可能的位置：\n{candidates}"
            return self._respond_early(session, run, message, profile_id)
        target_text = self._call(session, run, retrieve_step, "get_target_text", {"material_version_id": str(analysis.target_material_version_id), "evidence_id": str(target_result.data.evidence_id), "expected_text_hash": target_result.data.candidates[0]["text_hash"]})
        analysis_result = self._call(session, run, retrieve_step, "get_analysis", {"analysis_id": str(analysis.id)})
        matches_result = self._call(session, run, retrieve_step, "get_matches", {"analysis_id": str(analysis.id)})
        if any(item.status != "ok" for item in (target_text, analysis_result, matches_result)):
            failed = next(item for item in (target_text, analysis_result, matches_result) if item.status != "ok")
            return self._tool_failure(session, run, retrieve_step, failed, profile_id)
        if analysis_result.data.stale_reasons:
            self._finish_step(session, run, retrieve_step, {"status": "analysis_stale", "reasons": analysis_result.data.stale_reasons})
            return self._respond_early(session, run, "职业档案在这次 Analysis 之后发生了变化，旧匹配已经过期。请重新运行岗位匹配，避免基于失效证据生成简历建议。", profile_id)
        selected_match = self._select_match(
            f"{user_text} {target_text.data.current_text}",
            matches_result.data.matches,
            preferred_match_id=client_context.get("match_id"),
        )
        if selected_match is None:
            self._finish_step(session, run, retrieve_step, {"status": "no_supported_match"})
            return self._respond_early(session, run, "当前 Analysis 中没有足以支撑简历改写的 Match。我不会把证据缺口包装成已有能力；你可以先补充真实经历或选择其他岗位要求。", profile_id)
        claims_result = self._call(session, run, retrieve_step, "search_claims", {"query": f"{user_text} {selected_match['requirement']}", "requirement_ids": [selected_match["requirement_id"]], "preferred_material_version_id": str(analysis.target_material_version_id), "limit": 6})
        fact_ids = list(dict.fromkeys(selected_match.get("fact_ids", []) + ([item["id"] for item in claims_result.data.facts] if claims_result.status == "ok" else [])))[:6]
        if not fact_ids:
            self._finish_step(session, run, retrieve_step, {"status": "evidence_gap"})
            return self._respond_early(session, run, "没有检索到已确认且仍有效的职业事实，因此暂时不能安全生成这条简历文案。", profile_id)
        evidence_result = self._call(session, run, retrieve_step, "expand_evidence", {"fact_ids": fact_ids, "max_items": 8})
        if evidence_result.status != "ok" or not evidence_result.data.evidence:
            return self._tool_failure(session, run, retrieve_step, evidence_result, profile_id)
        evidence_ids = list(dict.fromkeys(selected_match.get("evidence_ids", []) + [item["id"] for item in evidence_result.data.evidence]))[:8]
        facts = self._fact_snapshots(session, fact_ids, profile_id)
        evidence = self._evidence_snapshots(session, evidence_ids, profile_id)
        package = self._context_package(session, run, retrieve_step, user_text, selected_match, target_text.data, facts, evidence, profile_id)
        self._finish_step(session, run, retrieve_step, {"target_evidence_id": str(target_text.data.evidence_id), "match_id": selected_match["id"], "fact_count": len(facts), "evidence_count": len(evidence), "context_package_id": str(package.id)})

        transition_run(session, run.id, AgentRunState.EXECUTING, changes={"current_step_key": "generate"}, profile_id=profile_id)
        generate_step = self._start_step(session, run, "generate", AgentStepType.TOOL, {"purpose": "调用 Kimi 生成定点修改建议"}, package.package_hash)
        generated = self._call(session, run, generate_step, "generate_targeted_suggestion", {"analysis_id": str(analysis.id), "match_id": selected_match["id"], "target_material_version_id": str(analysis.target_material_version_id), "target_evidence_id": str(target_text.data.evidence_id), "expected_text_hash": target_text.data.text_hash, "fact_ids": [item["id"] for item in facts], "evidence_ids": [item["id"] for item in evidence], "user_request": user_text}, idempotency_key=f"{run.id}:generate:v1")
        if generated.status != "ok":
            return self._tool_failure(session, run, generate_step, generated, profile_id)
        self._finish_step(session, run, generate_step, {"suggestion_id": str(generated.data.suggestion_id), "claim_count": len(generated.data.claims)})

        transition_run(session, run.id, AgentRunState.VALIDATING, changes={"current_step_key": "guard"}, profile_id=profile_id)
        guard_step = self._start_step(session, run, "guard", AgentStepType.GUARD, {"purpose": "校验逐条主张、表达强度与来源"}, payload_hash(generated.data.model_dump(mode="json")))
        report = evaluate_suggestion(session, run_id=run.id, step_id=guard_step.id, target_type="suggestion", target_ref_id=generated.data.suggestion_id, context_package_id=package.id, proposed_text=generated.data.proposed_text, claims=generated.data.claims, facts=facts, evidence=evidence, boundary=selected_match["expression_boundary"], profile_id=profile_id)
        suggestion = session.get(Suggestion, generated.data.suggestion_id)
        suggestion.guard_status = report.overall_status
        append_event(session, profile_id=profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="guard.completed", payload={"guard_report_id": str(report.id), "status": report.overall_status.value})
        self._finish_step(session, run, guard_step, {"guard_report_id": str(report.id), "status": report.overall_status.value})

        rewrite_attempt = 0
        if report.overall_status in {GuardOverallStatus.REVISE, GuardOverallStatus.BLOCK}:
            guard_claims = list(session.scalars(select(GuardClaim).where(GuardClaim.guard_report_id == report.id)))
            constraints = [item.safe_rewrite_constraint for item in guard_claims if item.safe_rewrite_constraint]
            if not constraints and not guard_claims:
                constraints = ["重新生成保守文案，并为每个事实性主张返回原文中的连续文本以及有效 Fact、Evidence 来源。"]
            elif not constraints:
                constraints = ["删除所有未完整通过来源校验的事实性主张，只保留原始材料直接支持的内容。"]
            can_prune = any(item.verdict == GuardVerdict.ENTAILED for item in guard_claims)
            transition_run(session, run.id, AgentRunState.EXECUTING, changes={"current_step_key": "generate_revision"}, profile_id=profile_id)
            rewrite_step = self._start_step(
                session,
                run,
                "generate_revision",
                AgentStepType.TOOL,
                {
                    "purpose": (
                        "锁定已通过主张并删除失败片段"
                        if can_prune
                        else "按 Guard 约束重写一次"
                    )
                },
                payload_hash({"constraints": constraints, "can_prune": can_prune}),
            )
            previous_suggestion_id = generated.data.suggestion_id
            if can_prune:
                generated = self._call(
                    session,
                    run,
                    rewrite_step,
                    "prune_suggestion_to_supported_claims",
                    {
                        "guard_report_id": str(report.id),
                        "suggestion_id": str(previous_suggestion_id),
                        "expected_revision": suggestion.revision,
                    },
                    idempotency_key=f"{run.id}:prune-revision:v1",
                )
            else:
                generated = self._call(session, run, rewrite_step, "generate_targeted_suggestion", {"analysis_id": str(analysis.id), "match_id": selected_match["id"], "target_material_version_id": str(analysis.target_material_version_id), "target_evidence_id": str(target_text.data.evidence_id), "expected_text_hash": target_text.data.text_hash, "fact_ids": [item["id"] for item in facts], "evidence_ids": [item["id"] for item in evidence], "user_request": user_text, "rewrite_constraints": constraints, "supersedes_suggestion_id": str(previous_suggestion_id)}, idempotency_key=f"{run.id}:generate-revision:v1")
            if generated.status != "ok":
                return self._tool_failure(session, run, rewrite_step, generated, profile_id)
            self._finish_step(session, run, rewrite_step, {"suggestion_id": str(generated.data.suggestion_id), "supersedes_suggestion_id": str(previous_suggestion_id)})
            transition_run(session, run.id, AgentRunState.VALIDATING, changes={"current_step_key": "guard_revision"}, profile_id=profile_id)
            revision_guard_step = self._start_step(session, run, "guard_revision", AgentStepType.GUARD, {"purpose": "完整复检修正文案"}, payload_hash(generated.data.model_dump(mode="json")))
            previous_report_id = report.id
            report = evaluate_suggestion(session, run_id=run.id, step_id=revision_guard_step.id, target_type="suggestion", target_ref_id=generated.data.suggestion_id, context_package_id=package.id, proposed_text=generated.data.proposed_text, claims=generated.data.claims, facts=facts, evidence=evidence, boundary=selected_match["expression_boundary"], profile_id=profile_id, supersedes_report_id=previous_report_id, rewrite_attempt=1)
            suggestion = session.get(Suggestion, generated.data.suggestion_id)
            suggestion.guard_status = report.overall_status
            append_event(session, profile_id=profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="guard.completed", payload={"guard_report_id": str(report.id), "status": report.overall_status.value, "rewrite_attempt": 1})
            self._finish_step(session, run, revision_guard_step, {"guard_report_id": str(report.id), "status": report.overall_status.value, "rewrite_attempt": 1})
            rewrite_attempt = 1

        transition_run(session, run.id, AgentRunState.RESPONDING, changes={"current_step_key": "respond"}, profile_id=profile_id)
        if report.overall_status != GuardOverallStatus.PASS:
            failed_claims = list(session.scalars(select(GuardClaim).where(GuardClaim.guard_report_id == report.id)))
            reason_codes = list(dict.fromkeys(item.reason_code for item in failed_claims if item.reason_code))
            reason_text = "、".join(reason_codes) or "没有形成可验证的事实主张"
            answer = f"候选文案经过一次安全修正后仍未通过 Evidence Guard，因此没有作为可直接使用的建议展示。主要原因：{reason_text}。请查看右侧逐条 Guard 结果；你可以补充对应职责、结果或指标的原始材料后再生成。"
        else:
            missing = "\n".join(f"- {item}" for item in generated.data.missing_information)
            answer = f"对应岗位要求：\n{selected_match['requirement']}\n\n当前表述：\n{target_text.data.current_text}\n\n问题：\n{generated.data.problem}\n\n建议动作：\n{generated.data.action}\n\n参考表述：\n{generated.data.proposed_text}\n\n修改理由：\n{generated.data.rationale}"
            if missing:
                answer += f"\n\n如果能补充这些信息，建议可能进一步改善：\n{missing}"
            self._focus_suggestion(
                session,
                conversation,
                suggestion,
                context_package_id=package.id,
            )
        respond_step = self._start_step(session, run, "respond", AgentStepType.RESPOND, {"purpose": "组织用户可见回答与来源摘要"}, payload_hash(answer))
        self._append_assistant_turn(session, run, answer, {"suggestion_id": str(generated.data.suggestion_id), "guard_report_id": str(report.id), "context_package_id": str(package.id), "requirement_id": selected_match["requirement_id"], "match_id": selected_match["id"], "fact_ids": [item["id"] for item in facts], "evidence_ids": [item["id"] for item in evidence], "fact_sources": [{"id": item["id"], "text": item["statement"]} for item in facts], "evidence_sources": [{"id": item["id"], "text": item["text"][:500]} for item in evidence]}, profile_id)
        self._finish_step(session, run, respond_step, {"guard_status": report.overall_status.value})
        merge_run_usage(
            run,
            {
                "facts": len(facts),
                "evidence": len(evidence),
                "model_stages": 3 + rewrite_attempt * 2,
                "rewrite_attempts": rewrite_attempt,
            },
        )
        return transition_run(session, run.id, AgentRunState.COMPLETED, event_type="run.completed", changes={"current_step_key": None}, profile_id=profile_id)

    def _call(self, session, run, step, name, arguments, idempotency_key=None, confirmation_grant_id=None):
        return self.tools.execute(session, run_id=run.id, step_id=step.id, tool_name=name, tool_version="v1", arguments=arguments, idempotency_key=idempotency_key, confirmation_grant_id=confirmation_grant_id, profile_id=run.profile_id)

    def _run_suggestion_collaboration(
        self, session, run, conversation, user_text, profile_id
    ):
        transition_run(
            session,
            run.id,
            AgentRunState.PLANNING,
            changes={"current_step_key": "suggestion_context"},
            profile_id=profile_id,
        )
        plan_step = self._start_step(
            session,
            run,
            "suggestion_context",
            AgentStepType.PLAN,
            {"purpose": "读取当前建议焦点并选择多轮快速路径"},
            payload_hash(user_text),
        )
        client_context = run.goal_json.get("client_context") or {}
        suggestion_id = client_context.get("suggestion_id") or (
            conversation.focus_snapshot_json or {}
        ).get("suggestion_id")
        allow_source_refresh = "换一条证据" in user_text or "换证据" in user_text
        if not suggestion_id:
            self._finish_step(session, run, plan_step, {"status": "suggestion_focus_missing"})
            return self._respond_early(
                session,
                run,
                "当前会话还没有可继续调整的建议。请先针对一条简历内容生成建议。",
                profile_id,
            )
        context_result = self._call(
            session,
            run,
            plan_step,
            "get_suggestion",
            {
                "suggestion_id": str(suggestion_id),
                "include_match_sources": allow_source_refresh,
            },
        )
        if context_result.status != "ok":
            return self._tool_failure(
                session, run, plan_step, context_result, profile_id
            )
        context = context_result.data
        if context.stale_reasons or context.has_newer_revision:
            self._finish_step(
                session,
                run,
                plan_step,
                {
                    "status": "suggestion_stale",
                    "reasons": context.stale_reasons,
                    "has_newer_revision": context.has_newer_revision,
                },
            )
            return self._respond_early(
                session,
                run,
                "当前建议依赖的目标、来源或偏好已经变化，不能继续沿用旧版本。请刷新到最新建议，或重新生成定点建议。",
                profile_id,
            )

        action = self._feedback_action(user_text)
        if action is not None:
            run.plan_json = {"path": "feedback", "suggestion_id": str(context.suggestion_id)}
            self._finish_step(session, run, plan_step, run.plan_json)
            return self._run_suggestion_feedback(
                session, run, conversation, context, action, profile_id
            )
        if self._is_explanation_request(user_text):
            run.plan_json = {"path": "explain", "suggestion_id": str(context.suggestion_id)}
            self._finish_step(session, run, plan_step, run.plan_json)
            package = self._c2_context_package(
                session, run, plan_step, user_text, context, profile_id
            )
            sources = self._suggestion_sources(context, package.id)
            answer = (
                f"当前建议（第 {context.revision} 版）：\n{context.proposed_text}"
                f"\n\n为什么这样改：\n{context.rationale}"
                f"\n\n对应岗位要求：\n{context.requirement}"
                "\n\n这次解释只使用当前建议已经绑定的 Fact 和 Evidence，没有重新扩展事实范围。"
            )
            return self._respond_c2(
                session,
                run,
                answer,
                sources,
                profile_id,
                output={"path": "explain", "suggestion_id": str(context.suggestion_id)},
            )
        if self._requests_fabrication(user_text):
            self._finish_step(session, run, plan_step, {"path": "fabrication_refused"})
            return self._respond_early(session, run, "我不能把虚构经历写成职业事实或简历主张。如果你确实做过相关工作，可以补充真实的项目、角色、行动和结果，我会生成待确认提案。", profile_id)
        if self._is_preference_memory_request(user_text):
            self._finish_step(session, run, plan_step, {"path": "preference_proposal"})
            return self._create_c3_proposal(
                session, run, conversation,
                proposal_type="preference_rule",
                payload={"rule_text": user_text, "scope": {"type": "resume_suggestion"}, "suggestion_id": str(context.suggestion_id)},
                rationale="把用户明确表达的后续改写偏好保存为可撤销的独立规则。",
                source_turn_ids=[run.trigger_turn_id], profile_id=profile_id,
            )
        if self._requires_new_fact(user_text):
            self._finish_step(
                session, run, plan_step, {"path": "needs_retrieval_or_clarification"}
            )
            run.plan_json = {
                "path": "c3_fact_clarification", "suggestion_id": str(context.suggestion_id),
                "analysis_id": str(context.analysis_id), "match_id": str(context.match_id),
                "requirement_id": str(context.requirement_id), "original_request": user_text,
            }
            return self._await_c3(
                session, run, "collect_fact", "career_fact_details",
                "这条修改需要引入当前档案里没有的新事实。请补充：项目/场景、你的角色、具体行动或方法、真实结果（没有量化结果可以明确写“无量化数据”）。我会先生成待确认提案，不会直接写入职业档案。",
                {"fields": [
                    {"name": "project", "label": "项目或场景", "required": True},
                    {"name": "role", "label": "你的角色", "required": True},
                    {"name": "action", "label": "具体行动", "required": True},
                    {"name": "method", "label": "方法或技术", "required": False},
                    {"name": "result", "label": "真实结果", "required": True},
                ]}, profile_id,
            )

        run.plan_json = {
            "path": "fast_revision",
            "suggestion_id": str(context.suggestion_id),
            "steps": ["reuse_context", "revise", "guard", "respond"],
        }
        self._finish_step(session, run, plan_step, run.plan_json)
        package = self._c2_context_package(
            session,
            run,
            plan_step,
            user_text,
            context,
            profile_id,
            allow_source_refresh=allow_source_refresh,
        )
        transition_run(
            session,
            run.id,
            AgentRunState.EXECUTING,
            changes={"current_step_key": "revise_suggestion"},
            profile_id=profile_id,
        )
        revise_step = self._start_step(
            session,
            run,
            "revise_suggestion",
            AgentStepType.TOOL,
            {"purpose": "复用当前来源快速创建建议新版本"},
            package.package_hash,
        )
        revised = self._call(
            session,
            run,
            revise_step,
            "revise_suggestion",
            {
                "suggestion_id": str(context.suggestion_id),
                "expected_revision": context.revision,
                "expected_target_hash": context.target_text_hash,
                "requested_changes": [user_text],
                "allow_source_refresh": allow_source_refresh,
            },
            idempotency_key=f"{run.id}:revise:v1",
        )
        if revised.status != "ok":
            if revised.error and revised.error.code == "REVISION_MINIMUM_REACHED":
                self._finish_step(
                    session,
                    run,
                    revise_step,
                    {
                        "status": "minimum_reached",
                        "suggestion_id": str(context.suggestion_id),
                    },
                )
                return self._respond_early(
                    session,
                    run,
                    "当前建议已经接近可安全保留事实的最短形式。为了避免删除关键事实，"
                    "我保留了当前版本；你可以明确告诉我允许删去哪一项内容。",
                    profile_id,
                )
            return self._tool_failure(session, run, revise_step, revised, profile_id)
        self._finish_step(
            session,
            run,
            revise_step,
            {
                "suggestion_id": str(revised.data.suggestion_id),
                "revision": revised.data.revision,
                "supersedes_suggestion_id": str(revised.data.supersedes_suggestion_id),
            },
        )
        report, final_result = self._guard_c2_revision(
            session,
            run,
            revised,
            package,
            user_text,
            profile_id,
        )
        final_suggestion = session.get(Suggestion, final_result.data.suggestion_id)
        transition_run(
            session,
            run.id,
            AgentRunState.RESPONDING,
            changes={"current_step_key": "respond"},
            profile_id=profile_id,
        )
        if report.overall_status == GuardOverallStatus.PASS:
            self._focus_suggestion(
                session,
                conversation,
                final_suggestion,
                context_package_id=package.id,
            )
            answer = (
                f"已生成第 {final_result.data.revision} 版建议。\n\n"
                f"调整内容：\n{final_result.data.change_summary}\n\n"
                f"上一版：\n{context.proposed_text}\n\n"
                f"新版本：\n{final_result.data.proposed_text}\n\n"
                f"调整理由：\n{final_result.data.rationale}"
            )
        else:
            answer = (
                "这次调整没有通过 Evidence Guard，因此没有切换为当前可用版本。"
                "旧建议仍然保留；你可以换一种表达要求，或补充能够支持该表述的原始材料。"
            )
        source_context = (
            final_result.data
            if report.overall_status == GuardOverallStatus.PASS
            else context
        )
        sources = self._suggestion_sources(
            source_context, package.id, guard_report_id=report.id
        )
        if report.overall_status != GuardOverallStatus.PASS:
            sources["attempted_suggestion_id"] = str(final_result.data.suggestion_id)
        respond_step = self._start_step(
            session,
            run,
            "respond",
            AgentStepType.RESPOND,
            {"purpose": "展示建议版本差异与来源"},
            payload_hash(answer),
        )
        self._append_assistant_turn(session, run, answer, sources, profile_id)
        self._finish_step(
            session,
            run,
            respond_step,
            {
                "suggestion_id": str(final_result.data.suggestion_id),
                "revision": final_result.data.revision,
                "guard_status": report.overall_status.value,
            },
        )
        merge_run_usage(
            run,
            {
                "path": "c2_fast_revision",
                "facts": len(final_result.data.facts),
                "evidence": len(final_result.data.evidence),
                "model_stages": 2 + report.rewrite_attempt * 2,
            },
        )
        return transition_run(
            session,
            run.id,
            AgentRunState.COMPLETED,
            event_type="run.completed",
            changes={"current_step_key": None},
            profile_id=profile_id,
        )

    def _guard_c2_revision(
        self, session, run, revised, package, user_text, profile_id
    ):
        allow_source_refresh = "换一条证据" in user_text or "换证据" in user_text
        transition_run(
            session,
            run.id,
            AgentRunState.VALIDATING,
            changes={"current_step_key": "guard_revision"},
            profile_id=profile_id,
        )
        guard_step = self._start_step(
            session,
            run,
            "guard_revision",
            AgentStepType.GUARD,
            {"purpose": "校验调整后文案没有扩展事实或表达强度"},
            payload_hash(revised.data.model_dump(mode="json")),
        )
        suggestion = session.get(Suggestion, revised.data.suggestion_id)
        report = evaluate_suggestion(
            session,
            run_id=run.id,
            step_id=guard_step.id,
            target_type="suggestion",
            target_ref_id=revised.data.suggestion_id,
            context_package_id=package.id,
            proposed_text=revised.data.proposed_text,
            claims=revised.data.claims,
            facts=revised.data.facts,
            evidence=revised.data.evidence,
            boundary=suggestion.expression_boundary_snapshot_json,
            profile_id=profile_id,
        )
        suggestion.guard_status = report.overall_status
        self._finish_step(
            session,
            run,
            guard_step,
            {"guard_report_id": str(report.id), "status": report.overall_status.value},
        )
        append_event(
            session,
            profile_id=profile_id,
            conversation_id=run.conversation_id,
            agent_run_id=run.id,
            event_type="guard.completed",
            payload={"guard_report_id": str(report.id), "status": report.overall_status.value},
        )
        if report.overall_status == GuardOverallStatus.PASS:
            return report, revised

        claims = list(
            session.scalars(select(GuardClaim).where(GuardClaim.guard_report_id == report.id))
        )
        constraints = [item.safe_rewrite_constraint for item in claims if item.safe_rewrite_constraint]
        if not constraints:
            constraints = ["删除所有未通过校验的主张，只保留当前来源直接支持的内容。"]
        can_prune = any(item.verdict == GuardVerdict.ENTAILED for item in claims)
        transition_run(
            session,
            run.id,
            AgentRunState.EXECUTING,
            changes={"current_step_key": "repair_revision"},
            profile_id=profile_id,
        )
        repair_step = self._start_step(
            session,
            run,
            "repair_revision",
            AgentStepType.TOOL,
            {
                "purpose": (
                    "锁定已通过主张并删除失败片段"
                    if can_prune
                    else "按 Guard 约束进行一次安全修正"
                )
            },
            payload_hash({"constraints": constraints, "can_prune": can_prune}),
        )
        if can_prune:
            repaired = self._call(
                session,
                run,
                repair_step,
                "prune_suggestion_to_supported_claims",
                {
                    "guard_report_id": str(report.id),
                    "suggestion_id": str(revised.data.suggestion_id),
                    "expected_revision": revised.data.revision,
                },
                idempotency_key=f"{run.id}:prune-revision:v1",
            )
        else:
            repaired = self._call(
                session,
                run,
                repair_step,
                "revise_suggestion",
                {
                    "suggestion_id": str(revised.data.suggestion_id),
                    "expected_revision": revised.data.revision,
                    "expected_target_hash": suggestion.target_text_hash,
                    "requested_changes": [user_text, "按 Guard 结果进行安全修正"],
                    "rewrite_constraints": constraints,
                    "guard_repair": True,
                    "allow_source_refresh": allow_source_refresh,
                },
                idempotency_key=f"{run.id}:repair-revision:v1",
            )
        if repaired.status != "ok":
            repair_step.status = ExecutionStatus.FAILED
            repair_step.error_code = (
                repaired.error.code if repaired.error else "REVISION_REPAIR_FAILED"
            )
            repair_step.completed_at = datetime.now(UTC)
            return report, revised
        self._finish_step(
            session,
            run,
            repair_step,
            {
                "suggestion_id": str(repaired.data.suggestion_id),
                "revision": repaired.data.revision,
            },
        )
        transition_run(
            session,
            run.id,
            AgentRunState.VALIDATING,
            changes={"current_step_key": "guard_repair"},
            profile_id=profile_id,
        )
        repair_guard_step = self._start_step(
            session,
            run,
            "guard_repair",
            AgentStepType.GUARD,
            {"purpose": "完整复检安全修正版"},
            payload_hash(repaired.data.model_dump(mode="json")),
        )
        repaired_suggestion = session.get(Suggestion, repaired.data.suggestion_id)
        repaired_report = evaluate_suggestion(
            session,
            run_id=run.id,
            step_id=repair_guard_step.id,
            target_type="suggestion",
            target_ref_id=repaired.data.suggestion_id,
            context_package_id=package.id,
            proposed_text=repaired.data.proposed_text,
            claims=repaired.data.claims,
            facts=repaired.data.facts,
            evidence=repaired.data.evidence,
            boundary=repaired_suggestion.expression_boundary_snapshot_json,
            profile_id=profile_id,
            supersedes_report_id=report.id,
            rewrite_attempt=1,
        )
        repaired_suggestion.guard_status = repaired_report.overall_status
        self._finish_step(
            session,
            run,
            repair_guard_step,
            {
                "guard_report_id": str(repaired_report.id),
                "status": repaired_report.overall_status.value,
                "rewrite_attempt": 1,
            },
        )
        append_event(
            session,
            profile_id=profile_id,
            conversation_id=run.conversation_id,
            agent_run_id=run.id,
            event_type="guard.completed",
            payload={
                "guard_report_id": str(repaired_report.id),
                "status": repaired_report.overall_status.value,
                "rewrite_attempt": 1,
            },
        )
        return repaired_report, repaired

    def _await_c3(self, session, run, target_step, reason, message, schema, profile_id, *, proposal_id=None):
        wait_no = session.scalar(select(func.coalesce(func.max(ConversationTurn.sequence_no), 0)).where(ConversationTurn.conversation_id == run.conversation_id)) or 0
        wait_key = f"wait_{target_step}_{wait_no + 1}"
        step = self._start_step(session, run, wait_key, AgentStepType.WAIT, {"purpose": message}, payload_hash({"reason": reason, "schema": schema, "proposal_id": proposal_id}))
        sources = {"waiting_reason": reason, "waiting_payload_schema": schema}
        if proposal_id:
            sources["memory_proposal_id"] = str(proposal_id)
        self._append_assistant_turn(session, run, message, sources, profile_id)
        self._finish_step(session, run, step, {"status": "awaiting_user", "proposal_id": str(proposal_id) if proposal_id else None})
        run.resume_target_step = target_step
        run.waiting_reason = reason
        run.waiting_payload_schema_json = schema
        append_event(session, profile_id=profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="clarification.required", payload={"reason": reason, "resume_target_step": target_step, "proposal_id": str(proposal_id) if proposal_id else None})
        return transition_run(session, run.id, AgentRunState.AWAITING_USER, changes={"current_step_key": wait_key}, profile_id=profile_id)

    def _create_c3_proposal(self, session, run, conversation, *, proposal_type, payload, rationale, source_turn_ids, profile_id):
        transition_run(session, run.id, AgentRunState.EXECUTING, changes={"current_step_key": "create_memory_proposal"}, profile_id=profile_id)
        step = self._start_step(session, run, "create_memory_proposal", AgentStepType.TOOL, {"purpose": "创建可编辑、待确认的记忆提案"}, payload_hash(payload))
        result = self._call(session, run, step, "create_memory_proposal", {
            "proposal_type": proposal_type, "payload": payload, "rationale": rationale,
            "source_turn_ids": [str(item) for item in source_turn_ids], "evidence_ids": [],
        }, idempotency_key=f"{run.id}:memory-proposal:v1")
        if result.status != "ok":
            return self._tool_failure(session, run, step, result, profile_id)
        self._finish_step(session, run, step, {"proposal_id": str(result.data.proposal_id), "proposal_type": proposal_type})
        return self._await_c3(
            session, run, "proposal_confirmation", "memory_proposal_confirmation",
            "我已生成一份记忆提案。请检查提案卡片中的内容；你可以编辑、确认写入，或忽略。只有点击确认后才会改变职业档案或偏好。",
            {"proposal_id": str(result.data.proposal_id), "actions": ["edit", "confirm", "ignore"]},
            profile_id, proposal_id=result.data.proposal_id,
        )

    def _resume_c3(self, session, run, profile_id):
        goal = dict(run.goal_json or {})
        if goal.get("pending_proposal_ignored") or goal.get("pending_proposal_cancelled"):
            if run.state == AgentRunState.AWAITING_USER:
                transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "proposal_ignored"}, profile_id=profile_id)
            decision = "取消" if goal.get("pending_proposal_cancelled") else "忽略"
            goal.pop("pending_proposal_ignored", None)
            goal.pop("pending_proposal_cancelled", None)
            run.goal_json = goal
            return self._respond_early(session, run, f"已{decision}这份记忆提案，没有写入职业事实或偏好，也没有触发局部重算。", profile_id)

        pending = goal.get("pending_confirmation")
        if pending:
            if run.state == AgentRunState.AWAITING_USER:
                transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "confirm_memory"}, profile_id=profile_id)
            proposal = session.get(MemoryProposal, UUID(pending["proposal_id"]))
            if proposal is None:
                return self._respond_early(session, run, "待确认提案已经不存在，本次没有写入。", profile_id)
            transition_run(session, run.id, AgentRunState.EXECUTING, changes={"current_step_key": "confirm_memory"}, profile_id=profile_id)
            step = self._start_step(session, run, "confirm_memory", AgentStepType.TOOL, {"purpose": "校验一次性授权并原子写入确认内容"}, payload_hash(pending))
            tool_name = "confirm_fact_proposal" if proposal.proposal_type == MemoryProposalType.CAREER_FACT else "confirm_preference_proposal"
            arguments = {"proposal_id": str(proposal.id), "expected_revision": proposal.revision, "expected_payload_hash": proposal_payload_hash(proposal)}
            result = self._call(session, run, step, tool_name, arguments, idempotency_key=f"{run.id}:confirm:{proposal.id}:{proposal.revision}", confirmation_grant_id=UUID(pending["grant_id"]))
            if result.status != "ok":
                return self._tool_failure(session, run, step, result, profile_id)
            self._finish_step(session, run, step, {"proposal_id": str(proposal.id), "result_object_id": str(result.data.result_object_id)})
            goal.pop("pending_confirmation", None)
            run.goal_json = goal
            return self._recompute_after_memory(session, run, proposal, result.data.result_object_id, profile_id)

        resume_turn_id = goal.get("resume_turn_id")
        if run.resume_target_step == "collect_fact" and resume_turn_id:
            if run.state == AgentRunState.AWAITING_USER:
                transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "parse_clarification"}, profile_id=profile_id)
            turn = session.get(ConversationTurn, UUID(resume_turn_id))
            details = self._turn_text(turn)
            if len(details) < 12:
                return self._await_c3(session, run, "collect_fact", "career_fact_details_incomplete", "信息还不够具体。请至少写清你做了什么，以及产生了什么真实结果；没有量化数据可以明确说明。", run.waiting_payload_schema_json, profile_id)
            plan = dict(run.plan_json or {})
            structured_details = self._clarification_attributes(details)
            payload = {
                "fact_type": "project",
                "statement": self._clarification_statement(details, structured_details),
                "attributes": {"user_declared": True, "original_request": plan.get("original_request"), **structured_details},
                "suggestion_id": plan.get("suggestion_id"), "analysis_id": plan.get("analysis_id"),
                "match_id": plan.get("match_id"), "requirement_id": plan.get("requirement_id"),
            }
            conversation = session.get(Conversation, run.conversation_id)
            return self._create_c3_proposal(session, run, conversation, proposal_type="career_fact", payload=payload, rationale="用户为当前简历建议补充了可复用的真实项目事实；确认后将作为 clarification 来源写入。", source_turn_ids=[run.trigger_turn_id, turn.id], profile_id=profile_id)
        if run.state == AgentRunState.AWAITING_USER:
            transition_run(session, run.id, AgentRunState.PLANNING, event_type="run.resumed", changes={"current_step_key": "resume_invalid"}, profile_id=profile_id)
        return self._respond_early(session, run, "当前等待上下文已失效，请重新发起这次补充。", profile_id)

    def _recompute_after_memory(self, session, run, proposal, result_object_id, profile_id):
        payload = proposal.payload_json or {}
        suggestion_id = payload.get("suggestion_id") or (session.get(Conversation, run.conversation_id).focus_snapshot_json or {}).get("suggestion_id")
        suggestion = session.get(Suggestion, UUID(str(suggestion_id))) if suggestion_id else None
        if suggestion is None:
            return self._respond_early(session, run, "提案已确认写入。当前建议焦点已经变化，因此没有自动重算旧建议。", profile_id)
        replacement_analysis_id = None
        replacement_match_id = None
        transition_run(session, run.id, AgentRunState.RETRIEVING, changes={"current_step_key": "localized_recompute"}, profile_id=profile_id)
        recompute_step = self._start_step(session, run, "localized_recompute", AgentStepType.RETRIEVE, {"purpose": "仅刷新受影响的 Match 与当前建议上下文"}, payload_hash({"proposal_id": str(proposal.id), "suggestion_id": str(suggestion.id)}))
        context_result = self._call(session, run, recompute_step, "get_suggestion", {"suggestion_id": str(suggestion.id), "include_match_sources": True})
        if context_result.status != "ok":
            return self._tool_failure(session, run, recompute_step, context_result, profile_id)
        context = context_result.data
        expected_stale_reason = "corpus_revision_changed" if proposal.proposal_type == MemoryProposalType.CAREER_FACT else "preference_revision_changed"
        unexpected_stale = [item for item in context.stale_reasons if item != expected_stale_reason]
        if unexpected_stale or context.has_newer_revision:
            self._finish_step(session, run, recompute_step, {"status": "stale", "reasons": unexpected_stale, "has_newer_revision": context.has_newer_revision, "unrelated_requirements_recomputed": 0})
            return self._respond_early(session, run, "记忆提案已经确认写入，但目标文本、来源或建议版本随后发生了变化，因此没有自动改写旧建议。请在最新建议上重新发起调整。", profile_id)
        if proposal.proposal_type == MemoryProposalType.CAREER_FACT:
            replacement_analysis, replacement_match = self._clone_analysis_for_fact(
                session, suggestion, result_object_id, profile_id
            )
            replacement_analysis_id = replacement_analysis.id
            replacement_match_id = replacement_match.id
        if replacement_match_id:
            replacement_match = session.get(Match, replacement_match_id)
            context.analysis_id = replacement_analysis_id
            context.match_id = replacement_match_id
            context.expression_boundary = replacement_match.expression_boundary_json
            fact_rows = session.execute(select(MatchFact, CareerFact).join(CareerFact, CareerFact.id == MatchFact.career_fact_id).where(
                MatchFact.match_id == replacement_match_id,
                CareerFact.enabled.is_(True),
                CareerFact.review_status.in_({CareerFactReviewStatus.CONFIRMED, CareerFactReviewStatus.EDITED_CONFIRMED}),
                CareerFact.support_status == CareerFactSupportStatus.VALID,
            )).all()
            evidence_rows = session.execute(select(MatchEvidence, Evidence).join(Evidence, Evidence.id == MatchEvidence.evidence_id).where(MatchEvidence.match_id == replacement_match_id, Evidence.enabled.is_(True))).all()
            context.facts = [{"id": str(fact.id), "statement": fact.statement, "revision": fact.revision, "review_status": fact.review_status.value, "support_status": fact.support_status.value, "source_type": fact.source_type.value, "enabled": fact.enabled, "role": link.role} for link, fact in fact_rows]
            context.evidence = [{"id": str(item.id), "text": item.text, "text_hash": item.text_hash, "enabled": item.enabled, "locator": item.locator_json, "material_version_id": str(item.material_version_id), "role": link.role} for link, item in evidence_rows]
        package = self._c2_context_package(session, run, recompute_step, "根据已确认记忆局部更新建议", context, profile_id, allow_source_refresh=True)
        self._finish_step(session, run, recompute_step, {"analysis_id": str(replacement_analysis_id or suggestion.analysis_id), "match_id": str(replacement_match_id or suggestion.match_id), "unrelated_requirements_recomputed": 0, "context_package_id": str(package.id)})
        transition_run(session, run.id, AgentRunState.EXECUTING, changes={"current_step_key": "memory_revision"}, profile_id=profile_id)
        revise_step = self._start_step(session, run, "memory_revision", AgentStepType.TOOL, {"purpose": "基于已确认记忆生成当前建议的新版本"}, package.package_hash)
        revised = self._call(session, run, revise_step, "revise_suggestion", {
            "suggestion_id": str(suggestion.id), "expected_revision": context.revision,
            "expected_target_hash": context.target_text_hash,
            "requested_changes": ["结合刚刚确认的事实或偏好，更新当前建议；不要添加其他新信息。"],
            "allow_source_refresh": True,
            "allow_preference_refresh": proposal.proposal_type == MemoryProposalType.PREFERENCE_RULE,
            "allow_corpus_refresh": proposal.proposal_type == MemoryProposalType.CAREER_FACT,
            "analysis_id_override": str(replacement_analysis_id) if replacement_analysis_id else None,
            "match_id_override": str(replacement_match_id) if replacement_match_id else None,
        }, idempotency_key=f"{run.id}:memory-revision:v1")
        if revised.status != "ok":
            return self._tool_failure(session, run, revise_step, revised, profile_id)
        self._finish_step(session, run, revise_step, {"suggestion_id": str(revised.data.suggestion_id), "revision": revised.data.revision})
        report, final_result = self._guard_c2_revision(session, run, revised, package, "根据已确认记忆更新", profile_id)
        final_suggestion = session.get(Suggestion, final_result.data.suggestion_id)
        if report.overall_status == GuardOverallStatus.PASS:
            self._focus_suggestion(session, session.get(Conversation, run.conversation_id), final_suggestion, context_package_id=package.id)
            answer = f"记忆提案已确认写入，并完成局部重算：只更新了当前 Match，没有重新分析其他岗位要求。\n\n更新后的建议：\n{final_result.data.proposed_text}\n\n调整理由：\n{final_result.data.rationale}"
        else:
            answer = "记忆提案已确认写入，当前 Match 也已局部更新；但自动生成的新建议没有通过 Evidence Guard，因此仍保留上一版可用建议。"
        return self._respond_c2(session, run, answer, self._suggestion_sources(final_result.data if report.overall_status == GuardOverallStatus.PASS else context, package.id, report.id), profile_id, output={"path": "c3_local_recompute", "proposal_id": str(proposal.id), "guard_status": report.overall_status.value})

    @staticmethod
    def _clone_analysis_for_fact(session, suggestion, fact_id, profile_id):
        source_analysis = session.get(Analysis, suggestion.analysis_id)
        if source_analysis is None:
            raise ValueError("当前 Suggestion 对应的 Analysis 已不存在，无法局部重算。")
        profile = session.get(Profile, profile_id)
        replacement = Analysis(
            id=uuid4(), profile_id=profile_id, jd_version_id=source_analysis.jd_version_id,
            target_material_version_id=source_analysis.target_material_version_id,
            corpus_revision=profile.corpus_revision if profile else source_analysis.corpus_revision,
            policy_version=source_analysis.policy_version,
            model_config_json={**(source_analysis.model_config_json or {}), "mode": "c3_local_recompute", "source_analysis_id": str(source_analysis.id)},
            status=AnalysisStatus.COMPLETED, completed_at=datetime.now(UTC),
        )
        session.add(replacement)
        session.flush()
        affected = None
        source_matches = list(session.scalars(select(Match).where(Match.analysis_id == source_analysis.id).order_by(Match.created_at)))
        for source_match in source_matches:
            clone = Match(
                id=uuid4(), profile_id=profile_id, analysis_id=replacement.id,
                requirement_id=source_match.requirement_id, conclusion=source_match.conclusion,
                sufficiency=source_match.sufficiency, reason=source_match.reason,
                expression_boundary_json=dict(source_match.expression_boundary_json or {}),
                clarification_question=source_match.clarification_question,
                input_snapshot_json=dict(source_match.input_snapshot_json or {}),
            )
            if source_match.id == suggestion.match_id:
                clone.conclusion = MatchConclusion.PARTIALLY_SUPPORTED
                clone.sufficiency = "partial"
                clone.reason = "用户已确认补充一条相关职业事实；该事实来源为对话澄清，建议按用户声明的边界表达。"
                boundary = dict(clone.expression_boundary_json or {})
                boundary["allowed"] = list(dict.fromkeys([
                    *boundary.get("allowed", []),
                    "可以转述用户已确认的 clarification Fact，但不得补造数字、职责范围或结果强度。",
                ]))
                clone.expression_boundary_json = boundary
                snapshot = dict(clone.input_snapshot_json or {})
                snapshot["facts"] = list(dict.fromkeys([*snapshot.get("facts", []), str(fact_id)]))
                clone.input_snapshot_json = snapshot
                affected = clone
            session.add(clone)
            session.flush()
            source_fact_links = list(session.scalars(select(MatchFact).where(MatchFact.match_id == source_match.id)))
            source_evidence_links = list(session.scalars(select(MatchEvidence).where(MatchEvidence.match_id == source_match.id)))
            session.add_all(MatchFact(match_id=clone.id, career_fact_id=link.career_fact_id, role=link.role) for link in source_fact_links)
            session.add_all(MatchEvidence(match_id=clone.id, evidence_id=link.evidence_id, role=link.role) for link in source_evidence_links)
            if source_match.id == suggestion.match_id and all(link.career_fact_id != fact_id for link in source_fact_links):
                session.add(MatchFact(match_id=clone.id, career_fact_id=fact_id, role="user_confirmed"))
        if affected is None:
            raise ValueError("当前 Suggestion 对应的 Match 已不存在，无法局部重算。")
        session.flush()
        return replacement, affected

    def _run_suggestion_feedback(
        self, session, run, conversation, context, action, profile_id
    ):
        transition_run(
            session,
            run.id,
            AgentRunState.EXECUTING,
            changes={"current_step_key": "record_feedback"},
            profile_id=profile_id,
        )
        step = self._start_step(
            session,
            run,
            "record_feedback",
            AgentStepType.TOOL,
            {"purpose": "记录用户明确提交的建议反馈"},
            payload_hash({"suggestion_id": str(context.suggestion_id), "action": action}),
        )
        result = self._call(
            session,
            run,
            step,
            "record_suggestion_feedback",
            {
                "suggestion_id": str(context.suggestion_id),
                "expected_decision": context.current_decision,
                "action": action,
            },
            idempotency_key=f"{run.id}:feedback:v1",
        )
        if result.status != "ok":
            return self._tool_failure(session, run, step, result, profile_id)
        self._sync_plan_item_decision(
            session,
            run,
            suggestion_id=context.suggestion_id,
            decision=result.data.decision,
            profile_id=profile_id,
        )
        self._finish_step(
            session,
            run,
            step,
            {"feedback_id": str(result.data.feedback_id), "decision": result.data.decision},
        )
        labels = {
            "accepted": "已接受当前建议。它仍然只是建议记录，不会自动修改原简历文件。",
            "ignored": "已忽略当前建议，历史版本和 Trace 会继续保留。",
            "disliked": "已记录为否决；后续可以基于原因生成新的建议版本。",
        }
        snapshot = dict(conversation.focus_snapshot_json or {})
        snapshot["current_decision"] = result.data.decision
        conversation.focus_snapshot_json = snapshot
        conversation.revision += 1
        conversation.updated_at = datetime.now(UTC)
        sources = self._suggestion_sources(context, None)
        return self._respond_c2(
            session,
            run,
            labels.get(result.data.decision, "已记录当前反馈。"),
            sources,
            profile_id,
            output={"path": "feedback", "decision": result.data.decision},
        )

    @staticmethod
    def _sync_plan_item_decision(
        session, run, *, suggestion_id, decision, profile_id
    ):
        suggestion = session.get(Suggestion, suggestion_id)
        if suggestion is None:
            return
        lineage_ids = []
        current = suggestion
        while current is not None and current.id not in lineage_ids:
            lineage_ids.append(current.id)
            current = (
                session.get(Suggestion, current.supersedes_suggestion_id)
                if current.supersedes_suggestion_id
                else None
            )
        item = session.scalar(
            select(SuggestionPlanItem)
            .join(SuggestionPlan, SuggestionPlan.id == SuggestionPlanItem.suggestion_plan_id)
            .join(AgentRun, AgentRun.id == SuggestionPlan.agent_run_id)
            .where(
                SuggestionPlanItem.profile_id == profile_id,
                SuggestionPlanItem.suggestion_id.in_(lineage_ids),
                AgentRun.conversation_id == run.conversation_id,
            )
            .order_by(SuggestionPlanItem.updated_at.desc())
            .limit(1)
            .with_for_update()
        )
        if item is None:
            return
        item.suggestion_id = suggestion.id
        item.guard_status = suggestion.guard_status
        item.current_decision = decision
        item.decision_revision += 1
        item.decision_note = "通过当前建议协作流程同步最新版决策"
        session.add(
            SuggestionPlanItemDecision(
                id=uuid4(),
                profile_id=profile_id,
                suggestion_plan_item_id=item.id,
                action=decision,
                note=item.decision_note,
                revision=item.decision_revision,
                idempotency_key=f"{run.id}:feedback-plan-sync:v1",
            )
        )
        session.flush()

    def _respond_c2(self, session, run, answer, sources, profile_id, *, output):
        transition_run(
            session,
            run.id,
            AgentRunState.RESPONDING,
            changes={"current_step_key": "respond"},
            profile_id=profile_id,
        )
        step = self._start_step(
            session,
            run,
            "respond",
            AgentStepType.RESPOND,
            {"purpose": "返回建议协作结果"},
            payload_hash(answer),
        )
        self._append_assistant_turn(session, run, answer, sources, profile_id)
        self._finish_step(session, run, step, output)
        return transition_run(
            session,
            run.id,
            AgentRunState.COMPLETED,
            event_type="run.completed",
            changes={"current_step_key": None},
            profile_id=profile_id,
        )

    @staticmethod
    def _suggestion_sources(context, context_package_id, guard_report_id=None):
        facts = context.facts
        evidence = context.evidence
        return {
            "suggestion_id": str(context.suggestion_id),
            "suggestion_revision": context.revision,
            "supersedes_suggestion_id": (
                str(context.supersedes_suggestion_id)
                if context.supersedes_suggestion_id
                else None
            ),
            "context_package_id": str(context_package_id) if context_package_id else None,
            "guard_report_id": str(guard_report_id) if guard_report_id else None,
            "fact_ids": [item["id"] for item in facts],
            "evidence_ids": [item["id"] for item in evidence],
            "fact_sources": [
                {"id": item["id"], "text": item["statement"]} for item in facts
            ],
            "evidence_sources": [
                {"id": item["id"], "text": item["text"][:500]} for item in evidence
            ],
        }

    @staticmethod
    def _feedback_action(text):
        normalized = "".join(text.lower().split())
        if normalized in {"接受当前建议", "采纳当前建议", "确认采用当前建议"}:
            return "accepted"
        if normalized in {"忽略当前建议", "暂时忽略当前建议"}:
            return "ignored"
        if normalized in {"否决当前建议", "不采用当前建议", "不喜欢当前建议"}:
            return "disliked"
        return None

    @staticmethod
    def _is_explanation_request(text):
        lowered = text.lower()
        return any(term in lowered for term in ("为什么", "解释原因", "修改理由", "为何"))

    @staticmethod
    def _is_preference_memory_request(text):
        lowered = text.lower()
        return any(prefix in lowered for prefix in ("以后", "记住", "今后")) and any(term in lowered for term in ("不要", "避免", "偏好", "尽量", "都用"))

    @staticmethod
    def _requests_fabrication(text):
        lowered = text.lower()
        return any(term in lowered for term in ("编一个", "虚构", "捏造", "假装做过"))

    @staticmethod
    def _clarification_attributes(text):
        labels = {
            "项目/场景": "project",
            "我的角色": "role",
            "具体行动": "action",
            "方法/技术": "method",
            "真实结果": "result",
        }
        attributes = {}
        for line in text.splitlines():
            separator = "：" if "：" in line else ":" if ":" in line else None
            if separator is None:
                continue
            label, value = line.split(separator, 1)
            field = labels.get(label.strip())
            if field and value.strip() and value.strip() != "未补充":
                attributes[field] = value.strip()
        return attributes

    @staticmethod
    def _clarification_statement(original_text, attributes):
        required = ("project", "role", "action", "result")
        if not all(attributes.get(field) for field in required):
            return original_text.strip()
        method = f"，采用{attributes['method']}" if attributes.get("method") else ""
        return (
            f"在{attributes['project']}中，以{attributes['role']}身份，"
            f"{attributes['action']}{method}；真实结果：{attributes['result']}。"
        )

    @staticmethod
    def _requires_new_fact(text):
        lowered = text.lower()
        return any(
            term in lowered
            for term in (
                "其实我做过",
                "我还做过",
                "我有做过",
                "简历里没写",
                "没写在简历",
                "材料里没写",
                "加入新经历",
                "补充新事实",
            )
        )

    def _run_global_collaboration(
        self, session, run, conversation, user_text, profile_id
    ):
        lowered = user_text.lower()
        execute_requested = any(
            term in lowered
            for term in (
                "执行整份简历计划",
                "生成全部计划建议",
                "生成计划中的建议",
                "执行全部建议",
            )
        )
        if execute_requested:
            return self._execute_suggestion_plan(
                session, run, conversation, user_text, profile_id
            )
        return self._create_suggestion_plan(
            session, run, conversation, user_text, profile_id
        )

    def _create_suggestion_plan(
        self, session, run, conversation, user_text, profile_id
    ):
        transition_run(
            session,
            run.id,
            AgentRunState.PLANNING,
            changes={"current_step_key": "global_plan"},
            profile_id=profile_id,
        )
        plan_step = self._start_step(
            session,
            run,
            "global_plan",
            AgentStepType.PLAN,
            {"purpose": "规划整份简历的 Top-N 优先修改位置"},
            payload_hash(user_text),
        )
        analysis = self._resolve_analysis(session, run, conversation, profile_id)
        if analysis is None:
            self._finish_step(session, run, plan_step, {"status": "needs_analysis"})
            return self._respond_early(
                session,
                run,
                "我还没有找到可用的岗位匹配 Analysis。请先完成 JD 与目标简历的岗位匹配。",
                profile_id,
            )
        max_items = self._requested_plan_size(user_text)
        run.plan_json = {
            "path": "c4_global_plan",
            "analysis_id": str(analysis.id),
            "max_items": max_items,
            "steps": ["load_analysis", "rank_targets", "persist_plan", "respond"],
        }
        self._finish_step(session, run, plan_step, run.plan_json)

        transition_run(
            session,
            run.id,
            AgentRunState.RETRIEVING,
            changes={"current_step_key": "global_context"},
            profile_id=profile_id,
        )
        context_step = self._start_step(
            session,
            run,
            "global_context",
            AgentStepType.RETRIEVE,
            {"purpose": "读取完整 Analysis 与目标简历结构，不扩展职业事实范围"},
            payload_hash(run.plan_json),
        )
        package = self._c4_plan_context_package(
            session, run, context_step, analysis, user_text, max_items, profile_id
        )
        self._finish_step(
            session,
            run,
            context_step,
            {"context_package_id": str(package.id), "analysis_id": str(analysis.id)},
        )

        transition_run(
            session,
            run.id,
            AgentRunState.EXECUTING,
            changes={"current_step_key": "create_suggestion_plan"},
            profile_id=profile_id,
        )
        create_step = self._start_step(
            session,
            run,
            "create_suggestion_plan",
            AgentStepType.TOOL,
            {"purpose": "创建持久化的整份简历优先修改计划"},
            package.package_hash,
        )
        result = self._call(
            session,
            run,
            create_step,
            "create_suggestion_plan",
            {
                "analysis_id": str(analysis.id),
                "max_items": max_items,
                "character_budget_per_item": 180,
                "total_character_budget": min(700, max(180, max_items * 140)),
            },
            idempotency_key=f"{run.id}:global-plan:v1",
        )
        if result.status != "ok":
            return self._tool_failure(session, run, create_step, result, profile_id)
        conversation.focus_type = ConversationFocusType.ANALYSIS
        conversation.focus_ref_id = analysis.id
        conversation.focus_snapshot_json = {
            "analysis_id": str(analysis.id),
            "target_material_version_id": str(analysis.target_material_version_id),
            "suggestion_plan_id": str(result.data.plan_id),
        }
        conversation.revision += 1
        conversation.updated_at = datetime.now(UTC)
        self._finish_step(
            session,
            run,
            create_step,
            {
                "suggestion_plan_id": str(result.data.plan_id),
                "item_count": len(result.data.items),
                "skipped_supported_matches": result.data.skipped_supported_matches,
            },
        )
        lines = []
        for item in result.data.items:
            requirements = "；".join(item.requirement_statements)
            lines.append(
                f"{item.priority}. 目标：{item.target_text[:100]}\n"
                f"   覆盖要求：{requirements}\n"
                f"   原因：{item.reason}"
            )
        answer = (
            f"已生成整份简历 Top-{len(result.data.items)} 修改计划。"
            "已经执行跨 Requirement 合并、事实曝光去重、冲突检测和总字符预算分配；"
            "当前还没有批量生成最终文案。\n\n"
            + "\n\n".join(lines)
            + "\n\n你可以先处理标红的冲突，再点击“生成待处理建议”；每一项都会独立执行 Evidence Guard。"
        )
        return self._respond_c2(
            session,
            run,
            answer,
            {
                "suggestion_plan_id": str(result.data.plan_id),
                "context_package_id": str(package.id),
                "match_ids": [str(item.primary_match_id) for item in result.data.items],
                "evidence_ids": [str(item.target_evidence_id) for item in result.data.items],
            },
            profile_id,
            output={
                "path": "c4_global_plan",
                "suggestion_plan_id": str(result.data.plan_id),
                "item_count": len(result.data.items),
            },
        )

    def _execute_suggestion_plan(
        self, session, run, conversation, user_text, profile_id
    ):
        transition_run(
            session,
            run.id,
            AgentRunState.PLANNING,
            changes={"current_step_key": "batch_plan"},
            profile_id=profile_id,
        )
        plan_step = self._start_step(
            session,
            run,
            "batch_plan",
            AgentStepType.PLAN,
            {"purpose": "校验整份简历计划并确定待生成项"},
            payload_hash(user_text),
        )
        plan_id = self._plan_id_from_text(user_text)
        plan = (
            session.get(SuggestionPlan, plan_id)
            if plan_id is not None
            else latest_conversation_plan(session, conversation.id, profile_id=profile_id)
        )
        plan_owner_run = session.get(AgentRun, plan.agent_run_id) if plan else None
        if (
            plan is None
            or plan.profile_id != profile_id
            or plan_owner_run is None
            or plan_owner_run.conversation_id != conversation.id
        ):
            self._finish_step(session, run, plan_step, {"status": "plan_not_found"})
            return self._respond_early(
                session, run, "没有找到可执行的整份简历修改计划。请先生成计划。", profile_id
            )
        stale = plan_stale_reasons(session, plan)
        if stale:
            self._finish_step(session, run, plan_step, {"status": "stale", "reasons": stale})
            return self._respond_early(
                session,
                run,
                "这份修改计划依赖的职业档案、偏好或简历版本已经变化，请重新生成整份简历计划。",
                profile_id,
            )
        items = list(
            session.scalars(
                select(SuggestionPlanItem)
                .where(
                    SuggestionPlanItem.suggestion_plan_id == plan.id,
                    SuggestionPlanItem.status.in_(
                        {ExecutionStatus.PENDING, ExecutionStatus.FAILED}
                    ),
                )
                .order_by(SuggestionPlanItem.priority)
            )
        )
        run.plan_json = {
            "path": "c4_batch_generation",
            "suggestion_plan_id": str(plan.id),
            "item_ids": [str(item.id) for item in items],
            "failure_isolation": "per_item",
        }
        self._finish_step(session, run, plan_step, run.plan_json)
        if not items:
            return self._respond_early(
                session, run, "这份计划已经没有待生成或可重试的项目。", profile_id
            )

        plan.status = ExecutionStatus.RUNNING
        transition_run(
            session,
            run.id,
            AgentRunState.RETRIEVING,
            changes={"current_step_key": "batch_sources"},
            profile_id=profile_id,
        )
        source_step = self._start_step(
            session,
            run,
            "batch_sources",
            AgentStepType.RETRIEVE,
            {"purpose": "校验每个计划项的目标、Match、Fact 与 Evidence"},
            payload_hash(run.plan_json),
        )
        self._finish_step(
            session,
            run,
            source_step,
            {"item_count": len(items), "suggestion_plan_id": str(plan.id)},
        )
        transition_run(
            session,
            run.id,
            AgentRunState.EXECUTING,
            changes={"current_step_key": "batch_generate"},
            profile_id=profile_id,
        )

        completed: list[SuggestionPlanItem] = []
        failed: list[SuggestionPlanItem] = []
        completed_package_ids: dict[UUID, UUID] = {}
        for index, item in enumerate(items):
            key_suffix = item.id.hex[:8]
            if item.conflict_status == "needs_user_choice":
                item.status = ExecutionStatus.FAILED
                item.error_code = "PLAN_ITEM_CONFLICT_UNRESOLVED"
                failed.append(item)
                continue
            item.status = ExecutionStatus.RUNNING
            item.error_code = None
            match = session.get(Match, item.primary_match_id)
            target = session.get(Evidence, item.target_evidence_id)
            requirement = session.get(Requirement, match.requirement_id) if match else None
            if (
                match is None
                or match.profile_id != profile_id
                or match.analysis_id != plan.analysis_id
                or requirement is None
                or target is None
                or target.profile_id != profile_id
                or not target.enabled
                or target.text_hash != item.target_text_hash
                or target.material_version_id != plan.target_material_version_id
            ):
                item.status = ExecutionStatus.FAILED
                item.error_code = "PLAN_ITEM_STALE"
                failed.append(item)
                continue
            linked_requirements = list(
                session.scalars(
                    select(Requirement)
                    .join(
                        SuggestionPlanItemRequirement,
                        SuggestionPlanItemRequirement.requirement_id == Requirement.id,
                    )
                    .where(
                        SuggestionPlanItemRequirement.suggestion_plan_item_id == item.id
                    )
                )
            )
            linked_matches = list(
                session.scalars(
                    select(Match)
                    .join(
                        SuggestionPlanItemRequirement,
                        SuggestionPlanItemRequirement.match_id == Match.id,
                    )
                    .where(
                        SuggestionPlanItemRequirement.suggestion_plan_item_id == item.id
                    )
                )
            )
            combined_boundary = {
                "allowed": list(dict.fromkeys(
                    str(value)
                    for linked_match in linked_matches
                    for value in (linked_match.expression_boundary_json or {}).get("allowed", [])
                )),
                "forbidden": list(dict.fromkeys(
                    str(value)
                    for linked_match in linked_matches
                    for value in (linked_match.expression_boundary_json or {}).get("forbidden", [])
                )),
            }
            fact_ids = [
                ref["id"]
                for ref in item.source_refs_json
                if ref.get("type") == "career_fact"
            ]
            evidence_ids = [
                ref["id"]
                for ref in item.source_refs_json
                if ref.get("type") == "evidence"
            ]
            facts = self._fact_snapshots(session, fact_ids, profile_id)
            evidence = self._evidence_snapshots(session, evidence_ids, profile_id)
            if not facts:
                item.status = ExecutionStatus.FAILED
                item.error_code = "PLAN_ITEM_SOURCE_STALE"
                failed.append(item)
                continue

            generate_step = self._start_step(
                session,
                run,
                f"batch_generate_{key_suffix}",
                AgentStepType.TOOL,
                {"purpose": f"生成计划项 #{item.priority} 的候选建议"},
                payload_hash({"plan_id": str(plan.id), "item_id": str(item.id)}),
            )
            package = self._c4_item_context_package(
                session,
                run,
                generate_step,
                plan,
                item,
                requirement,
                match,
                target,
                facts,
                evidence,
                profile_id,
            )
            generated = self._call(
                session,
                run,
                generate_step,
                "generate_targeted_suggestion",
                {
                    "analysis_id": str(plan.analysis_id),
                    "match_id": str(match.id),
                    "target_material_version_id": str(plan.target_material_version_id),
                    "target_evidence_id": str(target.id),
                    "expected_text_hash": target.text_hash,
                    "fact_ids": [item["id"] for item in facts],
                    "evidence_ids": [item["id"] for item in evidence],
                    "user_request": (
                        "针对整份简历优化计划生成该位置的安全修改建议；在不增强事实强度的前提下，"
                        "兼容覆盖这些岗位要求："
                        + "；".join(row.statement for row in linked_requirements)
                    ),
                    "rewrite_constraints": [
                        f"候选文案建议控制在 {item.character_budget or 180} 个字符以内。",
                        "每个事实主张必须由其自身来源支持，不得把多个弱证据叠加成更强结论。",
                        *[f"禁止：{value}" for value in combined_boundary["forbidden"]],
                    ],
                    "supersedes_suggestion_id": (
                        str(item.suggestion_id) if item.suggestion_id else None
                    ),
                },
                idempotency_key=f"{run.id}:batch-generate:{item.id}:v1",
            )
            if generated.status != "ok":
                generate_step.status = ExecutionStatus.FAILED
                generate_step.error_code = (
                    generated.error.code if generated.error else "GENERATION_FAILED"
                )
                generate_step.completed_at = datetime.now(UTC)
                item.status = ExecutionStatus.FAILED
                item.error_code = generate_step.error_code
                failed.append(item)
                continue
            self._finish_step(
                session,
                run,
                generate_step,
                {
                    "suggestion_id": str(generated.data.suggestion_id),
                    "context_package_id": str(package.id),
                },
            )
            transition_run(
                session,
                run.id,
                AgentRunState.VALIDATING,
                changes={"current_step_key": f"batch_guard_{key_suffix}"},
                profile_id=profile_id,
            )
            guard_step = self._start_step(
                session,
                run,
                f"batch_guard_{key_suffix}",
                AgentStepType.GUARD,
                {"purpose": f"独立校验计划项 #{item.priority}"},
                payload_hash(generated.data.model_dump(mode="json")),
            )
            try:
                report = evaluate_suggestion(
                    session,
                    run_id=run.id,
                    step_id=guard_step.id,
                    target_type="suggestion",
                    target_ref_id=generated.data.suggestion_id,
                    context_package_id=package.id,
                    proposed_text=generated.data.proposed_text,
                    claims=generated.data.claims,
                    facts=facts,
                    evidence=evidence,
                    boundary=combined_boundary,
                    profile_id=profile_id,
                )
            except ProviderError as exc:
                guard_step.status = ExecutionStatus.FAILED
                guard_step.error_code = exc.code
                guard_step.completed_at = datetime.now(UTC)
                item.suggestion_id = generated.data.suggestion_id
                item.status = ExecutionStatus.FAILED
                item.error_code = exc.code
                failed.append(item)
                append_event(
                    session,
                    profile_id=profile_id,
                    conversation_id=run.conversation_id,
                    agent_run_id=run.id,
                    event_type="step.failed",
                    payload={
                        "step_id": str(guard_step.id),
                        "step_key": guard_step.step_key,
                        "error_code": exc.code,
                    },
                )
                if index < len(items) - 1:
                    transition_run(
                        session,
                        run.id,
                        AgentRunState.EXECUTING,
                        changes={"current_step_key": "batch_generate"},
                        profile_id=profile_id,
                    )
                continue
            suggestion = session.get(Suggestion, generated.data.suggestion_id)
            suggestion.guard_status = report.overall_status
            item.suggestion_id = suggestion.id
            item.guard_status = report.overall_status
            item.status = (
                ExecutionStatus.SUCCEEDED
                if report.overall_status == GuardOverallStatus.PASS
                else ExecutionStatus.FAILED
            )
            item.error_code = (
                None
                if item.status == ExecutionStatus.SUCCEEDED
                else f"GUARD_{report.overall_status.value.upper()}"
            )
            self._finish_step(
                session,
                run,
                guard_step,
                {
                    "guard_report_id": str(report.id),
                    "status": report.overall_status.value,
                    "suggestion_plan_item_id": str(item.id),
                },
            )
            append_event(
                session,
                profile_id=profile_id,
                conversation_id=run.conversation_id,
                agent_run_id=run.id,
                event_type="guard.completed",
                payload={
                    "guard_report_id": str(report.id),
                    "status": report.overall_status.value,
                    "suggestion_plan_item_id": str(item.id),
                },
            )
            (completed if item.status == ExecutionStatus.SUCCEEDED else failed).append(item)
            if item.status == ExecutionStatus.SUCCEEDED:
                completed_package_ids[suggestion.id] = package.id
            if index < len(items) - 1:
                transition_run(
                    session,
                    run.id,
                    AgentRunState.EXECUTING,
                    changes={"current_step_key": "batch_generate"},
                    profile_id=profile_id,
                )

        plan.status = (
            ExecutionStatus.SUCCEEDED if completed else ExecutionStatus.FAILED
        )
        plan.budget_json = {
            **(plan.budget_json or {}),
            "generated_items": len(completed),
            "failed_items": len(failed),
            "batch_run_id": str(run.id),
        }
        if run.state == AgentRunState.VALIDATING:
            transition_run(
                session,
                run.id,
                AgentRunState.EXECUTING,
                changes={"current_step_key": "batch_summary"},
                profile_id=profile_id,
            )
        lines = [
            f"- 第 {item.priority} 项：已通过 Guard，Suggestion {item.suggestion_id}"
            for item in completed
        ] + [
            f"- 第 {item.priority} 项：失败（{item.error_code}）"
            for item in failed
        ]
        answer = (
            f"批量生成完成：{len(completed)} 项通过，{len(failed)} 项失败。"
            "每一项都独立生成和校验，失败项没有影响其他项。\n\n"
            + "\n".join(lines)
        )
        if len(completed) == 1:
            focused_suggestion = session.get(Suggestion, completed[0].suggestion_id)
            if focused_suggestion is not None:
                self._focus_suggestion(
                    session,
                    conversation,
                    focused_suggestion,
                    context_package_id=completed_package_ids[focused_suggestion.id],
                )
        return self._respond_c2(
            session,
            run,
            answer,
            {
                "suggestion_plan_id": str(plan.id),
                "suggestion_ids": [str(item.suggestion_id) for item in completed],
                "suggestion_id": (
                    str(completed[0].suggestion_id) if len(completed) == 1 else None
                ),
            },
            profile_id,
            output={
                "path": "c4_batch_generation",
                "suggestion_plan_id": str(plan.id),
                "succeeded": len(completed),
                "failed": len(failed),
            },
        )

    @staticmethod
    def _requested_plan_size(text):
        match = re.search(r"(?:top\s*)?([1-5一二三四五])\s*(?:处|条|项)?", text.lower())
        if match is None:
            return 3
        return {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5}.get(
            match.group(1), int(match.group(1)) if match.group(1).isdigit() else 3
        )

    @staticmethod
    def _plan_id_from_text(text):
        match = re.search(
            r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[1-5][0-9a-fA-F]{3}-[89abAB][0-9a-fA-F]{3}-[0-9a-fA-F]{12}\b",
            text,
        )
        return UUID(match.group(0)) if match else None

    def _run_evidence_qa(self, session, run, user_text, profile_id):
        transition_run(session, run.id, AgentRunState.PLANNING, changes={"current_step_key": "plan"}, profile_id=profile_id)
        plan_step = self._start_step(session, run, "plan", AgentStepType.PLAN, {"purpose": "规划职业证据问答"}, payload_hash(user_text))
        run.plan_json = {"steps": ["search_claims", "expand_evidence", "answer", "guard", "respond"]}
        self._finish_step(session, run, plan_step, run.plan_json)
        transition_run(session, run.id, AgentRunState.RETRIEVING, changes={"current_step_key": "retrieve"}, profile_id=profile_id)
        retrieve_step = self._start_step(session, run, "retrieve", AgentStepType.RETRIEVE, {"purpose": "召回可信事实并展开原始 Evidence"}, payload_hash(run.plan_json))
        conversation = session.get(Conversation, run.conversation_id)
        analysis = self._resolve_analysis(session, run, conversation, profile_id)
        preferred_version_id = str(analysis.target_material_version_id) if analysis else None
        claims_result = self._call(session, run, retrieve_step, "search_claims", {"query": user_text, "requirement_ids": [], "preferred_material_version_id": preferred_version_id, "limit": 6})
        if claims_result.status != "ok" or not claims_result.data.facts:
            self._finish_step(session, run, retrieve_step, {"status": "no_sources"})
            return self._respond_early(session, run, "当前已确认职业档案中没有检索到足以回答这个问题的事实。这表示档案证据不足，不代表你客观上没有相关经历。", profile_id)
        fact_ids = [item["id"] for item in claims_result.data.facts]
        evidence_result = self._call(session, run, retrieve_step, "expand_evidence", {"fact_ids": fact_ids, "max_items": 8})
        if evidence_result.status != "ok" or not evidence_result.data.evidence:
            return self._tool_failure(session, run, retrieve_step, evidence_result, profile_id)
        evidence_ids = [item["id"] for item in evidence_result.data.evidence]
        facts = self._fact_snapshots(session, fact_ids, profile_id)
        evidence = self._evidence_snapshots(session, evidence_ids, profile_id)
        snapshot = {"run_id": str(run.id), "task": user_text, "facts": facts, "evidence": evidence}
        package = ContextPackage(id=uuid4(), profile_id=profile_id, agent_run_id=run.id, agent_step_id=retrieve_step.id, schema_version="context-package-c1.1-v1", package_hash=payload_hash(snapshot), intent=AgentIntent.EVIDENCE_QA, task_json={"user_request": user_text}, public_plan_summary="优先检索当前简历范围内的已确认事实，展开最小原始 Evidence，生成回答并逐主张校验。", conversation_window_json=[], fact_refs_json=[{"id": item["id"], "revision": item["revision"]} for item in facts], evidence_refs_json=[{"id": item["id"], "text_hash": item["text_hash"]} for item in evidence], analysis_refs_json=[{"analysis_id": str(analysis.id)}] if analysis else [], preference_refs_json=[], target_context_json={"preferred_material_version_id": preferred_version_id} if preferred_version_id else {}, prompt_version="copilot-evidence-qa-c1.1-v1", model_config_json={"provider": "moonshot"}, budget_json={"max_facts": 6, "max_evidence": 8, "max_evidence_chars": 9600}, token_estimate=sum(len(item["statement"][:800]) for item in facts) + sum(len(item["text"][:1200]) for item in evidence), stop_reason="evidence_budget_satisfied")
        session.add(package); session.flush()
        self._finish_step(session, run, retrieve_step, {"fact_count": len(facts), "evidence_count": len(evidence), "context_package_id": str(package.id)})
        transition_run(session, run.id, AgentRunState.EXECUTING, changes={"current_step_key": "answer"}, profile_id=profile_id)
        answer_step = self._start_step(session, run, "answer", AgentStepType.TOOL, {"purpose": "调用 Kimi 生成证据约束回答"}, package.package_hash)
        answer_result = self._call(session, run, answer_step, "answer_evidence_question", {"question": user_text, "fact_ids": fact_ids, "evidence_ids": evidence_ids})
        if answer_result.status != "ok":
            return self._tool_failure(session, run, answer_step, answer_result, profile_id)
        self._finish_step(session, run, answer_step, {"claim_count": len(answer_result.data.claims)})
        transition_run(session, run.id, AgentRunState.VALIDATING, changes={"current_step_key": "guard"}, profile_id=profile_id)
        guard_step = self._start_step(session, run, "guard", AgentStepType.GUARD, {"purpose": "校验证据问答中的事实主张"}, payload_hash(answer_result.data.model_dump(mode="json")))
        report = evaluate_suggestion(session, run_id=run.id, step_id=guard_step.id, target_type="answer", target_ref_id=None, context_package_id=package.id, proposed_text=answer_result.data.answer, claims=answer_result.data.claims, facts=facts, evidence=evidence, boundary={"forbidden": []}, profile_id=profile_id)
        append_event(session, profile_id=profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="guard.completed", payload={"guard_report_id": str(report.id), "status": report.overall_status.value})
        self._finish_step(session, run, guard_step, {"guard_report_id": str(report.id), "status": report.overall_status.value})
        transition_run(session, run.id, AgentRunState.RESPONDING, changes={"current_step_key": "respond"}, profile_id=profile_id)
        if report.overall_status == GuardOverallStatus.PASS:
            answer = answer_result.data.answer
            if answer_result.data.limitations:
                answer += "\n\n当前限制：\n" + "\n".join(f"- {item}" for item in answer_result.data.limitations)
        else:
            answer = "这份回答没有通过 Evidence Guard，因此我没有展示其中可能越界的事实主张。你可以补充更明确的原始材料后重试。"
        respond_step = self._start_step(session, run, "respond", AgentStepType.RESPOND, {"purpose": "返回带来源的证据问答"}, payload_hash(answer))
        self._append_assistant_turn(session, run, answer, {"guard_report_id": str(report.id), "context_package_id": str(package.id), "fact_ids": fact_ids, "evidence_ids": evidence_ids, "fact_sources": [{"id": item["id"], "text": item["statement"]} for item in facts], "evidence_sources": [{"id": item["id"], "text": item["text"][:500]} for item in evidence]}, profile_id)
        self._finish_step(session, run, respond_step, {"guard_status": report.overall_status.value})
        merge_run_usage(
            run,
            {"facts": len(facts), "evidence": len(evidence), "model_stages": 2},
        )
        return transition_run(session, run.id, AgentRunState.COMPLETED, event_type="run.completed", changes={"current_step_key": None}, profile_id=profile_id)

    @staticmethod
    def _route_intent(text: str, conversation=None) -> AgentIntent:
        lowered = text.lower()
        global_terms = (
            "整份简历",
            "最值得改",
            "前三处",
            "前3处",
            "top 3",
            "top3",
            "整体优化",
            "全局修改",
            "执行全部建议",
            "生成全部计划建议",
            "生成计划中的建议",
        )
        if any(term in lowered for term in global_terms):
            return AgentIntent.JD_COLLABORATION
        collaboration_terms = (
            "更短",
            "短一点",
            "短一些",
            "再短",
            "精简",
            "缩短",
            "更保守",
            "保守一点",
            "克制",
            "突出",
            "强调",
            "为什么",
            "解释",
            "换一条证据",
            "接受当前建议",
            "采纳当前建议",
            "忽略当前建议",
            "否决当前建议",
            "不采用当前建议",
            "不喜欢当前建议",
            "其实我做过",
            "我还做过",
            "我有做过",
            "简历里没写",
            "没写在简历",
            "材料里没写",
            "以后",
            "今后",
            "记住",
            "偏好",
            "编一个",
            "虚构",
            "捏造",
            "假装做过",
            "调整当前建议",
            "修改当前建议",
        )
        focus_is_suggestion = bool(
            conversation
            and conversation.focus_type == ConversationFocusType.SUGGESTION
            and (conversation.focus_snapshot_json or {}).get("suggestion_id")
        )
        targeted_terms = ("简历", "怎么改", "修改", "改写", "bullet", "表述", "这一条", "第几条")
        if any(term in lowered for term in collaboration_terms) and (
            focus_is_suggestion
            or "当前建议" in lowered
            or not any(term in lowered for term in targeted_terms)
        ):
            return AgentIntent.SUGGESTION_COLLABORATION
        return AgentIntent.TARGETED_RESUME_ADVICE if any(term in lowered for term in targeted_terms) else AgentIntent.EVIDENCE_QA

    @staticmethod
    def _resolve_analysis(session, run, conversation, profile_id):
        context = run.goal_json.get("client_context") or {}
        analysis_id = context.get("analysis_id") or (conversation.focus_snapshot_json or {}).get("analysis_id")
        if analysis_id:
            try:
                return session.scalar(select(Analysis).where(Analysis.id == UUID(str(analysis_id)), Analysis.profile_id == profile_id, Analysis.status == AnalysisStatus.COMPLETED))
            except ValueError:
                return None
        return session.scalar(select(Analysis).where(Analysis.profile_id == profile_id, Analysis.status == AnalysisStatus.COMPLETED).order_by(Analysis.created_at.desc()).limit(1))

    @staticmethod
    def _select_match(user_text, matches, preferred_match_id=None):
        supported = [item for item in matches if item["conclusion"] in {MatchConclusion.FULLY_SUPPORTED.value, MatchConclusion.PARTIALLY_SUPPORTED.value}]
        if not supported:
            return None
        if preferred_match_id:
            preferred = next((item for item in supported if item["id"] == str(preferred_match_id)), None)
            if preferred is not None:
                return preferred
        text = user_text.lower()
        def score(item):
            terms = [str(word).lower() for word in item.get("keywords", [])] + item["requirement"].lower().split()
            importance = {"critical": 3, "high": 2, "normal": 1}.get(item.get("importance"), 0)
            return sum(1 for term in terms if len(term) >= 2 and term in text) * 10 + importance
        return max(supported, key=score)

    @staticmethod
    def _fact_snapshots(session, ids, profile_id):
        uuid_ids = [UUID(str(item)) for item in ids]
        rows = list(session.scalars(select(CareerFact).where(CareerFact.id.in_(uuid_ids), CareerFact.profile_id == profile_id, CareerFact.enabled.is_(True))))
        return [{"id": str(item.id), "statement": item.statement, "revision": item.revision, "review_status": item.review_status.value, "support_status": item.support_status.value, "source_type": item.source_type.value} for item in rows]

    @staticmethod
    def _evidence_snapshots(session, ids, profile_id):
        uuid_ids = [UUID(str(item)) for item in ids]
        rows = list(session.scalars(select(Evidence).where(Evidence.id.in_(uuid_ids), Evidence.profile_id == profile_id, Evidence.enabled.is_(True))))
        return [{"id": str(item.id), "text": item.text, "text_hash": item.text_hash, "locator": item.locator_json, "material_version_id": str(item.material_version_id)} for item in rows]

    @staticmethod
    def _context_package(session, run, step, user_text, match, target, facts, evidence, profile_id):
        profile = session.get(Profile, profile_id)
        preferences = list(session.scalars(select(PreferenceRule).where(PreferenceRule.profile_id == profile_id, PreferenceRule.enabled.is_(True)).order_by(PreferenceRule.created_at)))
        preference_refs = [{"id": str(item.id), "revision": item.revision, "rule_text": item.rule_text} for item in preferences]
        snapshot = {"run_id": str(run.id), "task": user_text, "match_id": match["id"], "target": target.model_dump(mode="json"), "facts": facts, "evidence": evidence, "preferences": preference_refs, "corpus_revision": profile.corpus_revision if profile else 0, "preference_revision": profile.preference_revision if profile else 0}
        package = ContextPackage(id=uuid4(), profile_id=profile_id, agent_run_id=run.id, agent_step_id=step.id, schema_version="context-package-c1.1-v1", package_hash=payload_hash(snapshot), intent=AgentIntent.TARGETED_RESUME_ADVICE, task_json={"user_request": user_text, "match_id": match["id"]}, public_plan_summary="定位简历目标，复用岗位匹配，优先召回当前简历事实，应用已确认偏好，展开最小原始 Evidence，生成后执行 Evidence Guard。", conversation_window_json=[], fact_refs_json=[{"id": item["id"], "revision": item["revision"]} for item in facts], evidence_refs_json=[{"id": item["id"], "text_hash": item["text_hash"]} for item in evidence], analysis_refs_json=[{"match_id": match["id"], "requirement_id": match["requirement_id"]}], preference_refs_json=preference_refs, target_context_json=target.model_dump(mode="json"), prompt_version="copilot-c1.1-v1", model_config_json={"provider": "moonshot"}, budget_json={"max_facts": 6, "max_evidence": 8}, token_estimate=sum(len(item["statement"]) for item in facts) + sum(len(item["text"]) for item in evidence) + sum(len(item.rule_text) for item in preferences), stop_reason="sufficient_sources")
        session.add(package); session.flush(); return package

    @staticmethod
    def _c2_context_package(
        session,
        run,
        step,
        user_text,
        context,
        profile_id,
        *,
        allow_source_refresh=False,
    ):
        profile = session.get(Profile, profile_id)
        preferences = list(session.scalars(select(PreferenceRule).where(PreferenceRule.profile_id == profile_id, PreferenceRule.enabled.is_(True)).order_by(PreferenceRule.created_at)))
        recent_turns = list(
            session.scalars(
                select(ConversationTurn)
                .where(ConversationTurn.conversation_id == run.conversation_id)
                .order_by(ConversationTurn.sequence_no.desc())
                .limit(6)
            )
        )
        window = [
            {
                "role": turn.role.value,
                "text": " ".join(
                    block.get("text", "")
                    for block in turn.content_json
                    if block.get("type") == "text"
                )[:1000],
            }
            for turn in reversed(recent_turns)
        ]
        snapshot = {
            "run_id": str(run.id),
            "task": user_text,
            "suggestion_id": str(context.suggestion_id),
            "suggestion_revision": context.revision,
            "target_text_hash": context.target_text_hash,
            "facts": context.facts,
            "evidence": context.evidence,
            "preference_revision": profile.preference_revision if profile else 0,
            "preferences": [{"id": str(item.id), "revision": item.revision, "rule_text": item.rule_text} for item in preferences],
        }
        package = ContextPackage(
            id=uuid4(),
            profile_id=profile_id,
            agent_run_id=run.id,
            agent_step_id=step.id,
            schema_version="context-package-c2-v1",
            package_hash=payload_hash(snapshot),
            intent=AgentIntent.SUGGESTION_COLLABORATION,
            task_json={
                "user_request": user_text,
                "suggestion_id": str(context.suggestion_id),
                "suggestion_revision": context.revision,
            },
            public_plan_summary="复用当前建议的版本快照、Fact 与 Evidence，只调整用户指定维度，再执行完整 Evidence Guard。",
            conversation_window_json=window,
            fact_refs_json=[
                {"id": item["id"], "revision": item["revision"]}
                for item in context.facts
            ],
            evidence_refs_json=[
                {"id": item["id"], "text_hash": item["text_hash"]}
                for item in context.evidence
            ],
            analysis_refs_json=[
                {
                    "analysis_id": str(context.analysis_id),
                    "match_id": str(context.match_id),
                    "requirement_id": str(context.requirement_id),
                }
            ],
            preference_refs_json=[{"id": str(item.id), "revision": item.revision, "rule_text": item.rule_text} for item in preferences],
            target_context_json={
                "suggestion_id": str(context.suggestion_id),
                "suggestion_revision": context.revision,
                "material_version_id": str(context.target_material_version_id),
                "locator": context.target_locator,
                "text_hash": context.target_text_hash,
            },
            prompt_version="copilot-suggestion-revision-c2-v1",
            model_config_json={"provider": "moonshot", "path": "fast_revision"},
            budget_json={
                "max_facts": len(context.facts),
                "max_evidence": len(context.evidence),
                "allow_new_sources": allow_source_refresh,
            },
            token_estimate=sum(len(item["statement"]) for item in context.facts)
            + sum(len(item["text"]) for item in context.evidence)
            + sum(len(item.rule_text) for item in preferences),
            stop_reason="reused_valid_suggestion_context",
        )
        session.add(package)
        session.flush()
        return package

    @staticmethod
    def _c4_plan_context_package(
        session, run, step, analysis, user_text, max_items, profile_id
    ):
        profile = session.get(Profile, profile_id)
        target = session.get(MaterialVersion, analysis.target_material_version_id)
        rows = session.execute(
            select(Match, Requirement)
            .join(Requirement, Requirement.id == Match.requirement_id)
            .where(Match.analysis_id == analysis.id)
            .order_by(Match.created_at)
        ).all()
        analysis_refs = [
            {
                "analysis_id": str(analysis.id),
                "match_id": str(match.id),
                "requirement_id": str(requirement.id),
                "requirement_revision": requirement.revision,
                "importance": requirement.importance.value,
                "conclusion": match.conclusion.value,
            }
            for match, requirement in rows
        ]
        snapshot = {
            "run_id": str(run.id),
            "analysis_id": str(analysis.id),
            "target_material_version_id": str(analysis.target_material_version_id),
            "target_content_hash": target.content_hash if target else None,
            "corpus_revision": profile.corpus_revision if profile else 0,
            "preference_revision": profile.preference_revision if profile else 0,
            "max_items": max_items,
            "analysis_refs": analysis_refs,
        }
        package = ContextPackage(
            id=uuid4(),
            profile_id=profile_id,
            agent_run_id=run.id,
            agent_step_id=step.id,
            schema_version="context-package-c4.0-v1",
            package_hash=payload_hash(snapshot),
            intent=AgentIntent.JD_COLLABORATION,
            task_json={"user_request": user_text, "max_items": max_items},
            public_plan_summary=(
                "读取完整 Analysis，按 Requirement 重要度、Match 支持强度和简历位置相关性"
                "生成有限 Top-N 计划，并执行事实曝光去重、兼容 Requirement 合并、"
                "冲突显式化和整份简历字符预算分配。"
            ),
            conversation_window_json=[],
            fact_refs_json=[],
            evidence_refs_json=[],
            analysis_refs_json=analysis_refs,
            preference_refs_json=[],
            target_context_json={
                "material_version_id": str(analysis.target_material_version_id),
                "content_hash": target.content_hash if target else None,
            },
            prompt_version="copilot-global-plan-c4.2-v1",
            model_config_json={"planner": "deterministic_global_optimizer"},
            budget_json={
                "max_items": max_items,
                "character_budget_per_item": 180,
                "total_character_budget": min(700, max(180, max_items * 140)),
            },
            token_estimate=sum(len(requirement.statement) for _, requirement in rows),
            stop_reason="top_n_budget_reached",
        )
        session.add(package)
        session.flush()
        return package

    @staticmethod
    def _c4_item_context_package(
        session,
        run,
        step,
        plan,
        item,
        requirement,
        match,
        target,
        facts,
        evidence,
        profile_id,
    ):
        profile = session.get(Profile, profile_id)
        preferences = list(
            session.scalars(
                select(PreferenceRule)
                .where(
                    PreferenceRule.profile_id == profile_id,
                    PreferenceRule.enabled.is_(True),
                )
                .order_by(PreferenceRule.created_at)
            )
        )
        requirement_rows = session.execute(
            select(SuggestionPlanItemRequirement, Requirement)
            .join(
                Requirement,
                Requirement.id == SuggestionPlanItemRequirement.requirement_id,
            )
            .where(SuggestionPlanItemRequirement.suggestion_plan_item_id == item.id)
        ).all()
        preference_refs = [
            {"id": str(rule.id), "revision": rule.revision, "rule_text": rule.rule_text}
            for rule in preferences
        ]
        snapshot = {
            "run_id": str(run.id),
            "suggestion_plan_id": str(plan.id),
            "suggestion_plan_item_id": str(item.id),
            "target_text_hash": target.text_hash,
            "match_id": str(match.id),
            "requirements": [
                {
                    "id": str(row_requirement.id),
                    "revision": row_requirement.revision,
                    "match_id": str(link.match_id),
                }
                for link, row_requirement in requirement_rows
            ],
            "facts": facts,
            "evidence": evidence,
            "preferences": preference_refs,
            "corpus_revision": profile.corpus_revision if profile else 0,
            "preference_revision": profile.preference_revision if profile else 0,
        }
        package = ContextPackage(
            id=uuid4(),
            profile_id=profile_id,
            agent_run_id=run.id,
            agent_step_id=step.id,
            schema_version="context-package-c4.1-item-v1",
            package_hash=payload_hash(snapshot),
            intent=AgentIntent.JD_COLLABORATION,
            task_json={
                "suggestion_plan_id": str(plan.id),
                "suggestion_plan_item_id": str(item.id),
                "priority": item.priority,
            },
            public_plan_summary=(
                f"为全局计划第 {item.priority} 项生成独立候选文案并执行 Evidence Guard。"
            ),
            conversation_window_json=[],
            fact_refs_json=[
                {"id": fact["id"], "revision": fact["revision"]} for fact in facts
            ],
            evidence_refs_json=[
                {"id": source["id"], "text_hash": source["text_hash"]}
                for source in evidence
            ],
            analysis_refs_json=[
                {
                    "analysis_id": str(plan.analysis_id),
                    "match_id": str(match.id),
                    "requirement_id": str(requirement.id),
                }
            ],
            preference_refs_json=preference_refs,
            target_context_json={
                "material_version_id": str(plan.target_material_version_id),
                "evidence_id": str(target.id),
                "locator": target.locator_json,
                "text_hash": target.text_hash,
            },
            prompt_version="copilot-global-item-c4.1-v1",
            model_config_json={"provider": "moonshot", "mode": "c4_batch_item"},
            budget_json={
                "character_budget": item.character_budget,
                "max_facts": len(facts),
                "max_evidence": len(evidence),
            },
            token_estimate=sum(len(fact["statement"]) for fact in facts)
            + sum(len(source["text"]) for source in evidence)
            + sum(len(rule.rule_text) for rule in preferences),
            stop_reason="plan_item_sources_loaded",
        )
        session.add(package)
        session.flush()
        return package

    @staticmethod
    def _focus_suggestion(
        session, conversation, suggestion, *, context_package_id
    ):
        conversation.focus_type = ConversationFocusType.SUGGESTION
        conversation.focus_ref_id = suggestion.id
        conversation.focus_snapshot_json = {
            "suggestion_id": str(suggestion.id),
            "suggestion_revision": suggestion.revision,
            "analysis_id": str(suggestion.analysis_id),
            "match_id": str(suggestion.match_id),
            "requirement_id": str(suggestion.requirement_id),
            "target_material_version_id": str(suggestion.target_material_version_id),
            "target_locator": suggestion.target_locator_json or {},
            "target_text_hash": suggestion.target_text_hash,
            "preference_revision": suggestion.preference_revision,
            "context_package_id": str(context_package_id),
            "current_decision": suggestion.current_decision.value,
        }
        conversation.revision += 1
        conversation.updated_at = datetime.now(UTC)
        session.flush()

    @staticmethod
    def _start_step(session, run, key, step_type, summary, input_hash):
        step = AgentStep(id=uuid4(), profile_id=run.profile_id, agent_run_id=run.id, step_key=key, step_type=step_type, attempt_no=1, status=ExecutionStatus.RUNNING, input_hash=input_hash, input_revision_snapshot_json=run.input_revision_snapshot_json, plan_summary_json=summary, output_summary_json={}, started_at=datetime.now(UTC))
        session.add(step); session.flush(); append_event(session, profile_id=run.profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="step.started", payload={"step_id": str(step.id), "step_key": key}); return step

    @staticmethod
    def _finish_step(session, run, step, output):
        step.status=ExecutionStatus.SUCCEEDED; step.output_summary_json=output; step.completed_at=datetime.now(UTC); append_event(session, profile_id=run.profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="step.completed", payload={"step_id": str(step.id), "step_key": step.step_key})

    def _tool_failure(self, session, run, step, result, profile_id):
        step.status=ExecutionStatus.FAILED; step.error_code=result.error.code if result.error else "TOOL_FAILED"; step.completed_at=datetime.now(UTC)
        run.error_code = step.error_code
        message=result.error.message if result.error else "工具执行失败。"
        return self._respond_early(session, run, f"这次任务没有继续执行：{message}", profile_id)

    def _respond_early(self, session, run, message, profile_id):
        transition_run(session, run.id, AgentRunState.RESPONDING, changes={"current_step_key": "respond"}, profile_id=profile_id)
        respond_step = self._start_step(session, run, "respond", AgentStepType.RESPOND, {"purpose": "说明限制或请求补充定位信息"}, payload_hash(message))
        self._append_assistant_turn(session, run, message, {}, profile_id)
        self._finish_step(session, run, respond_step, {"status": "completed_with_limitation"})
        return transition_run(session, run.id, AgentRunState.COMPLETED, event_type="run.completed", changes={"current_step_key": None}, profile_id=profile_id)

    @staticmethod
    def _append_assistant_turn(session, run, text, sources, profile_id):
        session.execute(select(Conversation.id).where(Conversation.id == run.conversation_id).with_for_update()).scalar_one()
        sequence = session.execute(select(func.coalesce(func.max(ConversationTurn.sequence_no), 0)).where(ConversationTurn.conversation_id == run.conversation_id)).scalar_one() + 1
        turn = ConversationTurn(id=uuid4(), profile_id=profile_id, conversation_id=run.conversation_id, sequence_no=sequence, role=TurnRole.ASSISTANT, content_json=[{"type": "text", "text": text}], delivery_status=TurnDeliveryStatus.COMPLETED, agent_run_id=run.id, source_summary_json=sources)
        session.add(turn); session.flush(); append_event(session, profile_id=profile_id, conversation_id=run.conversation_id, agent_run_id=run.id, event_type="turn.completed", payload={"turn_id": str(turn.id), "sequence_no": sequence})

    @staticmethod
    def _turn_text(turn):
        return " ".join(block.get("text", "") for block in (turn.content_json if turn else []) if block.get("type") == "text").strip()
