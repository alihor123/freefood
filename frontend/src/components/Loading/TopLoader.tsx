import { motion, useReducedMotion } from "framer-motion"
import Spinner from "../../assets/icons/spinner.svg?react"
import styles from "./Loading.module.css"

// Показывает индикатор, который выезжает из-под верхней панели.
export default function TopLoader() {
  const reducedMotion = useReducedMotion()
  const hidden = { y: reducedMotion ? 0 : -36, opacity: 0 }
  return (
    <motion.div className={styles.topShell} role="status" aria-label="Загружаем товары"
      initial={hidden} animate={{ y: 6, opacity: 1 }} exit={hidden}
      transition={{ duration: reducedMotion ? 0 : 0.22, ease: "easeOut" }}>
      <Spinner className={styles.bottomSpinner} aria-hidden="true" />
    </motion.div>
  )
}
