import * as T from 'three';
import type {MotionSpatialObject} from '@opendirector/contracts';
import {distributionPoint} from './spatialEvaluation';
import {MotionDiagnostic} from './diagnostics';
type ParticleSpec=Extract<MotionSpatialObject,{kind:'points'|'shader'}> & {progress?:number;brightness?:number};

// Application-owned, fixed-complexity GLSL. No generated source is inserted.
const vertex=`
uniform float time;
uniform float progress;
uniform float amplitude;
uniform float frequency;
uniform float speed;
uniform float behavior;
uniform float pointSize;
uniform float viewportHeight;
uniform float perspective;
uniform float minimumSize;
attribute vec3 destination;
attribute float phase;
varying float pointCoverage;
void main(){
  vec3 p=position;
  if(behavior>2.5) p=mix(position,destination,progress);
  if(behavior>0.5 && behavior<1.5) p.y+=amplitude*sin(time*speed+phase+position.x*frequency);
  if(behavior>1.5 && behavior<2.5){float a=time*speed;float x=p.x;p.x=cos(a)*x-sin(a)*p.z;p.z=sin(a)*x+cos(a)*p.z;}
  vec4 mv=modelViewMatrix*vec4(p,1.);
  gl_Position=projectionMatrix*mv;
  gl_PointSize=pointSize*viewportHeight*.5*projectionMatrix[1][1];
  if(perspective>.5) gl_PointSize/=max(.0001,-mv.z);
  pointCoverage=min(1.,pow(gl_PointSize/minimumSize,2.));
  gl_PointSize=max(minimumSize,gl_PointSize);
}
`;
const fragment=`
uniform vec3 tint;
uniform float opacity;
uniform float brightness;
varying float pointCoverage;
void main(){
  float radius=length((gl_PointCoord-.5)*2.);
  float alpha=(1.-smoothstep(.15,1.,radius))*opacity*pointCoverage;
  if(alpha<.003) discard;
  gl_FragColor=vec4(tint*brightness,alpha);
  #include <colorspace_fragment>
}
`;

