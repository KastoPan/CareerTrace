import { CheckCircleOutlined, CloseCircleOutlined, LoadingOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Card, Descriptions, Result, Space, Steps, Table, Tag, Typography } from 'antd'
import { Link, useParams } from 'react-router-dom'

import { api } from '../../lib/api'

const nodes = ['resume_analyst', 'jd_analyst', 'alignment_advisor', 'reviewer']
const labels: Record<string, string> = {
  resume_analyst: '简历分析',
  jd_analyst: 'JD 分析',
  alignment_advisor: '能力对齐',
  reviewer: 'Reviewer 评审',
}

export default function AnalysisProgress() {
  const { taskId = '' } = useParams()
  const query = useQuery({
    queryKey: ['analysis', taskId],
    queryFn: () => api.getAnalysis(taskId),
    enabled: Boolean(taskId),
    refetchInterval: (state) => {
      const status = state.state.data?.status
      return status && ['completed', 'degraded', 'failed'].includes(status) ? false : 2_000
    },
  })
  const task = query.data

  if (query.isError) return <Result status="error" title={(query.error as Error).message} />
  if (!task) return <Result icon={<LoadingOutlined />} title="正在读取任务" />

  const completed = new Set(task.runs.filter((run) => run.status === 'completed').map((run) => run.node_name))
  const isFinished = ['completed', 'degraded'].includes(task.status)
  const isFailed = task.status === 'failed'

  return (
    <div className="page-stack">
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>分析进度</Typography.Title>
          <Typography.Text type="secondary">任务 {task.id}</Typography.Text>
        </div>
        <Tag color={isFailed ? 'red' : isFinished ? 'green' : 'processing'}>{task.status}</Tag>
      </div>

      {isFailed && <Alert type="error" showIcon message="分析失败" description={task.error_message} />}
      {task.status === 'degraded' && <Alert type="warning" showIcon message="报告以安全降级状态完成" />}

      <Card>
        <Steps
          responsive
          items={nodes.map((node) => {
            const failed = task.runs.some((run) => run.node_name === node && run.status === 'failed')
            const active = task.current_node === node
            return {
              title: labels[node],
              status: failed ? 'error' : completed.has(node) ? 'finish' : active ? 'process' : 'wait',
              icon: failed ? <CloseCircleOutlined /> : completed.has(node) ? <CheckCircleOutlined /> : active ? <LoadingOutlined /> : undefined,
            }
          })}
        />
      </Card>

      <Card title="运行记录">
        <Descriptions items={[
          { key: 'status', label: '当前状态', children: task.status },
          { key: 'node', label: '当前节点', children: task.current_node ?? '—' },
          { key: 'retry', label: 'Reviewer 修订', children: `${task.review_retry_count} 次` },
        ]} />
        <Table
          rowKey={(row) => `${row.node_name}-${row.attempt}`}
          pagination={false}
          dataSource={task.runs}
          columns={[
            { title: '节点', dataIndex: 'node_name', render: (value: string) => labels[value] ?? value },
            { title: '轮次', dataIndex: 'attempt' },
            { title: '状态', dataIndex: 'status' },
            { title: '输入 Token', dataIndex: 'input_tokens', render: (value: number | null) => value ?? '—' },
            { title: '输出 Token', dataIndex: 'output_tokens', render: (value: number | null) => value ?? '—' },
            { title: '耗时', dataIndex: 'latency_ms', render: (value: number | null) => value ? `${value} ms` : '—' },
          ]}
        />
      </Card>

      <Space>
        {isFinished && <Link to={`/reports/${task.id}`}><Button type="primary" size="large">查看报告</Button></Link>}
        <Link to="/analysis/new"><Button>新建分析</Button></Link>
      </Space>
    </div>
  )
}

