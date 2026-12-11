import { createRoot } from 'react-dom/client';
import { ConciergeClient } from './ConciergeClient';
import { App } from './App';
import { SpaceProvider } from './context';
import './styles.css';

createRoot(document.getElementById('root')!).render(location.pathname === '/concierge-client' ? <ConciergeClient /> : <SpaceProvider><App /></SpaceProvider>);
