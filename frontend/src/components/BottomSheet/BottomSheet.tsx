import { useEffect, useRef, type ReactNode } from "react"
import { animate, AnimatePresence, motion, useIsPresent, useMotionValue, useReducedMotion, type PanInfo } from "framer-motion"
import { Button, Dialog, Modal, ModalOverlay } from "react-aria-components"
import CloseIcon from "../../assets/icons/close.svg?react"
import TelegramBackButtonController from "../TelegramBackButton/TelegramBackButtonController"
import styles from "./BottomSheet.module.css"

type BottomSheetProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  children: ReactNode
  footer?: ReactNode
  size?: "tall"
  covered?: boolean
  overlay?: ReactNode
}

const MotionModalOverlay = motion.create(ModalOverlay)

// Показывает шторку и сохраняет её на время анимации закрытия.
export default function BottomSheet({ open, ...props }: BottomSheetProps) {
  return <AnimatePresence>{open && <AnimatedSheet {...props} />}</AnimatePresence>
}

// Рисует лист и обрабатывает его жесты закрытия.
function AnimatedSheet({ onOpenChange, title, children, footer, size, covered, overlay }: Omit<BottomSheetProps, "open">) {
  const prefersReducedMotion = useReducedMotion()
  const isPresent = useIsPresent()
  const closing = useRef(false)
  const offsetY = useMotionValue(0)
  const hiddenOffset = prefersReducedMotion ? 0 : window.innerHeight

  // Сбрасывает блокировку закрытия после завершения анимации выхода.
  useEffect(function resetClosing() {
    if (isPresent) closing.current = false
  }, [isPresent])

  // Закрывает лист только пока он присутствует.
  function closeSheet() {
    if (!isPresent || covered || closing.current) return
    closing.current = true
    onOpenChange(false)
  }

  // Передаёт запрос React Aria на закрытие листа.
  function changeOpen(isOpen: boolean) {
    if (!isOpen) closeSheet()
  }

  // Сдвигает лист вниз вслед за пальцем.
  function moveHandle(_: PointerEvent, info: PanInfo) {
    if (isPresent && !covered && !closing.current) offsetY.set(Math.max(0, info.offset.y))
  }

  // Закрывает лист при сильном жесте или возвращает его на место.
  function releaseHandle(event: PointerEvent, info: PanInfo) {
    if (!isPresent || covered || closing.current) return

    const movedFar = info.offset.y > 90
    const flickedDown = info.offset.y > 24 && info.velocity.y > 700
    if (event.type !== "pointercancel" && (movedFar || flickedDown)) {
      closeSheet()
      return
    }

    if (prefersReducedMotion) offsetY.set(0)
    else animate(offsetY, 0, { type: "spring", stiffness: 450, damping: 38 })
  }

  return (
    <MotionModalOverlay
      isOpen
      isDismissable={!covered}
      isKeyboardDismissDisabled={covered}
      onOpenChange={changeOpen}
      className={covered ? `${styles.overlay} ${styles.covered}` : styles.overlay}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: prefersReducedMotion ? 0 : 0.25 }}
    >
      <Modal className={styles.modal}>
        <motion.div
          className={`${styles.sheet} ${size === "tall" ? styles.tall : ""}`}
          inert={!isPresent || covered}
          aria-hidden={covered || undefined}
          style={{ y: offsetY }}
          initial={{ y: hiddenOffset }}
          animate={{ y: 0 }}
          exit={{ y: hiddenOffset }}
          transition={{ duration: prefersReducedMotion ? 0 : 0.3, ease: [0.22, 1, 0.36, 1] }}
        >
          <Dialog aria-label={title} className={styles.dialog}>
            {isPresent && !covered && <TelegramBackButtonController onBack={closeSheet} />}
            <motion.div className={styles.handleArea} onPan={moveHandle} onPanEnd={releaseHandle}>
              <div className={styles.handle} aria-hidden="true" />
            </motion.div>
            <div className={styles.header}>
              <div className={styles.title} role="heading" aria-level={2}>{title}</div>
              <Button className={styles.close} aria-label="Закрыть" onPress={closeSheet}>
                <CloseIcon className={styles.icon} aria-hidden="true" />
              </Button>
            </div>
            <div className={styles.body}>{children}</div>
            {footer}
            {overlay}
          </Dialog>
        </motion.div>
      </Modal>
    </MotionModalOverlay>
  )
}
