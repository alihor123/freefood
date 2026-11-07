import { useRef, type ReactNode } from "react"
import * as Dialog from "@radix-ui/react-dialog"
import CloseIcon from "../../assets/icons/close.svg?react"
import styles from "./BottomSheet.module.css"

type BottomSheetProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  children: ReactNode
}

export default function BottomSheet({ open, onOpenChange, title, children }: BottomSheetProps) {
  const trigger = useRef<HTMLElement | null>(null)
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className={styles.overlay} />
        <Dialog.Content
          className={styles.sheet}
          aria-describedby={undefined}
          onPointerDownOutside={(event) => event.preventDefault()}
          onOpenAutoFocus={() => {
            trigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
          }}
          onCloseAutoFocus={(event) => {
            if (!trigger.current?.isConnected) return
            event.preventDefault()
            trigger.current.focus()
          }}
        >
          <div className={styles.handle} aria-hidden="true" />
          <div className={styles.header}>
            <Dialog.Title asChild>
              <div className={styles.title} role="heading" aria-level={2}>{title}</div>
            </Dialog.Title>
            <Dialog.Close className={styles.close} aria-label="Закрыть">
              <CloseIcon className={styles.icon} aria-hidden="true" />
            </Dialog.Close>
          </div>
          <div className={styles.body}>{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
