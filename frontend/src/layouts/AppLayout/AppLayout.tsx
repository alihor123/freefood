import { AnimatePresence, motion, useIsPresent } from 'framer-motion'
import type { ReactNode } from 'react'
import { useLocation, useOutlet } from 'react-router-dom'
import CityPicker from '../../components/CityPicker'
import FullScreenSheet from '../../components/FullScreenSheet/FullScreenSheet'
import FavoriteLocationsPicker from '../../components/FavoriteLocations/FavoriteLocationsPicker'
import { useCity } from '../../contexts/CityContext'
import { useAuth } from '../../contexts/AuthContext'
import { useVkLayoutDiagnostics } from '../../hooks/useVkLayoutDiagnostics'
import Footer from './Footer/Footer'
import styles from './AppLayout.module.css'

// Собирает страницу приложения, область маршрутов и нижнюю навигацию.
export default function AppLayout() {
  const location = useLocation()
  const outlet = useOutlet()
  const routeKey = location.pathname
  const { pickerOpen, setPickerOpen, favoritesOpen, setFavoritesOpen, city, refreshFavorites } = useCity()
  const { user } = useAuth()
  useVkLayoutDiagnostics(user)

  return (
    <div className={styles.app} data-layout-app>
      <main className={styles.main}>
        <div className={styles.content}>
          <AnimatePresence initial={false} mode="sync">
            <RoutePane key={routeKey} outlet={outlet} />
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
}

// Показывает текущий маршрут с переходом между страницами.
function RoutePane({ outlet }: RoutePaneProps) {
  const isPresent = useIsPresent()

  return (
    <motion.section
      className={styles.routePane}
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{
        opacity: [1, 1, 0],
        transition: { duration: 0.29, times: [0, 0.99, 1], ease: "linear" },
      }}
      inert={!isPresent}
      data-exiting={!isPresent || undefined}
      transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
    >
      {outlet}
    </motion.section>
  )
}
