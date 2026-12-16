import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import Manager from './Manager'
import Overlay from './Overlay'
import './styles.css'

const isManager = location.hash.startsWith('#manager')
document.body.classList.add(isManager ? 'manager-body' : 'overlay-body')

createRoot(document.getElementById('root')!).render(<StrictMode>{isManager ? <Manager /> : <Overlay />}</StrictMode>)
