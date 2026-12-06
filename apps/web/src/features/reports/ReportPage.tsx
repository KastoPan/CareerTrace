import { useQuery } from '@tanstack/react-query'
import { Alert, Card, Collapse, Empty, List, Result, Space, Tag, Typography } from 'antd'
import { useParams } from 'react-router-dom'

import { api } from '../../lib/api'
import type { CapabilityAlignment } from '../../types/api'

const statusMeta: Record<string, { label: string; color: string }> = {
  explicitly_covered: { label: '明确覆盖', color: 'green' },
  partially_expressed: { label: '表达不足', color: 'gold' },
  needs_verification: { label: '需要核实', color: 'blue' },
  not_observed: { label: '简历未体现', color: 'default' },
  conflicting: { label: '存在差距', color: 'red' },
}

function AlignmentCard({ item }: { item: CapabilityAlignment }) {
  const meta = statusMeta[item.status] ?? { label: item.status, color: 'default' }
  return (
    <Card size="small" className="alignment-card">
      <Space wrap>
        <Tag color={meta.color}>{meta.label}</Tag>
        <Tag>{item.suggestion_type}</Tag>
        <Typography.Text strong>{item.requirement_statement}</Typography.Text>
      </Space>
      <Typography.Paragraph className="report-reason">{item.reason}</Typography.Paragraph>
      <Alert type="info" showIcon message="建议" description={item.suggestion} />
      {item.verification_question && <Typography.Paragraph><strong>需要核实：</strong>{item.verification_question}</Typography.Paragraph>}
      {item.learning_direction && <Typography.Paragraph><strong>学习方向：</strong>{item.learning_direction}</Typography.Paragraph>}
      {item.sources.length > 0 && (
        <Collapse
          ghost
          items={[{
            key: 'sources',
            label: `查看 ${item.sources.length} 条简历原文依据`,
            children: <List size="small" dataSource={item.sources} renderItem={(source) => (
              <List.Item>
                <div className="source-evidence">
                  <Typography.Text type="secondary">
                    {source.locator_label ?? '简历原文'}
                  </Typography.Text>
                  <Typography.Paragraph>“{source.evidence_text}”</Typography.Paragraph>
                </div>
              </List.Item>
            )} />,
          }]}
        />
      )}
    </Card>
  )
}

export default function ReportPage() {
  const { taskId = '' } = useParams()
  const query = useQuery({ queryKey: ['report', taskId], queryFn: () => api.getReport(taskId), enabled: Boolean(taskId) })

  if (query.isLoading) return <Result title="正在读取报告" />
  if (query.isError) return <Result status="error" title={(query.error as Error).message} />
  if (!query.data?.report) return <Result status="warning" title="报告尚未生成" subTitle={query.data?.error_message ?? '请稍后再试'} />

  const { report, review } = query.data
  const visibleAlignments = report.requirement_alignments.filter(
    (item) => item.status !== 'explicitly_covered',
  )
  const coveredCount = report.requirement_alignments.length - visibleAlignments.length
  return (
    <div className="page-stack report-page">
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>简历–JD 对齐报告</Typography.Title>
          <Typography.Text type="secondary">任务 {taskId}</Typography.Text>
        </div>
        <Tag color={report.report_status === 'passed' ? 'green' : 'gold'}>{report.report_status}</Tag>
      </div>

      {report.report_status === 'degraded' && <Alert type="warning" showIcon message="报告未通过完整评审，已安全降级" description={report.review_summary} />}
      <Card title="总体结论"><Typography.Paragraph>{report.executive_summary}</Typography.Paragraph></Card>

      <div className="alignment-list">
        <Space align="center" wrap>
          <Typography.Title level={3}>需要关注的岗位要求</Typography.Title>
          {coveredCount > 0 && <Tag color="green">已隐藏 {coveredCount} 项明确覆盖</Tag>}
        </Space>
        {visibleAlignments.length > 0 ? (
          visibleAlignments.map((item) => <AlignmentCard key={item.requirement_id} item={item} />)
        ) : (
          <Empty description="所有岗位要求均已明确覆盖" />
        )}
      </div>

      <Card title="Reviewer 结果">
        <Space direction="vertical">
          <Tag color={review?.verdict === 'pass' ? 'green' : 'gold'}>{review?.verdict ?? 'unknown'}</Tag>
          <Typography.Text>{report.review_summary}</Typography.Text>
          {review?.issues.map((issue) => <Alert key={issue.issue_id} type={issue.severity === 'minor' ? 'info' : 'warning'} message={issue.reason} description={issue.revision_instruction} showIcon />)}
        </Space>
      </Card>
    </div>
  )
}

