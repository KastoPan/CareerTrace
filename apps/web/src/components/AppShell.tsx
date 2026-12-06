import {
  FileSearchOutlined,
  FolderOpenOutlined,
  HistoryOutlined,
  PlusCircleOutlined,
} from '@ant-design/icons'
import { Layout, Menu, Typography } from 'antd'
import { Outlet, useLocation, useNavigate } from 'react-router-dom'

const { Header, Content } = Layout

export default function AppShell() {
  const navigate = useNavigate()
  const location = useLocation()
  const selected = location.pathname.startsWith('/analysis')
    ? '/analysis/new'
    : location.pathname.startsWith('/reports')
      ? '/reports'
      : '/'

  return (
    <Layout className="app-layout">
      <Header className="app-header">
        <div className="brand" onClick={() => navigate('/')}>
          <FileSearchOutlined />
          <div>
            <Typography.Text className="brand-title">CareerTrace</Typography.Text>
            <Typography.Text className="brand-subtitle">Multi-Agent</Typography.Text>
          </div>
        </div>
        <Menu
          theme="dark"
          mode="horizontal"
          selectedKeys={[selected]}
          onClick={({ key }) => navigate(key)}
          items={[
            { key: '/', icon: <FolderOpenOutlined />, label: '简历库' },
            { key: '/analysis/new', icon: <PlusCircleOutlined />, label: '新建分析' },
            { key: '/reports', icon: <HistoryOutlined />, label: '历史报告' },
          ]}
        />
      </Header>
      <Content className="page-content">
        <Outlet />
      </Content>
    </Layout>
  )
}

