import { AnimatePresence, motion, useIsPresent } from "framer-motion"
import { useEffect, useRef, type ReactNode } from "react"
import { Button, Dialog, Modal, ModalOverlay } from "react-aria-components"
import ChevronDownIcon from "../../assets/icons/chevron-down.svg?react"
import TelegramBackButtonController from "../TelegramBackButton/TelegramBackButtonController"
import styles from "./FullScreenSheet.module.css"

type FullScreenSheetProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  children: ReactNode
  footer?: ReactNode
  covered?: boolean
  overlay?: ReactNode
}

const MotionModalOverlay = motion.create(ModalOverlay)

// Показывает полноэкранный лист с фиксированной шапкой.
export default function FullScreenSheet({ open, ...props }: FullScreenSheetProps) {
  return <AnimatePresence>{open && <AnimatedSheet {...props} />}</AnimatePresence>
}

// Рисует лист и сохраняет его на время закрывающей анимации.
function AnimatedSheet({ onOpenChange, title, children, footer, covered, overlay }: Omit<FullScreenSheetProps, "open">) {
  const isPresent = useIsPresent()
  const closing = useRef(false)

  // Сбрасывает блокировку закрытия после появления листа.
  useEffect(function resetClosing() {
    if (isPresent) closing.current = false
  }, [isPresent])

  // Закрывает только верхний открытый лист.
  function closeSheet() {
    if (!isPresent || covered || closing.current) return
    closing.current = true
    onOpenChange(false)
  }

  // Передаёт React Aria запрос закрытия.
  function changeOpen(isOpen: boolean) {
    if (!isOpen) closeSheet()
  }

  return (
    <MotionModalOverlay isOpen isDismissable={!covered} isKeyboardDismissDisabled={covered} onOpenChange={changeOpen}
      className={covered ? `${styles.overlay} ${styles.covered}` : styles.overlay}
      initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={{ duration: 0.25 }}>
      <Modal className={styles.modal}>
        <motion.div className={styles.sheet}
          initial={{ y: "100%" }} animate={{ y: 0 }} exit={{ y: "100%" }} transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}>
          <Dialog aria-label={title} className={styles.dialog} inert={!isPresent || covered} aria-hidden={covered || undefined}>
            {isPresent && !covered && <TelegramBackButtonController onBack={closeSheet} />}
            <header className={styles.header}>
              <Button className={styles.back} aria-label="Закрыть" onPress={closeSheet}>
                <ChevronDownIcon aria-hidden="true" />
              </Button>
              <div className={styles.title} role="heading" aria-level={1}>{title}</div>
            </header>
            <div className={styles.body}>{children}</div>
            {footer}
          </Dialog>
        </motion.div>
        {overlay}
      </Modal>
    </MotionModalOverlay>
  )
}
