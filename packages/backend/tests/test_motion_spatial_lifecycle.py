"""Actual WebGL loss/rebuild and application-owned resource release."""
import json
import os
from pathlib import Path
import subprocess
from playwright.sync_api import sync_playwright
from opendirector_backend.modules.motion.program import compile_program
from tests.support.spatial_samples import sample

ROOT=Path(__file__).resolve().parents[3]


def test_shader_context_rebuild_reproduces_frame_and_second_loss_is_bounded(tmp_path):
    artifact=tmp_path/'spatial-test.js'
    js="""import {build} from 'vite';import {writeFileSync} from 'node:fs';
const result=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,
lib:{entry:'apps/web/src/motion/spatialRenderer.ts',name:'SpatialTest',formats:['iife']}}});
writeFileSync(process.argv[1],(Array.isArray(result)?result[0]:result).output.find(c=>c.type==='chunk').code);"""
    subprocess.run(['node','--input-type=module','-e',js,str(artifact)],cwd=ROOT,check=True,capture_output=True)
    program=compile_program(sample('shader'))
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ['CHROMIUM_PATH'],chromium_sandbox=False)
        try:
            page=browser.new_page();page.goto((ROOT/'apps/web/dist/motion-host/index.html').as_uri())
            page.add_script_tag(content=artifact.read_text())
            result=page.evaluate("""async program=>{
              const engine=SpatialTest.createSpatialRenderer(program,new Map());
              const pixels=()=>Array.from(engine.draw('world',90,640,360).getContext('2d').getImageData(0,0,640,360).data);
              const before=pixels();engine.loseContext();await new Promise(r=>setTimeout(r,80));
              const after=pixels(),rebuilt=engine.statistics();
              engine.loseContext();await new Promise(r=>setTimeout(r,80));
              let code='';try{pixels()}catch(error){code=error.code}
              engine.dispose();return {same:before.every((v,i)=>v===after[i]),rebuilt,code,released:engine.statistics()};
            }""",program)
            assert result['same'] and result['rebuilt']['rebuilds']==1,result
            assert result['code']=='MOTION_WEBGL_LOST',result
            assert result['released']['disposed'] and result['released']['geometryBytes']==result['released']['textureBytes']==0,result
            assert result['released']['objects']==0,result
        finally:browser.close()
