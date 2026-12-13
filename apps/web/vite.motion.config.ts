import {defineConfig} from 'vite';
import {fileURLToPath} from 'node:url';

export default defineConfig({build:{emptyOutDir:false,outDir:'dist/motion-host',
  lib:{entry:fileURLToPath(new URL('./src/motion/hostEntry.ts',import.meta.url)),name:'OpenDirectorMotionHost',formats:['iife'],fileName:()=> 'motion-host.js'},
  copyPublicDir:false}});
