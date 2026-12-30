import { useCallback, useEffect, useMemo, useState, type ReactNode } from 'react'
import { brandApi, type BrandInfo } from '../services/api'
import { BRAND_SYSTEM_NAME, formatDisplayTitle } from '../utils/brand'
import { BrandContext, DEFAULT_BRAND_INFO, type BrandContextValue } from '../hooks/useBrand'

export default function BrandProvider({ children }: { children: ReactNode }) {
  const [brand, setBrand] = useState<BrandInfo>(DEFAULT_BRAND_INFO)

  const apply = useCallback((next: BrandInfo) => {
    const customerName = typeof next.customerName === 'string' ? next.customerName : ''
    setBrand({
      customerName,
      logoUrl: next.logoUrl || '',
      displayTitle: next.displayTitle || formatDisplayTitle(customerName),
    })
  }, [])

  const refresh = useCallback(async () => {
    try {
      const next = await brandApi.get()
      apply(next)
    } catch {
      // Brand endpoint may be unavailable offline; keep the last known/default brand.
    }
  }, [apply])

  useEffect(() => {
    void refresh()
  }, [refresh])

  useEffect(() => {
    document.title = brand.displayTitle
    return () => {
      document.title = BRAND_SYSTEM_NAME
    }
  }, [brand.displayTitle])

  const value = useMemo<BrandContextValue>(() => ({ brand, refresh, apply }), [brand, refresh, apply])

  return <BrandContext.Provider value={value}>{children}</BrandContext.Provider>
}
