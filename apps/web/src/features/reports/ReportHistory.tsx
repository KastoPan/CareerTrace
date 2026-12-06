import { FileSearchOutlined, ReloadOutlined } from '@ant-design/icons'
import { useQuery } from '@tanstack/react-query'
import { Button, Card, Empty, List, Space, Spin, Tag, Typography } from 'antd'
import { Link } from 'react-router-dom'

import { api } from '../../lib/api'

const statusColor: Record<string, string> = {
  completed: 'green',
  degraded: 'gold',
}

export default function ReportHistory() {
  const analyses = useQuery({ queryKey: ['analyses'], queryFn: api.listAnalyses })
  const resumes = useQuery({ queryKey: ['resumes'], queryFn: api.listResumes })
  const resumeNames = new Map(resumes.data?.map((resume) => [resume.id, resume.file_name]))
  const reports =
    analyses.data?.filter((item) => ['completed', 'degraded'].includes(item.status)) ?? []

  return (
    <div className="page-stack">
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>历史报告</Typography.Title>
          <Typography.Paragraph type="secondary">
            已完成的报告保存在数据库中，可以随时重新打开。
          </Typography.Paragraph>
        </div>
        <Button
          icon={<ReloadOutlined />}
          loading={analyses.isFetching}
          onClick={() => void analyses.refetch()}
        >
          刷新
        </Button>
      </div>

      <Card>
        {analyses.isLoading || resumes.isLoading ? (
          <Spin />
        ) : reports.length === 0 ? (
          <Empty description="还没有已完成的分析报告">
            <Link to="/analysis/new"><Button type="primary">新建分析</Button></Link>
          </Empty>
        ) : (
          <List
            dataSource={reports}
            renderItem={(item) => {
              const totalTokens = item.runs.reduce(
                (total, run) => total + (run.input_tokens ?? 0) + (run.output_tokens ?? 0),
                0,
              )
              return (
                <List.Item
                  actions={[
                    <Link key="view" to={`/reports/${item.id}`}>
                      <Button type="primary" icon={<FileSearchOutlined />}>查看报告</Button>
                    </Link>,
                  ]}
                >
                  <List.Item.Meta
                    title={
                      <Space wrap>
                        <Typography.Text strong>
                          {resumeNames.get(item.resume_id) ?? '已删除的简历'}
                        </Typography.Text>
                        <Tag color={statusColor[item.status]}>{item.status}</Tag>
                      </Space>
                    }
                    description={
                      <Space wrap split="·">
                        <span>{new Date(item.created_at).toLocaleString()}</span>
                        <span>任务 {item.id.slice(0, 8)}</span>
                        <span>{totalTokens.toLocaleString()} Token</span>
                        <span>Reviewer 修订 {item.review_retry_count} 次</span>
                      </Space>
                    }
                  />
                </List.Item>
              )
            }}
          />
        )}
      </Card>
    </div>
  )
}

