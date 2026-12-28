import { useState } from 'react'
import { Alert, Button, Card, Input, Space, Typography } from 'antd'

const API_BASE = '/api/v1'

export function LoginPage() {
  const [email, setEmail] = useState('admin@local')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)

  const login = async () => {
    setLoading(true)
    setError('')
    try {
      const response = await fetch(`${API_BASE}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      if (!response.ok) {
        const body = await response.json().catch(() => null)
        throw new Error(body?.detail ?? `HTTP ${response.status}`)
      }
      const body = await response.json()
      localStorage.setItem('ticket-agent-token', body.token)
      window.location.href = '/tasks'
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="page" style={{ maxWidth: 420, margin: '100px auto' }}>
      <Card title="票务售后 Agent 工作台 · 登录">
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          {error && <Alert type="error" showIcon message={error} />}
          <Input placeholder="邮箱（默认 admin@local）" value={email} onChange={(e) => setEmail(e.target.value)} />
          <Input.Password placeholder="密码（默认 admin123）" value={password} onChange={(e) => setPassword(e.target.value)} onPressEnter={() => void login()} />
          <Button type="primary" block loading={loading} onClick={() => void login()}>
            登录
          </Button>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            本地默认账号 admin@local / admin123，角色 ADMIN；OPERATOR 可审批，VIEWER 只读。
          </Typography.Text>
        </Space>
      </Card>
    </div>
  )
}