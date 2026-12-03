import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { api, getShopId, getToken, setShopId, setToken } from './api'

const AuthCtx = createContext(null)

export function AuthProvider({ children }) {
  const [profile, setProfile] = useState(null)
  const [loading, setLoading] = useState(!!getToken())

  const refresh = useCallback(async () => {
    if (!getToken()) { setProfile(null); setLoading(false); return }
    try {
      const p = await api.get('/api/auth/me')
      setProfile(p)
    } catch {
      setProfile(null)
    } finally { setLoading(false) }
  }, [])

  useEffect(() => { refresh() }, [refresh])
  useEffect(() => {
    const onLogout = () => setProfile(null)
    window.addEventListener('rn-logout', onLogout)
    return () => window.removeEventListener('rn-logout', onLogout)
  }, [])

  const login = async (username, password) => {
    const res = await api.post('/api/auth/login', { username, password })
    setToken(res.token)
    if (res.user.role !== 'SUPER_ADMIN') setShopId(null)
    setProfile(res)
    return res
  }
  const logout = () => { setToken(null); setShopId(null); setProfile(null) }
  const selectShop = async (shopId) => { setShopId(shopId); await refresh() }

  const can = (perm) => {
    const perms = profile?.permissions || []
    return perms.includes('*') || perms.includes(perm)
  }

  const has = (feature) => !profile?.features || profile.features.includes(feature) || profile?.user?.role === 'SUPER_ADMIN'

  return (
    <AuthCtx.Provider value={{ profile, loading, login, logout, refresh, can, has, selectShop,
      user: profile?.user, shop: profile?.shop, isSuper: profile?.user?.role === 'SUPER_ADMIN',
      mode: profile?.mode, activeShopId: profile?.shop?.id || getShopId() }}>
      {children}
    </AuthCtx.Provider>
  )
}

export const useAuth = () => useContext(AuthCtx)
