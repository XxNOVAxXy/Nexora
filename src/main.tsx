import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { createBrowserRouter, RouterProvider } from 'react-router-dom'
import './index.css'
import App from './App'
import { ProveedorAcceso } from './Acceso'
import { instalarSesionEnFetch } from './services/sesionFetch'

// La cookie de sesión viaja en cada llamada a la API; un 401 por falta de sesión muestra el login.
instalarSesionEnFetch()

// Router de datos: necesario para useBlocker (aviso de cambios sin guardar al navegar).
// Una sola ruta comodín; las rutas siguen declaradas con <Routes> dentro de App.
const router = createBrowserRouter([{ path: '*', element: <ProveedorAcceso><App /></ProveedorAcceso> }])

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
)
