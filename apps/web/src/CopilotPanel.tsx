import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Empty, Input, List, Modal, Select, Space, Spin, Tag, Typography, message } from 'antd'
import { DeleteOutlined, PlusOutlined, ReloadOutlined, SendOutlined } from '@ant-design/icons'

import { api } from './api'
import type { AgentRun, Analysis, Conversation, ConversationTurn, GuardClaim, MemoryProposal, ResumeVersionComparison, Suggestion, SuggestionPlanItem } from './types'

const TERMINAL_RUN_STATES = new Set(['completed', 'failed', 'cancelled'])
const QUIESCENT_RUN_STATES = new Set(['completed', 'failed', 'cancelled', 'awaiting_user'])
const GUARD_STATUS_TEXT = {
  pass: '全部主张有来源，可以展示',
  revise: '表达强于证据，需要降低强度',
  block: '存在无来源或冲突主张，禁止交付',
  stale: '依据已经变化，需要重新校验',
} as const
const VERDICT_TEXT = {
  entailed: '证据充分支持',
  partially_supported: '部分支持',
  unsupported: '证据不足',
  contradicted: '与证据冲突',
} as const
const REASON_TEXT: Record<string, string> = {
  CLAIM_SPAN_INVALID: '待校验主张不是候选文案中的连续原文',
  SOURCE_REF_INVALID: '引用了本次上下文之外的来源',
  SOURCE_REQUIRED: '事实主张没有绑定完整来源（普通 Fact 需原始 Evidence；用户确认的澄清 Fact 可独立作为声明来源）',
  UNSUPPORTED_NUMBER: '出现了原始材料中不存在的数字',
  BOUNDARY_VIOLATION: '超出了岗位 Match 允许的表达边界',
  GUARD_RESULT_MISSING: '校验模型没有返回这条主张的完整结果',
}

interface CopilotPanelProps {
  initialAnalysisId?: string
  initialMatchId?: string
  initialTargetEvidenceId?: string
  initialPrompt?: string
}

