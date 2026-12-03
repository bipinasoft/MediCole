import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from './auth'
import Layout from './components/Layout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import Billing from './pages/Billing'
import Bills from './pages/Bills'
import StockIn from './pages/StockIn'
import Stock from './pages/Stock'
import Expiry from './pages/Expiry'
import Medicines from './pages/Medicines'
import Parties from './pages/Parties'
import Reports from './pages/Reports'
import Users from './pages/Users'
import Shops from './pages/Shops'
import Settings from './pages/Settings'
import PurchaseOrders from './pages/PurchaseOrders'
import Gst from './pages/Gst'
import Accounts from './pages/Accounts'
import Orders from './pages/Orders'
import Labels from './pages/Labels'
import PublicOrder from './pages/PublicOrder'
import PublicBill from './pages/PublicBill'
import { Loading } from './components/ui'

function Guard({ perm, children }) {
  const { can } = useAuth()
  if (perm && !can(perm)) return <div className="card"><h3>Not allowed</h3><p>Your role does not have access to this screen. Ask your shop admin.</p></div>
  return children
}

export default function App() {
  const { profile, loading, isSuper, shop } = useAuth()
  const loc = useLocation()
  // public pages – no login needed
  if (loc.pathname.startsWith('/shop/') || loc.pathname.startsWith('/bill/')) {
    return (
      <Routes>
        <Route path="/shop/:code" element={<PublicOrder />} />
        <Route path="/bill/:token" element={<PublicBill />} />
      </Routes>
    )
  }
  if (loading) return <Loading />
  if (!profile) return <Login />

  const needsShop = isSuper && !shop
  const home = needsShop ? '/shops' : (profile.permissions.includes('billing') || isSuper ? '/dashboard' : '/stock')

  return (
    <Layout>
      <Routes>
        <Route path="/" element={<Navigate to={home} replace />} />
        <Route path="/shops" element={<Guard perm="shops"><Shops /></Guard>} />
        <Route path="/users" element={<Guard perm="users"><Users /></Guard>} />
        {needsShop ? <Route path="*" element={<Navigate to="/shops" replace />} /> : <>
          <Route path="/dashboard" element={<Guard perm="stock_view"><Dashboard /></Guard>} />
          <Route path="/billing" element={<Guard perm="billing"><Billing /></Guard>} />
          <Route path="/bills" element={<Guard perm="billing"><Bills /></Guard>} />
          <Route path="/stock-in" element={<Guard perm="stock_in"><StockIn /></Guard>} />
          <Route path="/stock" element={<Guard perm="stock_view"><Stock /></Guard>} />
          <Route path="/expiry" element={<Guard perm="stock_view"><Expiry /></Guard>} />
          <Route path="/medicines" element={<Guard perm="stock_view"><Medicines /></Guard>} />
          <Route path="/parties" element={<Guard perm="billing"><Parties /></Guard>} />
          <Route path="/reports" element={<Guard perm="reports"><Reports /></Guard>} />
          <Route path="/purchase-orders" element={<Guard perm="purchase_order"><PurchaseOrders /></Guard>} />
          <Route path="/gst" element={<Guard perm="gst"><Gst /></Guard>} />
          <Route path="/accounts" element={<Guard perm="accounts"><Accounts /></Guard>} />
          <Route path="/orders" element={<Guard perm="online_orders"><Orders /></Guard>} />
          <Route path="/labels" element={<Guard perm="stock_view"><Labels /></Guard>} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to={home} replace />} />
        </>}
      </Routes>
    </Layout>
  )
}
