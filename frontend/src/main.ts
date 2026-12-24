import { mount } from 'svelte';
import './app.css';
import App from './App.svelte';

const target = document.getElementById('app');
if (!target) {
  throw new Error('Falta el elemento #app en index.html');
}

mount(App, { target });

// Solo en el build: el servidor de desarrollo de Vite no lleva service worker.
if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  navigator.serviceWorker.register('/sw.js').catch((error) => {
    console.warn('No se pudo registrar el service worker', error);
  });
}
