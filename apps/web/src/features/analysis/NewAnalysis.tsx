import { useMutation, useQuery } from '@tanstack/react-query'
import { Button, Card, Empty, Form, Input, Select, Typography, message } from 'antd'
import { useNavigate } from 'react-router-dom'

import { api } from '../../lib/api'

interface FormValues {
  resumeId: string
  jdText: string
}

export default function NewAnalysis() {
  const navigate = useNavigate()
  const resumes = useQuery({ queryKey: ['resumes'], queryFn: api.listResumes })
  const readyResumes = resumes.data?.filter((item) => item.status === 'ready') ?? []
  const mutation = useMutation({
    mutationFn: ({ resumeId, jdText }: FormValues) => api.createAnalysis(resumeId, jdText),
    onSuccess: (task) => navigate(`/analysis/${task.id}`),
    onError: (error: Error) => void message.error(error.message),
  })

  return (
    <div className="page-stack narrow-page">
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>新建分析</Typography.Title>
          <Typography.Paragraph type="secondary">
            选择一份简历并粘贴目标 JD，四个 Agent 将自动完成分析和评审。
          </Typography.Paragraph>
        </div>
      </div>

      {!resumes.isLoading && !readyResumes.length ? (
        <Card><Empty description="请先上传并成功解析一份简历" /></Card>
      ) : (
        <Card>
          <Form<FormValues>
            layout="vertical"
            className="analysis-form"
            onFinish={(values) => mutation.mutate(values)}
          >
            <Form.Item name="resumeId" label="选择简历" rules={[{ required: true, message: '请选择简历' }]}>
              <Select
                loading={resumes.isLoading}
                placeholder="选择本次分析使用的简历"
                options={readyResumes.map((item) => ({ label: item.file_name, value: item.id }))}
              />
            </Form.Item>
            <Form.Item
              name="jdText"
              label="目标 JD"
              rules={[
                { required: true, message: '请粘贴目标 JD' },
                { min: 20, message: 'JD 内容过短' },
              ]}
            >
              <Input.TextArea rows={16} showCount maxLength={100_000} placeholder="在这里粘贴完整岗位描述……" />
            </Form.Item>
            <Button type="primary" htmlType="submit" size="large" loading={mutation.isPending} block>
              开始多智能体分析
            </Button>
          </Form>
        </Card>
      )}
    </div>
  )
}

