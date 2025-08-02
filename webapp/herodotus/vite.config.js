import { defineConfig } from 'vite';
import { resolve } from 'path';

export default defineConfig({
  root: 'src',
  build: {
    outDir: '../static/herodotus/js',
    emptyOutDir: true,
    lib: {
      entry: resolve(__dirname, 'src/main.ts'),
      name: 'Timeline',
      fileName: 'timeline',
      formats: ['es']
    },
    rollupOptions: {
      output: {
        exports: 'named'
      }
    },
    sourcemap: true,
    minify: false // Disable minification for now to avoid terser dependency
  },
  server: {
    proxy: {
      // Proxy Django API calls during development
      '/herodotus/api': {
        target: 'http://localhost:8000',
        changeOrigin: true
      }
    }
  }
});