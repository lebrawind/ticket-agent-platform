import { Layout, Menu, Button, Typography } from 'antd'
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router-dom'
import { ApprovalsPage } from './pages/ApprovalsPage'
import { AskPage } from './pages/AskPage'
import { DashboardPage } from './pages/DashboardPage'
import { LoginPage } from './pages/LoginPage'
import { TaskDetailPage } from './pages/TaskDetailPage'
import { TaskListPage } from './pages/TaskListPage'
import { clearToken, getToken } from './api/client'

const { Header, Sider, Content } = Layout

const menuItems = [
  { key: '/dashboard', label: '概览' },
  { key: '/tasks', label: '售后任务' },
  { key: '/approvals', label: '待审批' },
  { key: '/ask', label: '规则问答' },
]

export function App() {
  const navigate = useNavigate()
  const location = useLocation()
  const authenticated = Boolean(getToken())

  if (!authenticated && location.pathname !== '/login') {
    return <Navigate to="/login" replace />
  }

  const selected = location.pathname.startsWith('/approvals')
    ? '/approvals'
    : location.pathname.startsWith('/ask')
      ? '/ask'
      : location.pathname.startsWith('/dashboard')
        ? '/dashboard'
        : '/tasks'

  const logout = () => {
    clearToken()
    navigate('/login', { replace: true })
  }

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider width={200} theme="dark">
        <div style={{ color: '#fff', fontWeight: 600, fontSize: 16, padding: '18px 16px' }}>
          票务售后 Agent
        </div>
        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selected]}
          items={menuItems}
          onClick={({ key }) => navigate(key)}
        />
      </Sider>
      <Layout>
        <Header style={{ background: '#fff', padding: '0 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
          <Typography.Title level={4} style={{ margin: 0 }}>售后运营工作台</Typography.Title>
          <Button onClick={logout}>退出登录</Button>
        </Header>
        <Content>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/" element={<Navigate to="/dashboard" replace />} />
            <Route path="/dashboard" element={<DashboardPage />} />
            <Route path="/tasks" element={<TaskListPage />} />
            <Route path="/tasks/:taskId" element={<TaskDetailPage />} />
            <Route path="/approvals" element={<ApprovalsPage />} />
            <Route path="/ask" element={<AskPage />} />
            <Route path="*" element={<Navigate to="/tasks" replace />} />
          </Routes>
        </Content>
      </Layout>
    </Layout>
  )
}