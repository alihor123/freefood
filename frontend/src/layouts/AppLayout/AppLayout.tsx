import { AnimatePresence, motion, useIsPresent, useReducedMotion } from 'framer-motion'
import type { ReactNode } from 'react'
import { useLocation, useOutlet } from 'react-router-dom'
import CityPicker from '../../components/CityPicker'
import { useCity } from '../../contexts/CityContext'
import Footer from './Footer/Footer'
import styles from './AppLayout.module.css'

// Собирает страницу приложения, область маршрутов и нижнюю навигацию.
export default function AppLayout() {
  const location = useLocation()
  const reduceMotion = useReducedMotion()
  const outlet = useOutlet()
  const routeKey = location.pathname
  const { pickerOpen, setPickerOpen } = useCity()

  return (
    <div className={styles.app}>
      <main className={styles.main}>
        <div className={styles.content}>
          <AnimatePresence initial={false} mode="sync">
            <RoutePane key={routeKey} outlet={outlet} reduceMotion={reduceMotion} />
          </AnimatePresence>
        </div>
      </main>
      <Footer />
      <CityPicker open={pickerOpen} onOpenChange={setPickerOpen} />
    </div>
  )
}

type RoutePaneProps = {
  outlet: ReactNode
  reduceMotion: boolean | null
}

// Показывает текущий маршрут с переходом между страницами.
function RoutePane({ outlet, reduceMotion }: RoutePaneProps) {
  const isPresent = useIsPresent()

  return (
    <motion.section
      className={styles.routePane}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{
        opacity: [1, 1, 0],
        transition: { duration: reduceMotion ? 0 : 0.29, times: [0, 0.99, 1], ease: "linear" },
      }}
      inert={!isPresent}
      data-exiting={!isPresent || undefined}
      transition={{ duration: reduceMotion ? 0 : 0.24, ease: [0.22, 1, 0.36, 1] }}
    >
      {outlet}
    </motion.section>
  )
}
