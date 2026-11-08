import { useEffect, useState } from "react"

// Показывает загрузку, только если запрос длится дольше заданной паузы.
export function useDelayedLoading(isLoading: boolean, delay = 200) {
  const [isVisible, setIsVisible] = useState(false)

  useEffect(function delayLoadingIndicator() {
    if (!isLoading) {
      setIsVisible(false)
      return
    }

    const timer = window.setTimeout(() => setIsVisible(true), delay)
    return () => window.clearTimeout(timer)
  }, [delay, isLoading])

  return isLoading && isVisible
}
