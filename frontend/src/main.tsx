import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { App } from './App'
import { client } from './client/client.gen'
import { LoginPage } from './components/LoginPage'
import { apiBase, configureApi, publicAccess } from './lib/api'
import './styles.css'

const root = document.getElementById('root')
if (!root) throw new Error('index.html has no #root element')

// On the Vercel deployment the API lives on another origin behind basic auth (design §17.6).
const base = apiBase()
const open = publicAccess()
configureApi(client, base, undefined, { publicAccess: open })
const signingIn = base !== null && !open && window.location.pathname === '/login'

createRoot(root).render(<StrictMode>{signingIn ? <LoginPage /> : <App />}</StrictMode>)
