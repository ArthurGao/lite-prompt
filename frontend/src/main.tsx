import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { client } from './client/client.gen'
import { LoginPage } from './components/LoginPage'
import { apiBase, configureApi } from './lib/api'
import './styles.css'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root element')

// On the Vercel deployment the API lives on another origin behind basic auth (design §17.6).
const base = apiBase()
configureApi(client, base)
const signingIn = base !== null && window.location.pathname === '/login'

createRoot(root).render(<StrictMode>{signingIn ? <LoginPage /> : <App />}</StrictMode>)
