import path from 'node:path'
import { defineConfig } from 'vite'

const here = (relative) => path.resolve(import.meta.dirname, relative)

export default defineConfig({
  base: './', // Django serves the files under hashed names, so they refer to each other relatively
  publicDir: false,
  build: {
    // Where Django looks for the app's static files. Git ignores it, and the Docker image builds its own.
    outDir: here('../../webapp/herodotus/static/herodotus'),
    emptyOutDir: true,
    sourcemap: true,
    minify: false,
    cssCodeSplit: false, // One CSS file
    rollupOptions: {
      input: here('src/app/main.ts'),
      output: {
        codeSplitting: false, // One JS file
        entryFileNames: 'timeline.js',
        assetFileNames: ({ names }) => (names.some((name) => name.endsWith('.css')) ? 'timeline.css' : 'fonts/[name]-[hash][extname]')
      }
    }
  },
  resolve: {
    alias: {
      '@': here('src'),
      '@app': here('src/app'),
      '@styles': here('src/styles'),
      '@assets': here('src/assets')
    }
  }
})
