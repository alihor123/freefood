import { AnimatePresence, motion, useIsPresent, useReducedMotion } from 'framer-motion'
import { useState, type ReactNode } from 'react'
import { useLocation, useOutlet } from 'react-router-dom'
import CityPicker from '../../components/CityPicker'
import FullScreenSheet from '../../components/FullScreenSheet/FullScreenSheet'
import FavoriteLocationsPicker from '../../components/FavoriteLocations/FavoriteLocationsPicker'
import { useCity } from '../../contexts/CityContext'
import Footer from './Footer/Footer'
import styles from './AppLayout.module.css'

const tabs = ["/", "/tracking", "/profile"]

// Выходящий экран получает направление от AnimatePresence уже после смены вкладки.
const slide = {
  enter: (direction: number) => ({ x: direction * 100 + "%" }),
  center: { x: "0%" },
  exit: (direction: number) => ({ x: direction * -100 + "%" })
}

// Собирает страницу приложения, область маршрутов и нижнюю навигацию.
export default function AppLayout() {
  const location = useLocation()
  const outlet = useOutlet()
  const routeKey = location.pathname
  const tab = tabs.indexOf(routeKey)
  // Запоминаем только направление. Переход через вкладку тоже занимает один экран.
  const [transition, setTransition] = useState({ tab, direction: 0 })
  if (tab !== transition.tab) {
    setTransition({ tab, direction: Math.sign(tab - transition.tab) })
  }
  const direction = transition.direction
  const { pickerOpen, setPickerOpen, favoritesOpen, setFavoritesOpen, city, refreshFavorites } = useCity()

  return (
    <div className={styles.app}>
      <main className={styles.main}>
        <div className={styles.content}>
          <AnimatePresence initial={false} mode="sync" custom={direction}>
            <RoutePane key={routeKey} outlet={outlet} direction={direction} />
          </AnimatePresence>
        </div>
      </main>
      <Footer />
      <CityPicker open={pickerOpen} onOpenChange={setPickerOpen} />
      <FullScreenSheet open={favoritesOpen} onOpenChange={setFavoritesOpen} title="Мои магазины">
        {city && <FavoriteLocationsPicker cityId={city.id} onPersistedChange={refreshFavorites} />}
      </FullScreenSheet>
    </div>
  )
}

type RoutePaneProps = {
  outlet: ReactNode
  direction: number
}

// Показывает текущий маршрут с переходом между страницами.
function RoutePane({ outlet, direction }: RoutePaneProps) {
  const isPresent = useIsPresent()
  const reducedMotion = useReducedMotion()

  return (
    <motion.section
      className={styles.routePane}
      custom={direction}
      variants={slide}
      initial="enter"
      animate="center"
      exit="exit"
      inert={!isPresent}
      data-exiting={!isPresent || undefined}
      transition={{ duration: reducedMotion ? 0 : 0.28, ease: [0.22, 1, 0.36, 1] }}
    >
      {outlet}
    </motion.section>
  )
}
