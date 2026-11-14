import { useEffect, useRef } from "react"
import { Api } from "../services/api"
import type { AuthUser } from "../services/authSchema"

const diagnosticUserId = 479080588

// Один раз отправляет числовые размеры футера тестового VK-профиля.
export function useVkLayoutDiagnostics(user: AuthUser | null) {
  const sent = useRef(false)

  useEffect(function sendVkLayoutDiagnostics() {
    if (user?.platform !== "vk" || user.external_id !== diagnosticUserId || sent.current) return
    const timer = window.setTimeout(async function collectVkLayout() {
      if (sent.current) return
      sent.current = true
      const app = document.querySelector<HTMLElement>("[data-layout-app]")
      const footer = document.querySelector<HTMLElement>("[data-layout-footer]")
      if (!app || !footer) return

      const footerRect = footer.getBoundingClientRect()
      const safeAreaProbe = document.createElement("div")
      safeAreaProbe.style.cssText = "position:fixed;visibility:hidden;padding-bottom:var(--app-safe-area-bottom)"
      document.body.appendChild(safeAreaProbe)
      const safeBottom = Number.parseFloat(getComputedStyle(safeAreaProbe).paddingBottom) || 0
      safeAreaProbe.remove()

      const values = {
        inner_height: window.innerHeight,
        client_height: document.documentElement.clientHeight,
        visual_height: window.visualViewport?.height ?? 0,
        screen_height: window.screen.height,
        dpr: window.devicePixelRatio,
        app_height: app.getBoundingClientRect().height,
        footer_top: footerRect.top,
        footer_bottom: footerRect.bottom,
        footer_padding_bottom: Number.parseFloat(getComputedStyle(footer).paddingBottom) || 0,
        vk_bottom: Number.parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--vk-safe-area-bottom")) || 0,
        safe_bottom: safeBottom
      }

      try {
        await Api.fetchPost("/api/auth/vk-layout-diagnostics", values)
      } catch {
        // Диагностика не влияет на работу приложения.
      }
    }, 1000)

    return function cancelVkLayoutDiagnostics() {
      window.clearTimeout(timer)
    }
  }, [user?.external_id, user?.platform])
}
