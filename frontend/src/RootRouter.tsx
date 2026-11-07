import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom"
import AppLayout from "./layouts/AppLayout/AppLayout"
import CatalogPage from "./pages/CatalogPage/CatalogPage"
import ProductPage from "./pages/ProductPage/ProductPage"
import ProfilePage from "./pages/ProfilePage/ProfilePage"
import TrackingPage from "./pages/TrackingPage/TrackingPage"

export default function RootRouter() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppLayout />}>
          <Route path="/" element={<CatalogPage />} />
          <Route path="/products/:productId" element={<ProductPage />} />
          <Route path="/tracking" element={<TrackingPage />} />
          <Route path="/profile" element={<ProfilePage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}