export function createParticles(spec:ParticleSpec,sceneSeed:number){
  const seed=(spec.seed^sceneSeed)>>>0,base=new Float32Array(spec.count*3),destination=new Float32Array(spec.count*3),phase=new Float32Array(spec.count);
  for(let i=0;i<spec.count;i++){
    base.set(distributionPoint(spec.distribution.type,spec.distribution.size,i,spec.count,seed),i*3);
    destination.set(distributionPoint(spec.destination.type,spec.destination.size,i,spec.count,seed^0x45d9f3b),i*3);
    phase[i]=(Math.imul(i+1,1664525)^seed)>>>0;phase[i]=phase[i]/4294967296*Math.PI*2;
  }
  const geometry=new T.BufferGeometry(),positions=base.slice();
  geometry.setAttribute('position',new T.BufferAttribute(spec.kind==='points'?positions:base,3));
  geometry.setAttribute('destination',new T.BufferAttribute(destination,3));geometry.setAttribute('phase',new T.BufferAttribute(phase,1));
  const tint=new T.Color(spec.color.slice(0,7)),textures:T.Texture[]=[];
  let material:T.PointsMaterial|T.ShaderMaterial;
  const uniforms={time:{value:0},progress:{value:0},amplitude:{value:spec.amplitude},frequency:{value:spec.frequency},speed:{value:spec.speed},
    behavior:{value:['static','wave','orbit','assemble'].indexOf(spec.behavior)},pointSize:{value:spec.size},viewportHeight:{value:720},perspective:{value:1},
    tint:{value:tint},opacity:{value:spec.opacity},brightness:{value:1},minimumSize:{value:1}};
  if(spec.kind==='shader')material=new T.ShaderMaterial({vertexShader:vertex,fragmentShader:fragment,uniforms,transparent:true,depthWrite:false});
  else{
    const data=new Uint8Array(64*64*4);
    for(let y=0;y<64;y++)for(let x=0;x<64;x++){
      const radius=Math.hypot((x+.5)/32-1,(y+.5)/32-1),t=Math.max(0,Math.min(1,(radius-.15)/.85)),at=(y*64+x)*4;
      data.set([255,255,255,Math.round(255*(1-t*t*(3-2*t)))],at);
    }
    const texture=new T.DataTexture(data,64,64);texture.needsUpdate=true;texture.minFilter=T.LinearFilter;texture.magFilter=T.LinearFilter;textures.push(texture);
    material=new T.PointsMaterial({color:tint,size:spec.size,map:texture,transparent:true,depthWrite:false});
    // App-owned patch of the locked PointsMaterial: preserve subpixel energy
    // instead of making tiny preview/thumbnail points all fully opaque 1px dots.
    material.onBeforeCompile=shader=>{
      shader.uniforms.motionMinimumSize=uniforms.minimumSize;
      shader.vertexShader='uniform float motionMinimumSize; varying float motionPointCoverage;\n'+shader.vertexShader.replace(
        '#include <logdepthbuf_vertex>',
        'motionPointCoverage=min(1.,pow(gl_PointSize/motionMinimumSize,2.)); gl_PointSize=max(motionMinimumSize,gl_PointSize);\n#include <logdepthbuf_vertex>');
      shader.fragmentShader='varying float motionPointCoverage;\n'+shader.fragmentShader.replace(
        'vec4 diffuseColor = vec4( diffuse, opacity );','vec4 diffuseColor = vec4( diffuse, opacity * motionPointCoverage );');
    };
    material.customProgramCacheKey=()=> 'motion-points-subpixel-v1';
  }
  const object=new T.Points(geometry,material);object.frustumCulled=false;
  function point(i:number,state:ParticleSpec,time:number):[number,number,number]{
    const at=i*3;let x=base[at],y=base[at+1],z=base[at+2];
    if(state.behavior==='assemble'){const p=state.progress??0;x+=(destination[at]-x)*p;y+=(destination[at+1]-y)*p;z+=(destination[at+2]-z)*p}
    if(state.behavior==='wave')y+=state.amplitude*Math.sin(time*state.speed+phase[i]+base[at]*state.frequency);
    if(state.behavior==='orbit'){const a=time*state.speed,previous=x;x=Math.cos(a)*x-Math.sin(a)*z;z=Math.sin(a)*previous+Math.cos(a)*z}
    return [x,y,z];
  }
  function update(state:ParticleSpec,frame:number,camera:T.Camera,height:number,pointRange:Float32Array|number[]){
    const time=frame/30,opacity=state.opacity*(state.color.length===9?parseInt(state.color.slice(7),16)/255:1),brightness=state.brightness??1;
    // A one-pixel footprint can sample a soft circular sprite only at its
    // corner and erase it entirely. Use a 2px support with area coverage.
    if(pointRange[1]<2)throw new MotionDiagnostic('resource','MOTION_WEBGL_UNAVAILABLE','软边粒子需要至少 2 像素的点绘制支持。');
    uniforms.minimumSize.value=Math.max(2,pointRange[0]);
    object.updateWorldMatrix(true,false);const matrix=new T.Matrix4().multiplyMatrices(camera.matrixWorldInverse,object.matrixWorld),p=new T.Vector3();
    for(let i=0;i<state.count;i++){
      const value=point(i,state,time);p.set(...value).applyMatrix4(matrix);
      const pixels=state.size*height*.5*camera.projectionMatrix.elements[5]/(camera instanceof T.PerspectiveCamera?Math.max(.0001,-p.z):1);
      if(p.z<-(camera as T.PerspectiveCamera).near&&pixels>pointRange[1])throw new MotionDiagnostic('draw','MOTION_SPATIAL_BUDGET','粒子投影尺寸超过设备点尺寸上限。');
      if(spec.kind==='points')positions.set(value,i*3);
    }
    if(material instanceof T.ShaderMaterial){
      uniforms.time.value=time;uniforms.progress.value=state.progress??0;uniforms.pointSize.value=state.size;uniforms.viewportHeight.value=height;
      uniforms.perspective.value=camera instanceof T.PerspectiveCamera?1:0;uniforms.opacity.value=opacity;uniforms.brightness.value=brightness;
    }else{
      material.opacity=opacity;material.color.copy(tint).multiplyScalar(brightness);
      material.size=state.size*camera.projectionMatrix.elements[5]*(camera instanceof T.PerspectiveCamera?1:height*.5);
      geometry.getAttribute('position').needsUpdate=true;
    }
  }
  return {object,geometry,material,textures,update,bytes:base.byteLength+destination.byteLength+phase.byteLength+positions.byteLength};
}
