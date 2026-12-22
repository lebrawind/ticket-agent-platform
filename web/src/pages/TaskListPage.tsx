import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Button, Card, Select, Space, Table, Typography } from 'antd'
import type { ColumnsType } from 'antd/es/table'
import { useNavigate } from 'react-router-dom'
import { apiGet } from '../api/client'
import type { Task, TaskList } from '../api/types'
import { StatusTag } from '../components/StatusTag'

const STATUS_OPTIONS = [
  { value: '', label: '全部' },
  { value: 'PENDING_APPROVAL', label: '待审批' },
  { value: 'DECIDING', label: '裁决中' },
  { value: 'DONE', label: '已完成' },
  { value: 'REJECTED', label: '已拒绝' },
  { value: 'MANUAL', label: '转人工' },
]

export function TaskListPage() {
  const navigate = useNavigate()
  const [status, setStatus] = useState('')

  const { data, isLoading, refetch } = useQuery({
    queryKey: ['tasks', status],
    queryFn: () => apiGet<TaskList>(`/tasks?status=${encodeURIComponent(status)}&page=1&page_size=50`),
  })

  const columns: ColumnsType<Task> = [
    { title: '任务 ID', dataIndex: 'id', width: 280, ellipsis: true },
    { title: '订单', dataIndex: 'booking_id', width: 100 },
    { title: '类型', dataIndex: 'request_type', width: 110 },
    { title: '状态', dataIndex: 'status', width: 150, render: (value: string) => <StatusTag status={value} /> },
    { title: '风险原因', dataIndex: 'risk_reason', ellipsis: true },
    { title: '创建时间', dataIndex: 'created_at', width: 190 },
  ]

  return (
    <div className="page">
      <Card
        title="售后任务"
        extra={
          <Space>
            <Select
              value={status}
              style={{ width: 140 }}
              options={STATUS_OPTIONS}
              onChange={setStatus}
            />
            <Button onClick={() => refetch()}>刷新</Button>
          </Space>
        }
      >
        <Typography.Paragraph type="secondary">
          点击任务行查看决策、审批与审计轨迹。高风险任务会自动进入待审批。
        </Typography.Paragraph>
        <Table
          rowKey="id"
          loading={isLoading}
          columns={columns}
          dataSource={data?.items ?? []}
          pagination={{ pageSize: 10, showSizeChanger: false }}
          onRow={(record) => ({ onClick: () => navigate(`/tasks/${record.id}`) })}
        />
      </Card>
    </div>
  )
}