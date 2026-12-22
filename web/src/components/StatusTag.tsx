import { Tag } from 'antd'

const COLORS: Record<string, string> = {
  RECEIVED: 'default',
  COLLECTING: 'processing',
  DECIDING: 'processing',
  PENDING_APPROVAL: 'warning',
  EXECUTING: 'processing',
  DONE: 'success',
  REJECTED: 'error',
  MANUAL: 'default',
  PENDING: 'warning',
  APPROVED: 'success',
  APPROVED_WITH_MODIFICATION: 'success',
  SUCCESS: 'success',
  FAILED: 'error',
}

export function StatusTag({ status }: { status: string }) {
  return <Tag color={COLORS[status] ?? 'default'}>{status}</Tag>
}