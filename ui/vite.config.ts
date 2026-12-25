import { defineConfig } from 'vite'
import tailwindcss from '@tailwindcss/vite'
import { fileURLToPath } from 'node:url'
export default defineConfig({
  resolve:{alias:{'@':fileURLToPath(new URL('./src',import.meta.url))}},
  plugins:[tailwindcss()],
  build:{outDir:'../desktop/site', emptyOutDir:true, sourcemap:false, chunkSizeWarningLimit:1800}
})
