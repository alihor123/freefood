import { Outlet } from 'react-router-dom'
import Footer from './Footer/Footer'
import styles from './AppLayout.module.css'

export default function AppLayout() {
  return (
    <div className={styles.app}>
      <main className={styles.main}>
        <Outlet />
      </main>
      <Footer />
    </div>
  )
}
