import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Empty, Input, Modal, Space, Tag, Typography, message } from 'antd'

import { api } from './api'
import type { Match, Suggestion, SuggestionType } from './types'

const labels: Record<SuggestionType, string> = { rewrite_project: '生成项目改写建议', skill_positioning: '生成技能表达建议', gap_action: '生成补强建议' }

export function SuggestionPanel({ analysisId, match }: { analysisId: string; match: Match }) {
  const queryClient = useQueryClient()
  const [editing, setEditing] = useState<Suggestion>()
  const [finalText, setFinalText] = useState('')
  const suggestions = useQuery({ queryKey: ['suggestions', analysisId], queryFn: () => api.listSuggestions(analysisId) })
  const items = (suggestions.data ?? []).filter((item) => item.match_id === match.id)
  const supported = match.conclusion === 'fully_supported' || match.conclusion === 'partially_supported'
  const suggestionType: SuggestionType = supported ? 'rewrite_project' : 'gap_action'
  const generate = useMutation({
    mutationFn: () => api.generateSuggestion(match.id, suggestionType),
    onSuccess: async () => { await queryClient.invalidateQueries({ queryKey: ['suggestions', analysisId] }); message.success('建议已生成') },
    onError: (error: Error) => message.error(error.message),
  })
  const feedback = useMutation({
    mutationFn: ({ suggestion, action, text }: { suggestion: Suggestion; action: 'accepted' | 'edited_accepted' | 'ignored' | 'disliked'; text?: string }) => api.feedbackSuggestion(suggestion.id, { action, final_text: text }),
    onSuccess: async () => { setEditing(undefined); await queryClient.invalidateQueries({ queryKey: ['suggestions', analysisId] }) },
    onError: (error: Error) => message.error(error.message),
  })
  return <Space direction="vertical" style={{ width: '100%' }}>
    <Button type="primary" loading={generate.isPending} onClick={() => generate.mutate()}>{labels[suggestionType]}</Button>
    {items.length ? items.map((item) => <Card size="small" key={item.id} title={<Tag color={item.current_decision === 'pending' ? 'blue' : 'green'}>{item.current_decision}</Tag>}>
      <Typography.Paragraph><b>建议：</b>{item.proposed_text}</Typography.Paragraph><Typography.Text type="secondary">{item.rationale}</Typography.Text>
      <Space wrap style={{ marginTop: 10 }}><Button size="small" type="primary" disabled={item.current_decision !== 'pending'} onClick={() => feedback.mutate({ suggestion: item, action: 'accepted' })}>采纳</Button><Button size="small" disabled={item.current_decision !== 'pending'} onClick={() => { setFinalText(item.proposed_text); setEditing(item) }}>编辑后采纳</Button><Button size="small" disabled={item.current_decision !== 'pending'} onClick={() => feedback.mutate({ suggestion: item, action: 'ignored' })}>忽略</Button><Button size="small" danger disabled={item.current_decision !== 'pending'} onClick={() => feedback.mutate({ suggestion: item, action: 'disliked' })}>不喜欢</Button></Space>
    </Card>) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未生成建议" />}
    <Modal open={!!editing} title="编辑后采纳" onCancel={() => setEditing(undefined)} onOk={() => editing && feedback.mutate({ suggestion: editing, action: 'edited_accepted', text: finalText })} confirmLoading={feedback.isPending}><Input.TextArea value={finalText} onChange={(event) => setFinalText(event.target.value)} rows={5} /></Modal>
  </Space>
}
