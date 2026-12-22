import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Button, Card, Input, message, Modal, Popconfirm, Space, Table, Tag, Typography } from 'antd'
import { apiGet, apiPost } from '../api/client'
import type { Approval, ApprovalList, Task } from '../api/types'
import { StatusTag } from '../components/StatusTag'

export function ApprovalsPage() {
  const queryClient = useQueryClient()
  const [modifyTarget, setModifyTarget] = useState<Approval | null>(null)
  const [modifyText, setModifyText] = useState('')

  const approvalsQuery = useQuery({
    queryKey: ['approvals'],
    queryFn: () => apiGet<ApprovalList>('/approvals?status=PENDING&page=1&page_size=50'),
  })

  const decide = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) =>
      apiPost<Task>(`/approvals/${id}/decide`, body),
    onSuccess: (task) => {
      message.success(`审批完成，任务状态：${task.status}`)
      queryClient.invalidateQueries({ queryKey: ['approvals'] })
      queryClient.invalidateQueries({ queryKey: ['tasks'] })
    },
    onError: (error: Error) => message.error(error.message),
  })

  const openModify = (approval: Approval) => {
    setModifyTarget(approval)
    setModifyText(JSON.stringify(approval.payload ?? {}, null, 2))
  }

  const submitModify = () => {
    if (!modifyTarget) return
    try {
      const decision = JSON.parse(modifyText) as Record<string, unknown>
      decide.mutate({
        id: modifyTarget.id,
        body: { action: 'MODIFY', decision, operator: 'WEB_ADMIN' },
      })
      setModifyTarget(null)
    } catch {
      message.error('决策 JSON 格式不正确')
    }
  }

  return (
    <div className="page">
      <Card
        title="待审批"
        extra={
          <Button onClick={() => approvalsQuery.refetch()}>刷新</Button>
        }
      >
        <Typography.Paragraph type="secondary">
          高风险任务在此人工把关。通过会继续执行；驳回转人工；修改后通过会按新决策执行。
        </Typography.Paragraph>
        <Table
          rowKey="id"
          loading={approvalsQuery.isLoading}
          dataSource={approvalsQuery.data?.items ?? []}
          pagination={false}
          columns={[
            { title: '审批单', dataIndex: 'id', width: 260, ellipsis: true },
            { title: '订单', dataIndex: 'booking_id', width: 100 },
            { title: '类型', dataIndex: 'request_type', width: 100 },
            { title: '动作', dataIndex: 'action', width: 140 },
            {
              title: '状态',
              dataIndex: 'status',
              width: 110,
              render: (value: string) => <StatusTag status={value} />,
            },
            {
              title: '决策',
              dataIndex: 'payload',
              render: (value: Approval['payload']) => (
                <Space direction="vertical" size={0}>
                  <Tag color="blue">{value?.action ?? '-'}</Tag>
                  <Typography.Text type="secondary">{value?.reason ?? ''}</Typography.Text>
                </Space>
              ),
            },
            {
              title: '操作',
              width: 220,
              render: (_, record) => (
                <Space>
                  <Popconfirm
                    title="确认通过该审批？"
                    onConfirm={() => decide.mutate({ id: record.id, body: { action: 'APPROVE', operator: 'WEB_ADMIN' } })}
                  >
                    <Button type="primary" size="small" loading={decide.isPending}>通过</Button>
                  </Popconfirm>
                  <Popconfirm
                    title="确认驳回并转人工？"
                    onConfirm={() => decide.mutate({ id: record.id, body: { action: 'REJECT', operator: 'WEB_ADMIN' } })}
                  >
                    <Button danger size="small">驳回</Button>
                  </Popconfirm>
                  <Button size="small" onClick={() => openModify(record)}>修改</Button>
                </Space>
              ),
            },
          ]}
        />
      </Card>

      <Modal
        title="修改决策后通过"
        open={Boolean(modifyTarget)}
        onCancel={() => setModifyTarget(null)}
        onOk={submitModify}
        confirmLoading={decide.isPending}
        width={720}
      >
        <Typography.Paragraph type="secondary">
          修改后的 JSON 会作为 override 交给项目1 的 execute 节点执行。
        </Typography.Paragraph>
        <Input.TextArea
          rows={14}
          value={modifyText}
          onChange={(event) => setModifyText(event.target.value)}
          style={{ fontFamily: 'ui-monospace, monospace', fontSize: 12 }}
        />
      </Modal>
    </div>
  )
}