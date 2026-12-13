import {defineConfig} from 'vite';
import react from '@vitejs/plugin-react';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {playbackEvidence} from './playbackEvidencePlugin.ts';
const root=fileURLToPath(new URL('../../../',import.meta.url));
const development=fileURLToPath(new URL('.',import.meta.url));
const applicationVersion=JSON.parse(readFileSync(root+'apps/harmony/AppScope/app.json5','utf8')).app.versionName;
export default defineConfig({root:development,define:{__OPENDIRECTOR_MEDIA_VERSION__:JSON.stringify(applicationVersion),__OPENDIRECTOR_MEDIA_DIAGNOSTICS__:true},plugins:[playbackEvidence(root),react()],base:'/media-check/',build:{outDir:root+'.local/harmony-4a/web-build',emptyOutDir:true,rolldownOptions:{input:development+'media-check.html',output:{codeSplitting:false,entryFileNames:'media-check.js',assetFileNames:'media-check.[ext]'}}}});
