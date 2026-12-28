import { useQuery } from '@tanstack/react-query'
import { Button, Card, Col, Row, Space, Statistic, Tag, Typography } from 'antd'
import { apiGet } from '../api/client'

interface MetricsSummary {
  tasks_total: number
  tasks_by_status: Record<string, number>
  approvals_total: number
  approvals_pending: number
  approvals_approved: number
  approvals_rejected: number
}

const STATUS_COLORS: Record<string, string> = {
  RECEIVED: 'default',
  COLLECTING: 'processing',
  DECIDING: 'processing',
  PENDING_APPROVAL: 'warning',
  EXECUTING: 'processing',
  DONE: 'success',
  REJECTED: 'error',
  MANUAL: 'default',
}

export function DashboardPage() {
  const { data, isLoading, refetch } = useQuery({
    queryKey: ['metrics-summary'],
    queryFn: () => apiGet<MetricsSummary>('/metrics/summary'),
    refetchInterval: 10000,
  })

  const byStatus = Object.entries(data?.tasks_by_status ?? {}).sort((a, b) => b[1] - a[1])

  return (
    <div className="page">
      <Space direction="vertical" size={16} style={{ width: '100%' }}>
        <Card
          title="工作台概览"
          extra={<Button onClick={() => refetch()}>刷新</Button>}
          loading={isLoading}
        >
          <Row gutter={16}>
            <Col span={6}><Statistic title="任务总数" value={data?.tasks_total ?? 0} /></Col>
            <Col span={6}>
              <Statistic
                title="待审批任务"
                value={data?.tasks_by_status?.PENDING_APPROVAL ?? 0}
                valueStyle={{ color: '#faad14' }}
              />
            </Col>
            <Col span={6}>
              <Statistic title="待处理审批单" value={data?.approvals_pending ?? 0} />
            </Col>
            <Col span={6}>
              <Statistic title="任务总量（含已完结）" value={data?.approvals_total ?? 0} suffix={`/ 审批单`} />
            </Col>
          </Row>
        </Card>

        <Card title="任务状态分布">
          {byStatus.length === 0 ? (
            <Typography.Text type="secondary">暂无任务</Typography.Text>
          ) : (
            <Space wrap size={12}>
              {byStatus.map(([status, count]) => (
                <Statistic
                  key={status}
                  title={<Tag color={STATUS_COLORS[status] ?? 'default'}>{status}</Tag>}
                  value={count}
                  style={{ marginRight: 16 }}
                />
              ))}
            </Space>
          )}
        </Card>

        <Card title="审批漏斗">
          <Row gutter={16}>
            <Col span={6}><Statistic title="审批单总数" value={data?.approvals_total ?? 0} /></Col>
            <Col span={6}><Statistic title="待处理" value={data?.approvals_pending ?? 0} /></Col>
            <Col span={6}>
              <Statistic title="已通过" value={data?.approvals_approved ?? 0} valueStyle={{ color: '#3f8600' }} />
            </Col>
            <Col span={6}>
              <Statistic title="已驳回" value={data?.approvals_rejected ?? 0} valueStyle={{ color: '#cf1322' }} />
            </Col>
          </Row>
        </Card>

        <Card title="下游系统">
          <Typography.Paragraph>
            项目2（票务交易后端）运营后台：
            <Button type="link" href="http://127.0.0.1:5174" target="_blank">
              http://127.0.0.1:5174
            </Button>
            （订单/退款/Outbox 明细在项目2 控制台查看）
          </Typography.Paragraph>
        </Card>
      </Space>
    </div>
  )
}