import { useEffect, useState } from 'react'
import { useBrand } from '../hooks/useBrand'

interface BrandLogoProps {
  sizeClass?: string
}

export function BrandTitle({ className }: { className?: string }) {
  const { brand } = useBrand()
  return <span className={className}>{brand.displayTitle}</span>
}

export default function BrandLogo({ sizeClass = 'size-8' }: BrandLogoProps) {
  const { brand } = useBrand()
  const [imageFailed, setImageFailed] = useState(false)

  useEffect(() => {
    setImageFailed(false)
  }, [brand.logoUrl])

  if (brand.logoUrl && !imageFailed) {
    return (
      <div className={`${sizeClass} shrink-0`}>
        <img
          src={brand.logoUrl}
          alt={brand.displayTitle}
          className="size-full object-contain rounded-lg bg-white shadow-sm"
          onError={() => setImageFailed(true)}
        />
      </div>
    )
  }

  const iconSizeClass = sizeClass === 'size-12' || sizeClass === 'size-16' ? 'text-2xl' : 'text-xl'
  return (
    <div className={`${sizeClass} bg-primary rounded-lg flex items-center justify-center shadow-lg shadow-primary/20 shrink-0`}>
      <span className={`material-symbols-outlined text-white ${iconSizeClass}`}>blur_on</span>
    </div>
  )
}
