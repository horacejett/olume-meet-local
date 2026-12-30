import { createContext, useContext } from 'react'
import type { BrandInfo } from '../services/api'
import { BRAND_SYSTEM_NAME } from '../utils/brand'

export const DEFAULT_BRAND_INFO: BrandInfo = {
  customerName: '',
  logoUrl: '',
  displayTitle: BRAND_SYSTEM_NAME,
}

export interface BrandContextValue {
  brand: BrandInfo
  refresh: () => Promise<void>
  apply: (next: BrandInfo) => void
}

export const BrandContext = createContext<BrandContextValue>({
  brand: DEFAULT_BRAND_INFO,
  refresh: async () => undefined,
  apply: () => undefined,
})

export function useBrand() {
  return useContext(BrandContext)
}
