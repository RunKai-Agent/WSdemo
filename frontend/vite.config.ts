import { defineConfig } from 'vite';
export default defineConfig({ base:'/workspace/', build:{sourcemap:false,outDir:'dist',emptyOutDir:true}, server:{proxy:{'/api':'http://127.0.0.1:8765'}} });
