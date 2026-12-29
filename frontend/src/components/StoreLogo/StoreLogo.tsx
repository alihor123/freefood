import { useState } from "react"
import MagnitLogo from "../../assets/magnit.svg?react"
import styles from "./StoreLogo.module.css"

type StoreLogoProps = {
  code?: string | null
  name?: string | null
  logoUrl?: string | null
  className?: string
}

const brands: Record<string, { name: string, initials: string, color: string }> = {
  magnit: { name: "Магнит", initials: "М", color: "#e51f2a" },
  lenta: { name: "Лента", initials: "Л", color: "#1768ac" },
  monetka: { name: "Монетка", initials: "М", color: "#1681b8" },
  pyaterochka: { name: "Пятёрочка", initials: "5", color: "#078b50" },
  perekrestok: { name: "Перекрёсток", initials: "П", color: "#079b58" }
}

// Находит бренд по коду или русскому названию сети.
function resolveBrand(code?: string | null, name?: string | null) {
  const key = code?.toLocaleLowerCase("ru")
  if (key && brands[key]) return brands[key]
  const normalizedName = name?.toLocaleLowerCase("ru") ?? ""
  const match = Object.entries(brands).find(([brandCode, brand]) =>
    normalizedName.includes(brandCode)
    || normalizedName.includes(brand.name.toLocaleLowerCase("ru"))
    || (brandCode === "pyaterochka" && normalizedName.includes("пятероч"))
    || (brandCode === "perekrestok" && normalizedName.includes("перекрест"))
  )
  if (match) return match[1]
  return { name: name ?? "Магазин", initials: name?.trim().charAt(0).toLocaleUpperCase("ru") || "М", color: "#65717f" }
}

// Показывает логотип сети или цветной знак с инициалами.
export default function StoreLogo({ code, name, logoUrl, className }: StoreLogoProps) {
  // Запоминает ссылку, если сервер прислал недоступный логотип.
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const brand = resolveBrand(code, name)
  const showImage = Boolean(logoUrl && failedUrl !== logoUrl)

  if (!showImage && brand === brands.magnit) {
    return <MagnitLogo className={className ?? styles.logo} aria-hidden="true" />
  }

  return (
    <span className={`${styles.logo} ${className ?? ""}`} aria-hidden="true">
      {showImage
        ? <img className={styles.image} src={logoUrl ?? undefined} alt="" onError={() => setFailedUrl(logoUrl ?? "")} />
        : <span className={styles.initials} style={{ backgroundColor: brand.color }}>{brand.initials}</span>}
    </span>
  )
}
