const relativeTime = new Intl.RelativeTimeFormat("ru-RU", { numeric: "always" })

// Показывает, сколько времени прошло с указанного момента.
export function formatRelativeTime(value: string): string {
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) return ""

  const minutes = Math.floor((Date.now() - timestamp) / 60_000)
  if (minutes < 1) return "только что"
  if (minutes < 60) return relativeTime.format(-minutes, "minute")

  const hours = Math.floor(minutes / 60)
  if (hours < 24) return relativeTime.format(-hours, "hour")
  return relativeTime.format(-Math.floor(hours / 24), "day")
}
