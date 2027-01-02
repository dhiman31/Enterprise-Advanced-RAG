import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const apiTarget = env.VITE_PROXY_TARGET || 'http://127.0.0.1:8000';
  const apiBaseUrl = (env.VITE_API_BASE_URL || '').trim();

  if (mode === 'production') {
    if (!apiBaseUrl) {
      throw new Error(
        'VITE_API_BASE_URL is required for production builds. Set it to your HTTPS FastAPI backend origin.',
      );
    }

    let parsedApiUrl;
    try {
      parsedApiUrl = new URL(apiBaseUrl);
    } catch {
      throw new Error('VITE_API_BASE_URL must be an absolute HTTPS URL, e.g. https://your-api.run.app.');
    }

    if (parsedApiUrl.protocol !== 'https:' || parsedApiUrl.username || parsedApiUrl.password) {
      throw new Error('VITE_API_BASE_URL must use HTTPS and must not contain embedded credentials.');
    }
    if (parsedApiUrl.pathname !== '/' || parsedApiUrl.search || parsedApiUrl.hash) {
      throw new Error('VITE_API_BASE_URL must be the backend origin only, without a path, query, or hash.');
    }
  }

  return {
    plugins: [react()],
    server: {
      host: '127.0.0.1',
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': { target: apiTarget, changeOrigin: true },
        '/health': { target: apiTarget, changeOrigin: true },
      },
    },
    build: {
      sourcemap: false,
    },
  };
});
