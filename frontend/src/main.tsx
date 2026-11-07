import { StrictMode } from "react"
import { createRoot } from "react-dom/client"
import RootRouter from "./RootRouter"
import "./index.css"

function Main() {
  return (
    <StrictMode>
      <RootRouter />
    </StrictMode>
  )
}

const rootElement = document.getElementById("root")

if (rootElement) {
  createRoot(rootElement).render(<Main />)
}