export function CopilotPanel({ initialAnalysisId, initialMatchId, initialTargetEvidenceId, initialPrompt }: CopilotPanelProps) {
  const queryClient = useQueryClient()
  const [selectedId, setSelectedId] = useState<string>()
  const [activeRunId, setActiveRunId] = useState<string>()
  const [draft, setDraft] = useState(initialPrompt ?? '')
  const [selectedAnalysisId, setSelectedAnalysisId] = useState<string | undefined>(initialAnalysisId)
  const [selectedMatchId, setSelectedMatchId] = useState<string | undefined>(initialMatchId)
  const [targetEvidenceId, setTargetEvidenceId] = useState<string | undefined>(initialTargetEvidenceId)
  const [editingSuggestion, setEditingSuggestion] = useState(false)
  const [editedSuggestionText, setEditedSuggestionText] = useState('')
  const [editingProposal, setEditingProposal] = useState<MemoryProposal>()
  const [editedProposalText, setEditedProposalText] = useState('')
  const [clarification, setClarification] = useState({ project: '', role: '', action: '', method: '', result: '' })
  const [compareLeftId, setCompareLeftId] = useState<string>()
  const [compareRightId, setCompareRightId] = useState<string>()
  const [comparison, setComparison] = useState<ResumeVersionComparison>()
  const analyses = useQuery({ queryKey: ['analyses'], queryFn: api.listAllAnalyses })
  const selectedAnalysis = analyses.data?.find((item) => item.id === selectedAnalysisId) ?? analyses.data?.[0]
  const analysisSuggestions = useQuery({ queryKey: ['analysis-suggestions', selectedAnalysis?.id], queryFn: () => api.listSuggestions(selectedAnalysis!.id), enabled: !!selectedAnalysis })
  const acceptedSuggestions = (analysisSuggestions.data ?? []).filter((item) => item.current_decision === 'accepted' || item.current_decision === 'edited_accepted')
  const conversations = useQuery({ queryKey: ['copilot-conversations'], queryFn: api.listConversations })
  const selected = conversations.data?.items.find((item) => item.id === selectedId) ?? conversations.data?.items[0]
  const turns = useQuery({ queryKey: ['copilot-turns', selected?.id], queryFn: () => api.listConversationTurns(selected!.id), enabled: !!selected })
  const proposals = useQuery({ queryKey: ['memory-proposals', selected?.id], queryFn: () => api.listMemoryProposals(selected!.id), enabled: !!selected })
  const suggestionPlans = useQuery({ queryKey: ['suggestion-plans', selected?.id], queryFn: () => api.listSuggestionPlans(selected!.id), enabled: !!selected })
  const resumeVersions = useQuery({ queryKey: ['resume-versions'], queryFn: api.listResumeVersions })
  const latestSuggestionPlan = suggestionPlans.data?.[0]
  const conversationFocusedSuggestionId = selected?.focus_type === 'suggestion' && typeof selected.focus_snapshot_json.suggestion_id === 'string'
    ? selected.focus_snapshot_json.suggestion_id
    : undefined
  const focusedSuggestionId = conversationFocusedSuggestionId ?? [...(turns.data?.items ?? [])].reverse().map((turn) => turn.source_summary_json.suggestion_id).find((value): value is string => typeof value === 'string')
  const suggestionHistory = useQuery({ queryKey: ['suggestion-history', focusedSuggestionId], queryFn: () => api.getSuggestionHistory(focusedSuggestionId!), enabled: !!focusedSuggestionId })
  const currentSuggestion = suggestionHistory.data?.filter((item) => item.guard_status === 'pass').at(-1)
  const isSuggestionFocused = (suggestionId: string | null) => Boolean(suggestionId && (suggestionId === focusedSuggestionId || suggestionHistory.data?.some((item) => item.id === suggestionId)))
  const latestRunId = [...(turns.data?.items ?? [])].reverse().find((turn) => turn.agent_run_id)?.agent_run_id
  const resolvedActiveRunId = activeRunId ?? latestRunId
  const activeRun = useQuery({
    queryKey: ['copilot-run', resolvedActiveRunId],
    queryFn: () => api.getCopilotRun(resolvedActiveRunId!),
    enabled: !!resolvedActiveRunId,
    refetchInterval: (query) => {
      const run = query.state.data as AgentRun | undefined
      return run && QUIESCENT_RUN_STATES.has(run.state) ? false : 1500
    },
  })
  const traceRefreshInterval = activeRun.data && QUIESCENT_RUN_STATES.has(activeRun.data.state) ? false : 1500
  const runSteps = useQuery({ queryKey: ['copilot-run-steps', resolvedActiveRunId], queryFn: () => api.listCopilotRunSteps(resolvedActiveRunId!), enabled: !!resolvedActiveRunId, refetchInterval: traceRefreshInterval })
  const contextPackages = useQuery({ queryKey: ['copilot-context', resolvedActiveRunId], queryFn: () => api.listCopilotContextPackages(resolvedActiveRunId!), enabled: !!resolvedActiveRunId, refetchInterval: traceRefreshInterval })
  const guardReports = useQuery({ queryKey: ['copilot-guard', resolvedActiveRunId], queryFn: () => api.listCopilotGuardReports(resolvedActiveRunId!), enabled: !!resolvedActiveRunId, refetchInterval: traceRefreshInterval })

  useEffect(() => {
    if (activeRun.data && QUIESCENT_RUN_STATES.has(activeRun.data.state)) {
      queryClient.invalidateQueries({ queryKey: ['copilot-turns', activeRun.data.conversation_id] })
      queryClient.invalidateQueries({ queryKey: ['copilot-run-steps', activeRun.data.id] })
      queryClient.invalidateQueries({ queryKey: ['copilot-context', activeRun.data.id] })
      queryClient.invalidateQueries({ queryKey: ['copilot-guard', activeRun.data.id] })
      queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] })
      queryClient.invalidateQueries({ queryKey: ['suggestion-history'] })
      queryClient.invalidateQueries({ queryKey: ['analysis-suggestions'] })
      queryClient.invalidateQueries({ queryKey: ['memory-proposals', activeRun.data.conversation_id] })
      queryClient.invalidateQueries({ queryKey: ['suggestion-plans', activeRun.data.conversation_id] })
      queryClient.invalidateQueries({ queryKey: ['analyses'] })
    }
  }, [activeRun.data, queryClient])

  const currentContext = () => ({
    analysis_id: currentSuggestion?.analysis_id ?? selectedAnalysis?.id,
    match_id: currentSuggestion?.match_id ?? selectedMatchId,
    target_evidence_id: (currentSuggestion?.target_locator_json?.evidence_id as string | undefined) ?? targetEvidenceId,
    suggestion_id: currentSuggestion?.id ?? conversationFocusedSuggestionId,
  })
  const createConversation = useMutation({
    mutationFn: () => api.createConversation(selectedAnalysis, currentContext()),
    onSuccess: async (conversation) => {
      setSelectedId(conversation.id)
      setActiveRunId(undefined)
      await queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] })
    },
    onError: (error: Error) => message.error(error.message),
  })
  const deleteConversation = useMutation({
    mutationFn: (conversation: Conversation) => api.deleteConversation(conversation.id, conversation.revision),
    onSuccess: async (_deleted, deletedConversation) => {
      const remaining = (conversations.data?.items ?? []).filter((item) => item.id !== deletedConversation.id)
      queryClient.setQueryData(['copilot-conversations'], {
        items: remaining,
        next_cursor: conversations.data?.next_cursor ?? null,
      })
      if (selected?.id === deletedConversation.id) {
        setSelectedId(remaining[0]?.id)
        setActiveRunId(undefined)
      }
      await queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] })
      message.success('对话已删除。')
    },
    onError: async (error: Error) => {
      await queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] })
      message.error(error.message)
    },
  })
  const sendTurn = useMutation({
    mutationFn: ({ conversationId, text }: { conversationId: string; text: string }) => api.createConversationTurn(conversationId, text, currentContext()),
    onSuccess: async (result) => {
      setDraft('')
      setActiveRunId(result.agent_run.id)
      queryClient.setQueryData(['copilot-run', result.agent_run.id], result.agent_run)
      await queryClient.invalidateQueries({ queryKey: ['copilot-turns', result.turn.conversation_id] })
    },
    onError: (error: Error) => message.error(error.message),
  })
  const retryRun = useMutation({
    mutationFn: api.retryCopilotRun,
    onSuccess: (run) => {
      setActiveRunId(run.id)
      message.info('已创建新的重试运行，原失败轨迹会继续保留。')
    },
    onError: (error: Error) => message.error(error.message),
  })
  const confirmProposal = useMutation({
    mutationFn: async (proposal: MemoryProposal) => {
      const grant = await api.issueConfirmationGrant(proposal.id, proposal.revision)
      return api.confirmMemoryProposal(proposal.id, proposal.revision, grant.confirmation_token)
    },
    onSuccess: (run) => { setActiveRunId(run.id); queryClient.setQueryData(['copilot-run', run.id], run); message.success('已提交一次性确认，正在局部重算。') },
    onError: (error: Error) => message.error(error.message),
  })
  const ignoreProposal = useMutation({
    mutationFn: (proposal: MemoryProposal) => api.ignoreMemoryProposal(proposal.id, proposal.revision),
    onSuccess: (run) => { setActiveRunId(run.id); queryClient.setQueryData(['copilot-run', run.id], run); void proposals.refetch() },
    onError: (error: Error) => message.error(error.message),
  })
  const cancelProposal = useMutation({
    mutationFn: (proposal: MemoryProposal) => api.cancelMemoryProposal(proposal.id, proposal.revision),
    onSuccess: (run) => { setActiveRunId(run.id); queryClient.setQueryData(['copilot-run', run.id], run); void proposals.refetch() },
    onError: (error: Error) => message.error(error.message),
  })
  const saveProposal = useMutation({
    mutationFn: (proposal: MemoryProposal) => api.editMemoryProposal(proposal.id, proposal.revision, { ...proposal.payload_json, [proposal.proposal_type === 'career_fact' ? 'statement' : 'rule_text']: editedProposalText }),
    onSuccess: () => { setEditingProposal(undefined); void proposals.refetch(); message.success('提案已更新，旧确认授权已撤销。') },
    onError: (error: Error) => message.error(error.message),
  })
  const decidePlanItem = useMutation({
    mutationFn: ({ item, action }: { item: SuggestionPlanItem; action: 'accepted' | 'ignored' | 'disliked' | 'regenerate' | 'resolve_conflict' }) => api.decideSuggestionPlanItem(item.id, { action, expected_revision: item.decision_revision }),
    onSuccess: async (_plan, variables) => {
      await suggestionPlans.refetch()
      await queryClient.invalidateQueries({ queryKey: ['analysis-suggestions'] })
      message.success(variables.action === 'regenerate' ? '已标记为待重新生成，请点击“生成待处理建议”。' : '计划项决策已记录。')
    },
    onError: (error: Error) => message.error(error.message),
  })
  const focusPlanSuggestion = useMutation({
    mutationFn: async (item: SuggestionPlanItem) => {
      if (!selected || !item.suggestion_id) throw new Error('该计划项还没有可调整的建议。')
      const suggestion = await api.getSuggestion(item.suggestion_id)
      return api.focusConversationSuggestion(selected.id, selected.revision, suggestion)
    },
    onSuccess: async (conversation) => {
      setSelectedId(conversation.id)
      await queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] })
      message.success('已选中这条建议，可以继续使用“更短”“更保守”等命令。')
    },
    onError: async (error: Error) => {
      await queryClient.invalidateQueries({ queryKey: ['copilot-conversations'] })
      message.error(error.message)
    },
  })
  const revisePriorities = useMutation({
    mutationFn: ({ planId, ids }: { planId: string; ids: string[] }) => api.reviseSuggestionPlanPriorities(planId, ids),
    onSuccess: async () => { await suggestionPlans.refetch(); message.success('已创建新的计划修订，旧计划仍保留用于审计。') },
    onError: (error: Error) => message.error(error.message),
  })
  const compareVersions = useMutation({
    mutationFn: () => api.compareResumeVersions({
      left_material_version_id: compareLeftId!,
      right_material_version_id: compareRightId!,
      analysis_id: selectedAnalysis && [compareLeftId, compareRightId].includes(selectedAnalysis.target_material_version_id) ? selectedAnalysis.id : undefined,
    }),
    onSuccess: setComparison,
    onError: (error: Error) => message.error(error.message),
  })

  const sendText = async (rawText: string) => {
    const text = rawText.trim()
    if (!text) return
    let conversationId = selected?.id
    if (!conversationId) {
      const created = await createConversation.mutateAsync()
      conversationId = created.id
    }
    sendTurn.mutate({ conversationId, text })
  }
  const send = async () => sendText(draft)
  const submitClarification = async () => {
    const text = `项目/场景：${clarification.project}\n我的角色：${clarification.role}\n具体行动：${clarification.action}\n方法/技术：${clarification.method || '未补充'}\n真实结果：${clarification.result}`
    await sendText(text)
    setClarification({ project: '', role: '', action: '', method: '', result: '' })
  }
  const submitEditedSuggestion = async () => {
    const text = editedSuggestionText.trim()
    if (!text) return
    setEditingSuggestion(false)
    await sendText(`修改当前建议为以下表达，只保留已有证据支持的内容：\n${text}`)
  }
  const handleAnalysisChange = (analysisId: string) => {
    setSelectedAnalysisId(analysisId)
    setSelectedMatchId(undefined)
    setTargetEvidenceId(undefined)
  }
  const handleMatchChange = (matchId: string) => {
    setSelectedMatchId(matchId)
    const match = selectedAnalysis?.matches.find((item) => item.id === matchId)
    setTargetEvidenceId(match?.target_evidence_id ?? undefined)
  }
  const movePlanItem = (itemId: string, direction: -1 | 1) => {
    if (!latestSuggestionPlan) return
    const ids = latestSuggestionPlan.items.map((item) => item.id)
    const from = ids.indexOf(itemId)
    const to = from + direction
    if (from < 0 || to < 0 || to >= ids.length) return
    ;[ids[from], ids[to]] = [ids[to], ids[from]]
    revisePriorities.mutate({ planId: latestSuggestionPlan.id, ids })
  }
  const failedRetryable = runSteps.data?.some((step) => step.tool_calls.some((call) => call.status === 'failed' && call.retryable))
  const latestGuard = guardReports.data?.at(-1)
  const isRunBusy = sendTurn.isPending || (!!activeRun.data && !QUIESCENT_RUN_STATES.has(activeRun.data.state))
  const isSuggestionStale = (currentSuggestion?.stale_reasons?.length ?? 0) > 0
  const confirmDeleteConversation = (conversation: Conversation) => Modal.confirm({
    title: '删除这条对话？',
    content: '删除后将从对话列表中移除，相关运行轨迹也不再从界面进入。',
    okText: '删除',
    okButtonProps: { danger: true },
    cancelText: '取消',
    onOk: () => deleteConversation.mutateAsync(conversation),
  })

  return <section className="copilot-grid">
    <Card title="Copilot 对话" extra={<Button type="text" icon={<PlusOutlined />} loading={createConversation.isPending} onClick={() => createConversation.mutate()}>新对话</Button>}>
      <List dataSource={conversations.data?.items} loading={conversations.isLoading} locale={{ emptyText: '还没有对话' }} renderItem={(item: Conversation) => <List.Item className={item.id === selected?.id ? 'active' : ''} onClick={() => { setSelectedId(item.id); setActiveRunId(undefined) }} actions={[<Button key="delete" type="text" danger aria-label={`删除对话 ${item.title}`} icon={<DeleteOutlined />} loading={deleteConversation.isPending && deleteConversation.variables?.id === item.id} onClick={(event) => { event.stopPropagation(); confirmDeleteConversation(item) }} />]}><Space direction="vertical" size={2}><b>{item.title}</b><Typography.Text type="secondary">{item.focus_type === 'none' ? '自由对话' : item.focus_type}</Typography.Text></Space></List.Item>} />
    </Card>
    <Card className="copilot-chat" title={selected?.title ?? 'Career Copilot'}>
      <div className="copilot-context-bar">
        <Typography.Text className="copilot-context-label" type="secondary">岗位匹配上下文</Typography.Text>
        <Select className="copilot-context-analysis" value={selectedAnalysis?.id} onChange={handleAnalysisChange} placeholder="先在岗位分析中完成一次匹配" options={(analyses.data ?? []).map((item: Analysis) => ({ value: item.id, label: `${item.job_display_name ?? '未命名岗位'} · ${item.target_material_name ?? '未命名简历'} · ${new Date(item.created_at).toLocaleString()} · ${item.matches.length} 条 Match` }))} />
        <Select className="copilot-context-match" allowClear value={selectedMatchId} onChange={(value) => { if (value) handleMatchChange(value); else { setSelectedMatchId(undefined); setTargetEvidenceId(undefined) } }} placeholder="可选：绑定一条 Match" options={(selectedAnalysis?.matches ?? []).map((item) => ({ value: item.id, label: `${item.conclusion} · ${item.requirement_statement.slice(0, 42)}` }))} />
        {selectedMatchId && <Tag color="purple">已绑定 Match</Tag>}
        {targetEvidenceId && <Tag color="blue">已提供目标位置候选</Tag>}
      </div>
      <div className="copilot-workspace-scroll">
      <div className="copilot-transcript">
        {turns.isLoading ? <Spin /> : turns.data?.items.length
          ? turns.data.items.map((turn: ConversationTurn) => <div className={`copilot-message ${turn.role}`} key={turn.id} onClick={() => turn.agent_run_id && setActiveRunId(turn.agent_run_id)}><Typography.Text type="secondary">{turn.role === 'user' ? '你' : 'Career Copilot'}</Typography.Text>{turn.content_json.map((block, index) => block.type === 'text' && <p key={index}>{block.text}</p>)}{turn.role === 'assistant' && Array.isArray(turn.source_summary_json.evidence_ids) && <Space wrap><Tag color="green">Fact {(turn.source_summary_json.fact_ids as string[] | undefined)?.length ?? 0}</Tag><Tag color="blue">Evidence {(turn.source_summary_json.evidence_ids as string[]).length}</Tag></Space>}{turn.role === 'assistant' && Array.isArray(turn.source_summary_json.evidence_sources) && <details className="copilot-sources"><summary>查看引用来源</summary>{Array.isArray(turn.source_summary_json.fact_sources) && (turn.source_summary_json.fact_sources as Array<{ id: string; text: string }>).map((source) => <Card size="small" key={source.id}><Tag color="green">CareerFact</Tag><p>{source.text}</p></Card>)}{(turn.source_summary_json.evidence_sources as Array<{ id: string; text: string }>).map((source) => <Card size="small" key={source.id}><Tag color="blue">Evidence</Tag><p>{source.text}</p></Card>)}</details>}</div>)
          : <Empty description="从一条具体的简历修改问题开始吧" />}
      </div>
      {latestSuggestionPlan && <Card size="small" className="copilot-step" title={<Space wrap><span>整份简历修改计划</span><Tag color="purple">Top {latestSuggestionPlan.items.length}</Tag><Tag color={latestSuggestionPlan.stale_reasons.length ? 'red' : 'green'}>{latestSuggestionPlan.stale_reasons.length ? '已失效' : '可执行'}</Tag>{latestSuggestionPlan.supersedes_plan_id && <Tag>修订计划</Tag>}</Space>} extra={(latestSuggestionPlan.items.some((item) => item.status === 'pending' || item.status === 'failed')) && <Button size="small" type="primary" loading={sendTurn.isPending} disabled={isRunBusy || latestSuggestionPlan.stale_reasons.length > 0} onClick={() => void sendText(`执行整份简历计划 ${latestSuggestionPlan.id}`)}>生成待处理建议</Button>}>
        <Space wrap><Tag color="cyan">总预算 {String(latestSuggestionPlan.budget_json.allocated_character_budget ?? '-')} 字</Tag><Tag>事实单点曝光</Tag><Tag>弱证据不聚合</Tag></Space>
        {latestSuggestionPlan.items.filter((item) => item.guard_status === 'pass').length > 1 && <Typography.Paragraph type="secondary" style={{ marginTop: 10 }}>批量结果包含多条建议。请先点击某一项的“调整此项”，再使用“更短”“更保守”或“解释原因”等后续命令。</Typography.Paragraph>}
        {(latestSuggestionPlan.items ?? []).map((item, index) => <Card size="small" key={item.id} style={{ marginTop: 8 }} title={<Space wrap><Tag color="blue">优先级 {item.priority}</Tag><Tag color={item.status === 'succeeded' ? 'green' : item.status === 'failed' ? 'red' : 'gold'}>{item.status}</Tag>{item.guard_status && <Tag color={item.guard_status === 'pass' ? 'green' : 'red'}>Guard {item.guard_status}</Tag>}<Tag>{item.character_budget ?? '-'} 字预算</Tag>{item.requirements.length > 1 && <Tag color="purple">合并覆盖 {item.requirements.length}</Tag>}{item.conflict_status === 'needs_user_choice' && <Tag color="red">冲突待选择</Tag>}{item.current_decision !== 'pending' && <Tag color="green">{item.current_decision}</Tag>}</Space>} extra={<Space><Button size="small" disabled={index === 0 || revisePriorities.isPending} onClick={() => movePlanItem(item.id, -1)}>上移</Button><Button size="small" disabled={index === latestSuggestionPlan.items.length - 1 || revisePriorities.isPending} onClick={() => movePlanItem(item.id, 1)}>下移</Button></Space>}>
          <Typography.Paragraph type="secondary">目标位置：{item.target_text}</Typography.Paragraph>
          {item.conflict_status === 'needs_user_choice' && <Typography.Paragraph type="danger">该项与 {item.source_refs_json.filter((ref) => ref.type === 'conflicting_match').length} 条候选 Match 的表达边界不兼容。系统不会替你静默取舍；确认保留本项后才会生成。</Typography.Paragraph>}
          <Typography.Text strong>覆盖 Requirement</Typography.Text>
          {item.requirements.map((requirement) => <Typography.Paragraph key={requirement.id} style={{ marginBottom: 4 }}><Tag color={requirement.importance === 'critical' ? 'red' : 'blue'}>{requirement.importance}</Tag>{requirement.statement}</Typography.Paragraph>)}
          {item.suggestion_text && <><Typography.Text strong>候选文案</Typography.Text><Typography.Paragraph>{item.suggestion_text}</Typography.Paragraph></>}
          {item.suggestion_rationale && <Typography.Paragraph type="secondary">理由：{item.suggestion_rationale}</Typography.Paragraph>}
          {item.error_code && <Typography.Text type="danger">{item.error_code}</Typography.Text>}
          <div style={{ marginTop: 10 }}><Space wrap>
            <Button size="small" type={isSuggestionFocused(item.suggestion_id) ? 'primary' : 'default'} disabled={!item.suggestion_id || item.guard_status !== 'pass' || focusPlanSuggestion.isPending} onClick={() => focusPlanSuggestion.mutate(item)}>{isSuggestionFocused(item.suggestion_id) ? '正在调整此项' : '调整此项'}</Button>
            {item.conflict_status === 'needs_user_choice' && <Button size="small" type="primary" loading={decidePlanItem.isPending} onClick={() => decidePlanItem.mutate({ item, action: 'resolve_conflict' })}>保留此项并解除冲突</Button>}
            <Button size="small" type="primary" disabled={item.guard_status !== 'pass' || item.current_decision !== 'pending'} loading={decidePlanItem.isPending} onClick={() => decidePlanItem.mutate({ item, action: 'accepted' })}>接受</Button>
            <Button size="small" disabled={item.current_decision !== 'pending'} loading={decidePlanItem.isPending} onClick={() => decidePlanItem.mutate({ item, action: 'ignored' })}>忽略</Button>
            <Button size="small" danger disabled={item.current_decision !== 'pending'} loading={decidePlanItem.isPending} onClick={() => decidePlanItem.mutate({ item, action: 'disliked' })}>不采用</Button>
            <Button size="small" disabled={item.conflict_status === 'needs_user_choice'} loading={decidePlanItem.isPending} onClick={() => decidePlanItem.mutate({ item, action: 'regenerate' })}>局部重生成</Button>
          </Space></div>
        </Card>)}
        <Typography.Paragraph type="secondary" style={{ marginTop: 10, marginBottom: 0 }}>C4.2 已执行跨 Requirement 合并、事实去重、冲突显式化和总篇幅预算；调整优先级会创建新计划，不覆盖旧计划。</Typography.Paragraph>
      </Card>}
      {acceptedSuggestions.length > 0 && <Card size="small" className="copilot-step accepted-results" title={<Space><span>已采纳结果</span><Tag color="green">{acceptedSuggestions.length} 条</Tag></Space>}>
        <Typography.Paragraph type="secondary">这里汇总当前岗位分析下已经确认采用的最终文案。采纳不会静默覆盖原始简历文件。</Typography.Paragraph>
        {acceptedSuggestions.map((item) => <Card size="small" key={item.id} className="accepted-result-item">
          <Space wrap><Tag color="green">已接受</Tag><Tag>第 {item.revision} 版</Tag>{item.guard_status && <Tag color="green">Guard {item.guard_status}</Tag>}</Space>
          {item.original_text && <Typography.Paragraph delete type="secondary" className="accepted-original">{item.original_text}</Typography.Paragraph>}
          <Typography.Paragraph copyable className="accepted-final">{item.proposed_text}</Typography.Paragraph>
          {item.change_summary && <Typography.Text type="secondary">{item.change_summary}</Typography.Text>}
        </Card>)}
      </Card>}
      <Card size="small" title="简历版本比较" className="copilot-step">
        <Typography.Paragraph type="secondary">左右版本分别构建独立、不可变的证据上下文，不把一个版本的内容混入另一个版本。</Typography.Paragraph>
        <Space wrap>
          <Select style={{ minWidth: 220 }} value={compareLeftId} onChange={(value) => { setCompareLeftId(value); const materialId = resumeVersions.data?.find((item) => item.id === value)?.material_id; if (compareRightId && resumeVersions.data?.find((item) => item.id === compareRightId)?.material_id !== materialId) setCompareRightId(undefined) }} placeholder="选择旧版本" options={(resumeVersions.data ?? []).map((item) => ({ value: item.id, label: `${item.display_name} · v${item.version_no}${item.is_active ? '（当前）' : ''}` }))} />
          <Select style={{ minWidth: 220 }} value={compareRightId} onChange={setCompareRightId} placeholder="选择新版本" options={(resumeVersions.data ?? []).filter((item) => !compareLeftId || item.material_id === resumeVersions.data?.find((candidate) => candidate.id === compareLeftId)?.material_id).map((item) => ({ value: item.id, label: `${item.display_name} · v${item.version_no}${item.is_active ? '（当前）' : ''}` }))} />
          <Button type="primary" loading={compareVersions.isPending} disabled={!compareLeftId || !compareRightId || compareLeftId === compareRightId} onClick={() => compareVersions.mutate()}>比较</Button>
        </Space>
        {comparison && <div style={{ marginTop: 12 }}>
          <Space wrap><Tag color="green">新增 {comparison.result_json.added.length}</Tag><Tag color="red">删除 {comparison.result_json.removed.length}</Tag><Tag>未变 {comparison.result_json.unchanged_count}</Tag><Tag color={comparison.result_json.character_delta > 0 ? 'blue' : 'orange'}>字符变化 {comparison.result_json.character_delta > 0 ? '+' : ''}{comparison.result_json.character_delta}</Tag></Space>
          {comparison.result_json.added.length > 0 && <details className="copilot-sources"><summary>新增内容</summary>{comparison.result_json.added.map((text, index) => <Typography.Paragraph key={index}>{text}</Typography.Paragraph>)}</details>}
          {comparison.result_json.removed.length > 0 && <details className="copilot-sources"><summary>删除内容</summary>{comparison.result_json.removed.map((text, index) => <Typography.Paragraph delete type="secondary" key={index}>{text}</Typography.Paragraph>)}</details>}
        </div>}
      </Card>
      {activeRun.data?.state === 'awaiting_user' && activeRun.data.waiting_reason?.startsWith('career_fact_details') && <Card size="small" title="补充真实经历" className="copilot-step">
        <Typography.Paragraph type="secondary">这些内容只用于生成待确认提案，不会在提交表单后直接写入职业档案。</Typography.Paragraph>
        <Space direction="vertical" style={{ width: '100%' }}>
          <Input placeholder="项目或场景（必填）" value={clarification.project} onChange={(event) => setClarification({ ...clarification, project: event.target.value })} />
          <Input placeholder="你的角色（必填）" value={clarification.role} onChange={(event) => setClarification({ ...clarification, role: event.target.value })} />
          <Input.TextArea placeholder="具体行动（必填）" value={clarification.action} onChange={(event) => setClarification({ ...clarification, action: event.target.value })} />
          <Input placeholder="方法或技术（可选）" value={clarification.method} onChange={(event) => setClarification({ ...clarification, method: event.target.value })} />
          <Input placeholder="真实结果；无量化数据可明确说明（必填）" value={clarification.result} onChange={(event) => setClarification({ ...clarification, result: event.target.value })} />
          <Button type="primary" loading={sendTurn.isPending} disabled={!clarification.project.trim() || !clarification.role.trim() || !clarification.action.trim() || !clarification.result.trim()} onClick={() => void submitClarification()}>生成待确认提案</Button>
        </Space>
      </Card>}
      {(proposals.data ?? []).map((proposal) => <Card size="small" key={proposal.id} className="copilot-step" title={<Space><span>{proposal.proposal_type === 'career_fact' ? '职业事实提案' : '偏好规则提案'}</span><Tag color={proposal.status === 'pending_confirmation' ? 'gold' : proposal.status.includes('confirmed') ? 'green' : 'default'}>{proposal.status}</Tag><Tag>revision {proposal.revision}</Tag></Space>}>
        <Space wrap><Tag color="blue">来源：{proposal.proposal_type === 'career_fact' ? '用户澄清' : '用户明确偏好'}</Tag><Tag>影响：{proposal.proposal_type === 'career_fact' ? '当前 Match 与建议' : '后续简历建议'}</Tag></Space>
        <Typography.Paragraph>{String(proposal.payload_json[proposal.proposal_type === 'career_fact' ? 'statement' : 'rule_text'] ?? '')}</Typography.Paragraph>
        <Typography.Paragraph type="secondary">提案理由：{proposal.rationale}</Typography.Paragraph>
        {proposal.expires_at && proposal.status === 'pending_confirmation' && <Typography.Text type="secondary">确认期限：{new Date(proposal.expires_at).toLocaleString()}</Typography.Text>}
        {proposal.result_object_id && <Typography.Paragraph type="secondary" copyable>已写入 {proposal.result_object_type}：{proposal.result_object_id}</Typography.Paragraph>}
        {proposal.status === 'pending_confirmation' && <Space wrap style={{ marginTop: 12 }}>
          <Button size="small" disabled={confirmProposal.isPending || ignoreProposal.isPending} onClick={() => { setEditingProposal(proposal); setEditedProposalText(String(proposal.payload_json[proposal.proposal_type === 'career_fact' ? 'statement' : 'rule_text'] ?? '')) }}>编辑提案</Button>
          <Button size="small" type="primary" loading={confirmProposal.isPending} onClick={() => confirmProposal.mutate(proposal)}>确认并写入</Button>
          <Button size="small" disabled={confirmProposal.isPending} onClick={() => ignoreProposal.mutate(proposal)}>忽略</Button>
          <Button size="small" danger disabled={confirmProposal.isPending} onClick={() => cancelProposal.mutate(proposal)}>取消提案</Button>
        </Space>}
      </Card>)}
      {currentSuggestion && <Card size="small" title={<Space wrap><span>当前建议</span><Tag color="purple">第 {currentSuggestion.revision} 版</Tag><Tag color={currentSuggestion.guard_status === 'pass' ? 'green' : 'red'}>{currentSuggestion.guard_status ?? '待校验'}</Tag>{currentSuggestion.current_decision !== 'pending' && <Tag color={currentSuggestion.current_decision.includes('accepted') ? 'green' : 'default'}>{currentSuggestion.current_decision.includes('accepted') ? '已接受' : currentSuggestion.current_decision}</Tag>}</Space>} className={`copilot-step ${currentSuggestion.current_decision.includes('accepted') ? 'accepted-current' : ''}`}>
        {currentSuggestion.current_decision.includes('accepted') ? <div className="accepted-final-box"><Typography.Text type="secondary">最终采纳文案</Typography.Text><Typography.Paragraph copyable>{currentSuggestion.proposed_text}</Typography.Paragraph></div> : <Typography.Paragraph>{currentSuggestion.proposed_text}</Typography.Paragraph>}
        {currentSuggestion.change_summary && <Typography.Paragraph type="secondary">{currentSuggestion.change_summary}</Typography.Paragraph>}
        {isSuggestionStale && <Typography.Paragraph type="danger">目标文本、来源或偏好已变化，该版本不能继续调整或接受。</Typography.Paragraph>}
        <Space wrap>
          <Button size="small" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('再短一点')}>更短</Button>
          <Button size="small" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('语气更保守一点')}>更保守</Button>
          <Button size="small" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('更突出 Agent 设计')}>突出 Agent 设计</Button>
          <Button size="small" disabled={isRunBusy} onClick={() => void sendText('为什么这么改？')}>解释原因</Button>
          <Button size="small" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('换一条证据')}>换证据</Button>
          <Button size="small" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => { setEditedSuggestionText(currentSuggestion.proposed_text); setEditingSuggestion(true) }}>编辑并校验</Button>
          <Button size="small" type="primary" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('接受当前建议')}>接受</Button>
          <Button size="small" disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('忽略当前建议')}>忽略</Button>
          <Button size="small" danger disabled={isRunBusy || isSuggestionStale || currentSuggestion.current_decision !== 'pending'} onClick={() => void sendText('否决当前建议')}>否决</Button>
          {isSuggestionStale && <Button size="small" type="primary" disabled={isRunBusy} onClick={() => void sendText('请针对当前简历位置重新生成修改建议')}>重新生成</Button>}
        </Space>
        {(suggestionHistory.data?.length ?? 0) > 1 && <details className="copilot-sources"><summary>查看 {suggestionHistory.data!.length} 个历史版本与差异</summary>{suggestionHistory.data!.map((item: Suggestion, index) => <Card size="small" key={item.id} style={{ marginTop: 8 }}><Space><Tag>第 {item.revision} 版</Tag>{item.guard_status && <Tag color={item.guard_status === 'pass' ? 'green' : 'red'}>{item.guard_status}</Tag>}<Typography.Text type="secondary">{new Date(item.created_at).toLocaleString()}</Typography.Text></Space>{index > 0 && <Typography.Paragraph delete type="secondary">{suggestionHistory.data![index - 1].proposed_text}</Typography.Paragraph>}<Typography.Paragraph>{item.proposed_text}</Typography.Paragraph>{item.change_summary && <Typography.Text type="secondary">{item.change_summary}</Typography.Text>}</Card>)}</details>}
      </Card>}
      <Modal open={editingSuggestion} title="编辑建议并重新校验" okText="生成新版本" cancelText="取消" onCancel={() => setEditingSuggestion(false)} onOk={() => void submitEditedSuggestion()} confirmLoading={sendTurn.isPending} okButtonProps={{ disabled: !editedSuggestionText.trim() }}>
        <Typography.Paragraph type="secondary">编辑稿会作为调整要求生成新 revision，并重新执行 Evidence Guard。校验通过后再点击“接受”。</Typography.Paragraph>
        <Input.TextArea value={editedSuggestionText} onChange={(event) => setEditedSuggestionText(event.target.value)} rows={6} />
      </Modal>
      <Modal open={!!editingProposal} title="编辑记忆提案" okText="保存新 revision" cancelText="取消" onCancel={() => setEditingProposal(undefined)} onOk={() => editingProposal && saveProposal.mutate(editingProposal)} confirmLoading={saveProposal.isPending} okButtonProps={{ disabled: !editedProposalText.trim() }}>
        <Typography.Paragraph type="secondary">保存后旧的一次性确认授权会立即撤销，确认时会基于新内容重新签发。</Typography.Paragraph>
        <Input.TextArea value={editedProposalText} onChange={(event) => setEditedProposalText(event.target.value)} rows={7} />
      </Modal>
      </div>
      <div className="copilot-composer"><Input.TextArea disabled={isRunBusy} value={draft} onChange={(event) => setDraft(event.target.value)} autoSize={{ minRows: 2, maxRows: 6 }} placeholder={activeRun.data?.state === 'awaiting_user' ? '可以直接输入补充信息，也可以使用上方结构化表单。' : '例如：针对当前 JD，这个项目的第二条应该怎么改？'} onPressEnter={(event) => { if (!event.shiftKey) { event.preventDefault(); void send() } }} /><Button type="primary" icon={<SendOutlined />} disabled={isRunBusy || !draft.trim()} loading={sendTurn.isPending || createConversation.isPending} onClick={() => void send()}>发送</Button></div>
    </Card>
    <Card title="运行轨迹">
      {activeRun.data
        ? <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <div><Typography.Text type="secondary">AgentRun</Typography.Text><Typography.Paragraph copyable>{activeRun.data.id}</Typography.Paragraph></div>
            <div><Typography.Text type="secondary">当前状态</Typography.Text><br /><Tag color={activeRun.data.state === 'failed' ? 'red' : activeRun.data.state === 'completed' ? 'green' : 'blue'}>{activeRun.data.state}</Tag>{activeRun.data.retry_of_run_id && <Tag color="purple">重试运行</Tag>}</div>
            {activeRun.data.intent && <div><Typography.Text type="secondary">识别意图</Typography.Text><p>{activeRun.data.intent}</p></div>}
            {activeRun.data.current_step_key && <div><Typography.Text type="secondary">当前步骤</Typography.Text><p>{activeRun.data.current_step_key}</p></div>}
            {!!runSteps.data?.length && <div><Typography.Text type="secondary">公开步骤</Typography.Text>{runSteps.data.map((step) => <Card size="small" key={step.id} className="copilot-step"><Tag color={step.status === 'failed' ? 'red' : undefined}>{step.status}</Tag><b>{step.plan_summary_json.purpose ?? step.step_key}</b>{step.tool_calls.map((call) => <div key={call.id}><p>{call.tool_name} · {call.status}{call.latency_ms != null ? ` · ${call.latency_ms}ms` : ''}</p>{call.status === 'failed' && <Typography.Paragraph type="danger">{call.error_code ?? 'TOOL_FAILED'}{call.error_message ? `：${call.error_message}` : ''}</Typography.Paragraph>}</div>)}</Card>)}</div>}
            {!!contextPackages.data?.length && <div><Typography.Text type="secondary">Context Package</Typography.Text><Card size="small" className="copilot-step"><p>{contextPackages.data.at(-1)?.public_plan_summary}</p><Tag>Fact {contextPackages.data.at(-1)?.fact_refs_json.length}</Tag><Tag>Evidence {contextPackages.data.at(-1)?.evidence_refs_json.length}</Tag><Tag>Preference {contextPackages.data.at(-1)?.preference_refs_json.length}</Tag><Tag>{contextPackages.data.at(-1)?.stop_reason}</Tag></Card></div>}
            {latestGuard && <div><Typography.Text type="secondary">Evidence Guard</Typography.Text><Card size="small" className="copilot-step"><Tag color={latestGuard.overall_status === 'pass' ? 'green' : latestGuard.overall_status === 'revise' ? 'gold' : 'red'}>{latestGuard.overall_status}</Tag><span>{GUARD_STATUS_TEXT[latestGuard.overall_status]}</span>{latestGuard.rewrite_attempt > 0 && <p><Tag color="purple">已自动安全修正 {latestGuard.rewrite_attempt} 次</Tag></p>}{latestGuard.claims.map((claim: GuardClaim) => <Card size="small" key={claim.id} style={{ marginTop: 8 }}><Tag color={claim.verdict === 'entailed' ? 'green' : claim.verdict === 'partially_supported' ? 'gold' : 'red'}>{VERDICT_TEXT[claim.verdict]}</Tag>{claim.reason_code && <Tag>{claim.reason_code}</Tag>}{claim.claim_text && <Typography.Paragraph>“{claim.claim_text}”</Typography.Paragraph>}{claim.reason_code && REASON_TEXT[claim.reason_code] && <Typography.Paragraph type="secondary">原因：{REASON_TEXT[claim.reason_code]}</Typography.Paragraph>}{claim.safe_rewrite_constraint && <Typography.Paragraph type="secondary">安全改写：{claim.safe_rewrite_constraint}</Typography.Paragraph>}<Typography.Text type="secondary">来源 {claim.sources.length} 条</Typography.Text></Card>)}</Card></div>}
            {activeRun.data.error_code && <Typography.Text type="danger">{activeRun.data.error_code}</Typography.Text>}
            {failedRetryable && TERMINAL_RUN_STATES.has(activeRun.data.state) && <Button icon={<ReloadOutlined />} loading={retryRun.isPending} onClick={() => retryRun.mutate(activeRun.data!.id)}>重试本次任务</Button>}
            {!TERMINAL_RUN_STATES.has(activeRun.data.state) && <Button danger onClick={() => api.cancelCopilotRun(activeRun.data!.id).then(() => activeRun.refetch())}>取消任务</Button>}
          </Space>
        : <Empty description="发送消息后，这里会展示公开的 Agent 运行状态、步骤、工具与来源摘要。" />}
    </Card>
  </section>
}
