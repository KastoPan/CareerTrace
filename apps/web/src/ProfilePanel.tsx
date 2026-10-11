import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { DeleteOutlined, UploadOutlined } from '@ant-design/icons'
import { Alert, Button, Card, Form, Input, List, Modal, Radio, Select, Space, Tag, Upload, message } from 'antd'
import type { UploadFile } from 'antd'

import { api } from './api'
import type { CareerFact, Evidence, Material, MaterialKind } from './types'

function evidenceLocation(item: Evidence) {
  const locator = item.locator_json
  if (locator.page_number) return `PDF 第 ${locator.page_number} 页`
  if (locator.table_index) {
    return `Word 表格 ${locator.table_index} · 第 ${locator.row_index} 行第 ${locator.column_index} 列`
  }
  if (locator.paragraph_index) return `Word 第 ${locator.paragraph_index} 段`
  if (locator.heading_path?.length) return locator.heading_path.join(' / ')
  return null
}

export function ProfilePanel() {
  const queryClient = useQueryClient()
  const [material, setMaterial] = useState<Material>()
  const [isImportOpen, setImportOpen] = useState(false)
  const [editing, setEditing] = useState<CareerFact>()
  const [materialForm] = Form.useForm()
  const [factForm] = Form.useForm()
  const sourceMode = Form.useWatch('sourceMode', materialForm) ?? 'file'
  const materials = useQuery({ queryKey: ['materials'], queryFn: api.listMaterials })
  const selected = material ?? materials.data?.[0]
  const evidence = useQuery({
    queryKey: ['evidence', selected?.active_version_id],
    queryFn: () => api.listEvidence(selected!.active_version_id!),
    enabled: !!selected?.active_version_id,
  })
  const facts = useQuery({ queryKey: ['facts'], queryFn: api.listFacts })
  const refresh = () => Promise.all(['materials', 'evidence', 'facts'].map((key) => queryClient.invalidateQueries({ queryKey: [key] })))
  const add = useMutation({ mutationFn: api.importMaterial, onSuccess: async (result) => { setMaterial(result.material); setImportOpen(false); materialForm.resetFields(); await refresh() }, onError: (error: Error) => message.error(error.message) })
  const remove = useMutation({ mutationFn: api.deleteMaterial, onSuccess: async (result) => { if (material?.id === result.resource_id) setMaterial(undefined); await queryClient.invalidateQueries(); const deleted = Object.values(result.deleted_counts).reduce((sum, count) => sum + count, 0); message.success(`材料已删除，并清理 ${deleted} 条派生记录`) }, onError: (error: Error) => message.error(error.message) })
  const toggleEvidence = useMutation({ mutationFn: (item: Evidence) => api.setEvidenceEnabled(item.id, !item.enabled), onSuccess: refresh, onError: (error: Error) => message.error(error.message) })
  const extract = useMutation({ mutationFn: api.extractFacts, onSuccess: refresh, onError: (error: Error) => message.error(error.message) })
  const review = useMutation({ mutationFn: ({ fact, action, statement }: { fact: CareerFact; action: 'confirm' | 'edit_confirm' | 'reject'; statement?: string }) => api.reviewFact(fact.id, { action, revision: fact.revision, statement }), onSuccess: async () => { setEditing(undefined); await refresh() }, onError: (error: Error) => message.error(error.message) })
  const candidates = (facts.data ?? []).filter((item) => item.review_status === 'candidate' && item.enabled)
  const batchConfirm = useMutation({ mutationFn: api.confirmFactsBatch, onSuccess: async (result) => { message.success(`已批量确认 ${result.length} 条职业事实`); await refresh() }, onError: (error: Error) => message.error(error.message) })
  const confirmAll = () => Modal.confirm({
    title: '批量确认候选职业事实',
    content: `将确认当前 ${candidates.length} 条候选事实。确认后它们会参与后续岗位匹配；请确保你已浏览过材料与 Evidence。`,
    okText: `确认 ${candidates.length} 条`, cancelText: '取消',
    onOk: () => batchConfirm.mutateAsync(candidates.map((item) => ({ fact_id: item.id, revision: item.revision }))),
  })
  return <><section className="grid">
    <Card title="材料库" extra={<Button type="primary" onClick={() => setImportOpen(true)}>导入材料</Button>}>
      <List dataSource={materials.data} loading={materials.isLoading} renderItem={(item: Material) => <List.Item className={item.id === selected?.id ? 'active' : ''} onClick={() => setMaterial(item)} actions={[<Button key="delete" type="text" danger icon={<DeleteOutlined />} loading={remove.isPending && remove.variables === item.id} onClick={(event) => { event.stopPropagation(); Modal.confirm({ title: `删除材料“${item.display_name}”？`, content: '将同时清理它的 Evidence、事实抽取记录、相关岗位分析、匹配、建议和计划。共享或手动确认的职业事实不会被误删。历史对话轨迹会保留，但失效焦点会解除。此操作不可撤销。', okText: '确认删除', okButtonProps: { danger: true }, cancelText: '取消', onOk: () => remove.mutateAsync(item.id) }) }} />]}>{item.display_name}</List.Item>} />
    </Card>
    <Card title="Evidence 证据库" extra={<Button disabled={!selected?.active_version_id} loading={extract.isPending} onClick={() => selected?.active_version_id && extract.mutate(selected.active_version_id)}>AI 提取候选事实</Button>}>
      {evidence.data?.map((item) => <Card size="small" key={item.id} className={item.enabled ? '' : 'disabled'}><Space wrap><Tag>{item.kind}</Tag>{evidenceLocation(item) && <Tag color="blue">{evidenceLocation(item)}</Tag>}</Space><p>{item.text}</p><Button size="small" onClick={() => toggleEvidence.mutate(item)}>{item.enabled ? '停用' : '恢复'}</Button></Card>)}
    </Card>
    <Card title="职业事实审核" extra={candidates.length ? <Button type="primary" loading={batchConfirm.isPending} onClick={confirmAll}>批量确认 {candidates.length} 条</Button> : null}>
      {facts.data?.filter((item) => item.review_status !== 'rejected' && (item.enabled || item.review_status !== 'candidate')).map((item) => <Card size="small" className={item.enabled ? '' : 'disabled'} key={item.id}><Space wrap><Tag color={item.review_status === 'candidate' ? 'gold' : 'green'}>{item.review_status}</Tag>{item.support_status === 'needs_review' && <Tag color="red">来源已失效·待复核</Tag>}{item.source_materials.map((source) => <Tag color="blue" key={source.material_id} title={`材料版本 v${source.version_no}`}>{source.display_name}</Tag>)}{item.source_materials.length === 0 && item.source_type === 'user_manual' && <Tag color="purple">用户手动声明</Tag>}{item.source_materials.length === 0 && item.source_type === 'clarification' && <Tag color="purple">对话确认</Tag>}</Space><p><b>{item.statement}</b></p>{item.review_status === 'candidate' && <Space><Button size="small" type="primary" onClick={() => review.mutate({ fact: item, action: 'confirm' })}>确认</Button><Button size="small" onClick={() => { factForm.setFieldValue('statement', item.statement); setEditing(item) }}>编辑确认</Button><Button size="small" danger onClick={() => review.mutate({ fact: item, action: 'reject' })}>否决</Button></Space>}</Card>)}
    </Card>
  </section>
  <Modal open={isImportOpen} title="导入材料" onCancel={() => { setImportOpen(false); materialForm.resetFields() }} onOk={() => materialForm.submit()} confirmLoading={add.isPending} destroyOnHidden><Form form={materialForm} layout="vertical" initialValues={{ kind: 'resume', sourceMode: 'file' }} onFinish={(value) => {
    const uploadFile = (value.file as UploadFile[] | undefined)?.[0]?.originFileObj
    add.mutate({ displayName: value.name, kind: value.kind as MaterialKind, content: sourceMode === 'text' ? value.content : undefined, file: sourceMode === 'file' ? uploadFile : undefined })
  }}><Form.Item name="name" label="材料名称" rules={[{ required: true, whitespace: true }]}><Input placeholder="例如：后端开发简历 2026-09" /></Form.Item><Form.Item name="kind" label="类型" rules={[{ required: true }]}><Select options={['resume', 'project', 'report', 'personal_summary', 'other'].map((value) => ({ value, label: value }))} /></Form.Item><Form.Item name="sourceMode" label="导入方式"><Radio.Group optionType="button" buttonStyle="solid" options={[{ label: '上传文件', value: 'file' }, { label: '粘贴文本', value: 'text' }]} /></Form.Item>{sourceMode === 'file' ? <><Alert type="info" showIcon message="支持 DOCX、文本型 PDF、TXT、Markdown，单个文件不超过 10 MB；扫描版 PDF 暂不支持 OCR。" style={{ marginBottom: 16 }} /><Form.Item name="file" label="选择文件" valuePropName="fileList" getValueFromEvent={(event) => Array.isArray(event) ? event : event?.fileList} rules={[{ required: true, message: '请选择要导入的文件' }]}><Upload accept=".docx,.pdf,.txt,.md,.markdown" maxCount={1} beforeUpload={() => false}><Button icon={<UploadOutlined />}>选择文件</Button></Upload></Form.Item></> : <Form.Item name="content" label="材料正文" rules={[{ required: true, whitespace: true, message: '请粘贴材料正文' }]}><Input.TextArea rows={10} placeholder="粘贴简历、项目材料或 Markdown 文本" showCount maxLength={1_000_000} /></Form.Item>}</Form></Modal>
  <Modal open={!!editing} title="编辑后确认职业事实" onCancel={() => setEditing(undefined)} onOk={() => factForm.submit()} confirmLoading={review.isPending}><Form form={factForm} layout="vertical" onFinish={(value) => editing && review.mutate({ fact: editing, action: 'edit_confirm', statement: value.statement })}><Form.Item name="statement" label="事实表述" rules={[{ required: true }]}><Input.TextArea rows={4} /></Form.Item></Form></Modal>
  </>
}
