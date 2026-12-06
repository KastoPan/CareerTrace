import { DeleteOutlined, EyeOutlined, InboxOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  Button,
  Card,
  Drawer,
  Empty,
  List,
  Popconfirm,
  Space,
  Spin,
  Tag,
  Typography,
  Upload,
  message,
} from 'antd'
import type { UploadFile } from 'antd'
import { useState } from 'react'

import { api } from '../../lib/api'
import type { ResumeDetail } from '../../types/api'

const statusColor: Record<string, string> = {
  ready: 'green',
  parsing: 'blue',
  parse_failed: 'red',
}

export default function ResumeLibrary() {
  const queryClient = useQueryClient()
  const [files, setFiles] = useState<UploadFile[]>([])
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [preview, setPreview] = useState<ResumeDetail | null>(null)
  const resumes = useQuery({ queryKey: ['resumes'], queryFn: api.listResumes })

  const upload = useMutation({
    mutationFn: (file: File) => api.uploadResume(file),
    onSuccess: (result) => {
      void queryClient.invalidateQueries({ queryKey: ['resumes'] })
      setFiles([])
      setSelectedFile(null)
      if (result.status === 'ready') void message.success('简历上传并解析完成')
      else void message.warning(result.error_message ?? '简历解析失败')
    },
    onError: (error: Error) => void message.error(error.message),
  })

  const remove = useMutation({
    mutationFn: api.deleteResume,
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ['resumes'] })
      void message.success('简历已删除')
    },
    onError: (error: Error) => void message.error(error.message),
  })

  const openPreview = async (id: string) => {
    try {
      setPreview(await api.getResume(id))
    } catch (error) {
      void message.error((error as Error).message)
    }
  }

  return (
    <div className="page-stack">
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>简历库</Typography.Title>
          <Typography.Paragraph type="secondary">
            上传 DOCX 或具有文字层的 PDF。扫描件当前不支持。
          </Typography.Paragraph>
        </div>
      </div>

      <Card>
        <Upload.Dragger
          accept=".docx,.pdf"
          maxCount={1}
          fileList={files}
          beforeUpload={(file) => {
            setFiles([file])
            setSelectedFile(file)
            return false
          }}
          onRemove={() => {
            setFiles([])
            setSelectedFile(null)
          }}
        >
          <p className="ant-upload-drag-icon"><InboxOutlined /></p>
          <p className="ant-upload-text">拖入简历，或点击选择文件</p>
          <p className="ant-upload-hint">单文件不超过 10 MiB；PDF 不超过 50 页</p>
        </Upload.Dragger>
        <Button
          type="primary"
          className="upload-button"
          loading={upload.isPending}
          disabled={!selectedFile}
          onClick={() => selectedFile && upload.mutate(selectedFile)}
        >
          上传并解析
        </Button>
      </Card>

      <Card title="已上传简历">
        {resumes.isLoading ? (
          <Spin />
        ) : !resumes.data?.length ? (
          <Empty description="还没有简历" />
        ) : (
          <List
            dataSource={resumes.data}
            renderItem={(item) => (
              <List.Item
                actions={[
                  <Button key="preview" icon={<EyeOutlined />} onClick={() => void openPreview(item.id)}>
                    预览
                  </Button>,
                  <Popconfirm
                    key="delete"
                    title="删除这份简历及其分析？"
                    onConfirm={() => remove.mutate(item.id)}
                  >
                    <Button danger icon={<DeleteOutlined />}>删除</Button>
                  </Popconfirm>,
                ]}
              >
                <List.Item.Meta
                  title={<Space>{item.file_name}<Tag color={statusColor[item.status]}>{item.status}</Tag></Space>}
                  description={
                    <Space direction="vertical" size={2}>
                      <span>{new Date(item.created_at).toLocaleString()}</span>
                      {item.error_message && <Typography.Text type="danger">{item.error_message}</Typography.Text>}
                    </Space>
                  }
                />
              </List.Item>
            )}
          />
        )}
      </Card>

      <Drawer
        width={720}
        title={preview?.file_name ?? '简历预览'}
        open={Boolean(preview)}
        onClose={() => setPreview(null)}
      >
        {preview?.warnings.map((warning) => <Alert key={warning} message={warning} type="warning" showIcon />)}
        <div className="document-preview">
          {preview?.parsed_document?.blocks.map((block) => (
            <div key={block.block_id} className={`document-block ${block.block_type}`}>
              <Typography.Text type="secondary" className="block-locator">
                {block.page_number ? `第 ${block.page_number} 页 · ` : ''}{block.block_id}
              </Typography.Text>
              <div>{block.text}</div>
            </div>
          ))}
        </div>
      </Drawer>
    </div>
  )
}

