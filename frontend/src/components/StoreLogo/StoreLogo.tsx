import { useState } from "react"
import magnitLogo from "../../assets/magnit.svg?inline"
import lentaLogo from "../../assets/lenta.svg?inline"
import monetkaLogo from "../../assets/monetka.svg?inline"
import pyaterochkaLogo from "../../assets/pyaterochka.svg?inline"
import perekrestokLogo from "../../assets/perekrestok.svg?inline"
import styles from "./StoreLogo.module.css"

type StoreLogoProps = {
  code?: string | null
  name?: string | null
  logoUrl?: string | null
  className?: string
}

const brands: Record<string, { name: string, logo: string }> = {
  magnit: { name: "Магнит", logo: magnitLogo },
  lenta: { name: "Лента", logo: lentaLogo },
  monetka: { name: "Монетка", logo: monetkaLogo },
  pyaterochka: { name: "Пятёрочка", logo: pyaterochkaLogo },
  perekrestok: { name: "Перекрёсток", logo: perekrestokLogo }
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
  return match?.[1]
}

// SVG встроены в сборку. Для новой сети можно передать ссылку с сервера.
export default function StoreLogo({ code, name, logoUrl, className }: StoreLogoProps) {
  // При ошибке загрузки возвращаемся к локальному логотипу.
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const src = logoUrl && logoUrl !== failedUrl ? logoUrl : resolveBrand(code, name)?.logo

  if (!src) {
    return (
      <span className={`${styles.initials} ${className ?? ""}`} aria-hidden="true">
        {name?.trim().charAt(0).toLocaleUpperCase("ru") || "М"}
      </span>
    )
  }

  return (
    <img
      className={`${styles.logo} ${className ?? ""}`}
      alt=""
      src={src}
      onError={() => setFailedUrl(src)}
    />
  )
}
