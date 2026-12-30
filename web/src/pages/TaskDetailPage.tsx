import { useEffect, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Card, Descriptions, Empty, List, Space, Table, Tag, Typography } from 'antd'
import { useParams } from 'react-router-dom'
import { apiGet, streamSse } from '../api/client'
import type { AuditEntry, Task, TaskEvent } from '../api/types'
import { StatusTag } from '../components/StatusTag'

export function TaskDetailPage() {
  const { taskId } = useParams<{ taskId: string }>()
  const [events, setEvents] = useState<TaskEvent[]>([])

  const taskQuery = useQuery({
    queryKey: ['task', taskId],
    queryFn: () => apiGet<Task>(`/after-sales/${taskId}`),
    enabled: Boolean(taskId),
  })
  const auditQuery = useQuery({
    queryKey: ['audit', taskId],
    queryFn: () => apiGet<AuditEntry[]>(`/after-sales/${taskId}/audit`),
    enabled: Boolean(taskId),
  })

  useEffect(() => {
    if (!taskId) return
    const controller = new AbortController()
    streamSse(
      `/after-sales/${taskId}/events?follow=true`,
      { signal: controller.signal },
      (event) => {
        if (event.event !== 'task_event') return
        const parsed = event.data as unknown as TaskEvent
        setEvents((current) => (current.some((item) => item.id === parsed.id) ? current : [...current, parsed]))
      },
    ).catch(() => {
      // aborted on unmount, or the stream dropped; the page still shows what it has
    })
    return () => controller.abort()
  }, [taskId])

  const task = taskQuery.data
  const audit = auditQuery.data ?? []

  return (
    <div className="page">
      <Space direction="vertical" size={16} style={{ width: '100%' }}>
        <Card title="任务详情" loading={taskQuery.isLoading}>
          {task ? (
            <Descriptions column={2} bordered size="small">
              <Descriptions.Item label="任务 ID" span={2}>
                <Typography.Text copyable>{task.id}</Typography.Text>
              </Descriptions.Item>
              <Descriptions.Item label="订单">{task.booking_id}</Descriptions.Item>
              <Descriptions.Item label="用户">{task.user_id}</Descriptions.Item>
              <Descriptions.Item label="售后类型">{task.request_type}</Descriptions.Item>
              <Descriptions.Item label="状态"><StatusTag status={task.status} /></Descriptions.Item>
              <Descriptions.Item label="风险原因" span={2}>{task.risk_reason ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="护栏告警" span={2}>
                {(task.flags ?? []).length === 0
                  ? '—'
                  : (task.flags ?? []).map((flag) => <Tag color="red" key={flag}>{flag}</Tag>)}
              </Descriptions.Item>
              <Descriptions.Item label="规则报价">
                {task.quote?.refundable
                  ? `可退 ${task.quote.refund_amount}（手续费 ${task.quote.fee_amount}）`
                  : task.quote?.refund_reason || task.quote?.error || '—'}
              </Descriptions.Item>
              <Descriptions.Item label="模型用量">
                {task.usage?.llm?.calls
                  ? `${task.usage.llm.calls} 次调用 · ${task.usage.llm.input_tokens}/${task.usage.llm.output_tokens} tokens · 工具 ${task.usage.tools?.steps ?? 0} 次`
                  : '—'}
              </Descriptions.Item>
              <Descriptions.Item label="审批单">{task.approval_id ?? '—'}</Descriptions.Item>
              <Descriptions.Item label="traceId">{task.trace_id}</Descriptions.Item>
              <Descriptions.Item label="用户原因" span={2}>{task.reason}</Descriptions.Item>
              <Descriptions.Item label="生效决策（经规则校验）" span={2}>
                <pre className="mono">{JSON.stringify(task.decision ?? {}, null, 2)}</pre>
              </Descriptions.Item>
              <Descriptions.Item label="模型原始提议" span={2}>
                <pre className="mono">{JSON.stringify(task.model_decision ?? {}, null, 2)}</pre>
              </Descriptions.Item>
            </Descriptions>
          ) : (
            <Empty />
          )}
        </Card>

        <Card title="审计轨迹">
          <Table
            rowKey={(record) => `${record.to_status}-${record.created_at}`}
            size="small"
            pagination={false}
            dataSource={audit}
            columns={[
              { title: '从', dataIndex: 'from_status', width: 150 },
              { title: '到', dataIndex: 'to_status', width: 150 },
              { title: '操作者', dataIndex: 'actor_type', width: 100 },
              { title: '详情', dataIndex: 'detail' },
              { title: '时间', dataIndex: 'created_at', width: 190 },
            ]}
          />
        </Card>

        <Card title="实时任务事件（SSE）">
          {events.length === 0 ? (
            <Typography.Text type="secondary">等待事件...（任务完成后不会再有新事件）</Typography.Text>
          ) : (
            <List
              size="small"
              dataSource={events}
              renderItem={(item) => (
                <div className="event-row">
                  <Tag color="blue">#{item.id}</Tag>
                  <Typography.Text strong>{item.event_type}</Typography.Text>
                  <Typography.Text type="secondary"> {JSON.stringify(item.payload)}</Typography.Text>
                </div>
              )}
            />
          )}
        </Card>
      </Space>
    </div>
  )
}