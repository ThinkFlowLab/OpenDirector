import * as T from 'three';
import type {MotionCompiledProgram,MotionSpatialMaterial,MotionSpatialSurface,MotionSpatialGeometry} from '@opendirector/contracts';
import {MotionDiagnostic} from './diagnostics';
import {createSpatialEvaluator,spatialDefinitions} from './spatialEvaluation';
import {createParticles} from './spatialParticles';
import {straightSrgb} from './colorConversion';
export {straightSrgb} from './colorConversion';

function createSpatialCore(program:MotionCompiledProgram,images:ReadonlyMap<string,CanvasImageSource>){
  const policy=program.spatialPolicy;
  if(!policy||policy.version!=='motion-spatial-v1'||policy.shaderVersion!=='motion-particles-v1'||policy.threeVersion!=='0.187.0'||T.REVISION!=='187'||policy.colorPipeline!=='linear-rgba8-straight-srgb-v1')
    throw new MotionDiagnostic('resource','MOTION_SPATIAL_VERSION','空间绘制运行时与固定策略不一致。');
  const canvas=document.createElement('canvas'),output=document.createElement('canvas');
  const context=canvas.getContext('webgl2',{alpha:true,antialias:false,premultipliedAlpha:false,preserveDrawingBuffer:false});
  if(!context)throw new MotionDiagnostic('resource','MOTION_WEBGL_UNAVAILABLE','当前图形环境不支持 WebGL 2。');
  const renderer=new T.WebGLRenderer({canvas,context,alpha:true,antialias:false});
  renderer.setPixelRatio(1);renderer.outputColorSpace=T.SRGBColorSpace;renderer.toneMapping=T.NoToneMapping;renderer.setClearColor(0,0);
  const ctx=output.getContext('2d',{alpha:true})!;
  const evaluator=createSpatialEvaluator(program),definitions=spatialDefinitions(program);
  const worlds=new Map<string,{scene:T.Scene;camera:T.PerspectiveCamera|T.OrthographicCamera;objects:Map<string,T.Object3D>}>();
  const geometries=new Set<T.BufferGeometry>(),materials=new Set<T.Material>(),textures=new Set<T.Texture>();
  const particles=new Map<string,ReturnType<typeof createParticles>>();
  let target:T.WebGLRenderTarget|null=null,read=new Uint8Array(0),pixels:ImageData|null=null;
  let disposed=false,lost=false,shaderFailed=false,geometryBytes=0,textureBytes=0;
  const onLost=(event:Event)=>{event.preventDefault();lost=true};canvas.addEventListener('webglcontextlost',onLost);
  renderer.debug.onShaderError=()=>{shaderFailed=true};
  function checkBudget(extra=0){
    if(textureBytes>policy!.maxGpuTextureBytes||geometryBytes+textureBytes+extra>policy!.maxGpuBytes)
      throw new MotionDiagnostic('resource','MOTION_SPATIAL_BUDGET','空间资源超过固定 GPU 内存预算。');
  }
  function texture(value:string|MotionSpatialSurface){
    let source:CanvasImageSource;
    if(typeof value==='string'){
      const image=images.get(value);if(!image)throw new MotionDiagnostic('resource','MOTION_RESOURCE_MISSING','固定纹理尚未准备。',{resourceId:value});
      // WebGL ignores UNPACK_FLIP_Y for ImageBitmap. Rasterize through Canvas
      // so all decoded resource types have the same texture orientation.
      const size=image as {width:number;height:number},copy=document.createElement('canvas');
      copy.width=size.width;copy.height=size.height;copy.getContext('2d')!.drawImage(image,0,0);source=copy;
    }else{
      const surface=document.createElement('canvas');surface.width=value.width;surface.height=value.height;surface.style.fontSynthesis='weight';
      const c=surface.getContext('2d')!;
      for(const call of value.calls){
        const a=call.args as any[];
        switch(call.op){
          case 'rect':c.fillStyle=a[5];c.beginPath();c.roundRect(a[0],a[1],a[2],a[3],a[4]);c.fill();break;
          case 'oval':c.fillStyle=a[4];c.beginPath();c.ellipse(a[0],a[1],a[2],a[3],0,0,Math.PI*2);c.fill();break;
          case 'text':c.font=`700 ${a[2]}px OpenDirectorMotion,sans-serif`;c.textBaseline='alphabetic';c.fillStyle=a[4];c.fillText(a[3],a[0],a[1]);break;
          case 'line':c.strokeStyle=a[2];c.lineWidth=a[1];c.lineCap='round';c.beginPath();c.moveTo(a[0][0],a[0][1]);for(let i=2;i<a[0].length;i+=2)c.lineTo(a[0][i],a[0][i+1]);c.stroke();break;
          case 'image':{const image=images.get(a[0]);if(!image)throw new MotionDiagnostic('resource','MOTION_RESOURCE_MISSING','派生纹理图片缺失。',{resourceId:a[0]});c.drawImage(image,a[1],a[2],a[3],a[4]);break}
        }
      }
      source=surface;
    }
    const dimensions=source as {width:number;height:number};
    const maximum=Math.min(4096,renderer.capabilities.maxTextureSize);
    if(dimensions.width>maximum||dimensions.height>maximum)throw new MotionDiagnostic('resource','MOTION_SPATIAL_BUDGET','纹理尺寸超过固定或设备上限。');
    textureBytes+=dimensions.width*dimensions.height*4;checkBudget();
    const result=new T.Texture(source as TexImageSource);textures.add(result);result.colorSpace=T.SRGBColorSpace;
    result.generateMipmaps=false;result.minFilter=T.LinearFilter;result.magFilter=T.LinearFilter;result.needsUpdate=true;
    return result;
  }
  function material(spec:MotionSpatialMaterial){
    const color=new T.Color(spec.color.slice(0,7)),alpha=spec.opacity*(spec.color.length===9?parseInt(spec.color.slice(7),16)/255:1);
    const parameters={color,opacity:alpha,transparent:alpha<1||spec.texture!==null,depthWrite:alpha===1&&spec.texture===null,side:T.DoubleSide,
      map:spec.texture===null?null:texture(spec.texture)};
    const result=spec.type==='basic'?new T.MeshBasicMaterial(parameters):new T.MeshStandardMaterial({...parameters,roughness:spec.roughness,metalness:spec.metalness,emissive:new T.Color(spec.emissive.slice(0,7))});
    materials.add(result);return result;
  }
  function geometry(spec:MotionSpatialGeometry):T.BufferGeometry{
    const [w,h,d]=spec.size,n=spec.segments;
    let result:T.BufferGeometry;
    switch(spec.type){
      case 'plane':result=new T.PlaneGeometry(w,h);break;
      case 'box':result=new T.BoxGeometry(w,h,d);break;
      case 'sphere':result=new T.SphereGeometry(.5,n,n);result.scale(w,h,d);break;
      case 'cylinder':result=new T.CylinderGeometry(w/2,w/2,h,n);result.scale(1,1,d/w);break;
      case 'cone':result=new T.ConeGeometry(w/2,h,n);result.scale(1,1,d/w);break;
      case 'torus':result=new T.TorusGeometry(w*.35,Math.min(w,h,d)*.12,n,n);break;
      case 'knot':result=new T.TorusKnotGeometry(w*.25,Math.min(w,h,d)*.12,n,n);break;
      case 'orbit':{
        const points=Array.from({length:n+1},(_,i)=>new T.Vector3(Math.cos(i/n*Math.PI*2)*w/2,Math.sin(i/n*Math.PI*2)*h/2,0));
        result=new T.BufferGeometry().setFromPoints(points);break;
      }
    }
    geometries.add(result);
    for(const attribute of Object.values(result.attributes))geometryBytes+=attribute.array.byteLength;
    geometryBytes+=result.index?.array.byteLength??0;checkBudget();return result;
  }
  function dispose(){
    if(disposed)return;disposed=true;canvas.removeEventListener('webglcontextlost',onLost);
    for(const geometry of geometries)geometry.dispose();for(const m of materials)m.dispose();for(const t of textures)t.dispose();target?.dispose();
    renderer.dispose();renderer.forceContextLoss();worlds.clear();particles.clear();geometries.clear();materials.clear();textures.clear();read=new Uint8Array(0);pixels=null;geometryBytes=textureBytes=0;
    canvas.width=canvas.height=output.width=output.height=1;
  }
  try{
    for(const [id,definition] of definitions){
      const camera=definition.camera.projection==='perspective'?new T.PerspectiveCamera():new T.OrthographicCamera();
      const scene=new T.Scene(),objects=new Map<string,T.Object3D>();
      for(const [key,spec] of [...definition.objects].sort(([a],[b])=>a<b?-1:a>b?1:0)){
        let object:T.Object3D;
        if(spec.kind==='group')object=new T.Group();
        else if(spec.kind==='light')object=spec.type==='ambient'?new T.AmbientLight(spec.color,spec.intensity):new T.DirectionalLight(spec.color,spec.intensity);
        else if(spec.kind==='mesh'||spec.kind==='plane'){
          const shape=geometry(spec.geometry),m=spec.geometry.type==='orbit'?new T.LineBasicMaterial({
            color:spec.material.color.slice(0,7),opacity:spec.material.opacity*(spec.material.color.length===9?parseInt(spec.material.color.slice(7),16)/255:1),
            transparent:spec.material.opacity<1||spec.material.color.length===9,depthWrite:false}):material(spec.material);
          materials.add(m);
          if(program.calls.some(c=>c.op==='spatial'&&c.args[0]===id&&c.args[1]===key&&c.args[2]==='opacity')){m.transparent=true;m.depthWrite=false}
          object=spec.geometry.type==='orbit'?new T.Line(shape,m):new T.Mesh(shape,m);
        }else if(spec.kind==='points'||spec.kind==='shader'){
          if(renderer.capabilities.precision!=='highp')throw new MotionDiagnostic('resource','MOTION_WEBGL_UNAVAILABLE','粒子需要 highp 图形精度。',{layerId:id});
          const particle=createParticles(spec,program.scene.seed);particles.set(id+'/'+key,particle);object=particle.object;
          geometries.add(particle.geometry);materials.add(particle.material);geometryBytes+=particle.bytes;
          for(const texture of particle.textures){textures.add(texture);textureBytes+=64*64*4}
        }else throw new MotionDiagnostic('draw','MOTION_SPATIAL_OBJECT','未登记的内部对象类型。',{layerId:id});
        objects.set(key,object);
      }
      for(const [key,object] of objects){const parent=definition.objects.get(key)!.parentId;(parent?objects.get(parent)!:scene).add(object)}
      worlds.set(id,{scene,camera,objects});
    }
    checkBudget();
  }catch(error){dispose();throw error}
  function draw(id:string,frame:number,width:number,height:number){
    if(disposed)throw new MotionDiagnostic('draw','MOTION_DISPOSED','空间绘制实例已释放。');
    if(lost||context!.isContextLost())throw new MotionDiagnostic('draw','MOTION_WEBGL_LOST','图形上下文已丢失，请重新准备相同分镜。',{layerId:id,frame});
    if(width<1||height<1||width>4096||height>4096||width*height>policy!.maxOffscreenPixels)
      throw new MotionDiagnostic('draw','MOTION_SPATIAL_BUDGET','空间绘制目标超出预算。',{layerId:id,frame});
    // Account for the default GL buffer, target color/depth and Canvas output.
    checkBudget(width*height*24);
    if(!target||target.width!==width||target.height!==height){
      target?.dispose();target=new T.WebGLRenderTarget(width,height,{format:T.RGBAFormat,type:T.UnsignedByteType,colorSpace:T.LinearSRGBColorSpace,depthBuffer:true});
      // PointsMaterial's scale uniform reads the renderer's viewport height,
      // even while rendering into an offscreen target.
      renderer.setSize(width,height,false);
      output.width=width;output.height=height;read=new Uint8Array(width*height*4);pixels=ctx.createImageData(width,height);
    }
    const state=evaluator(id,frame),world=worlds.get(id)!,{camera}=world,c=state.camera;
    const direction=new T.Vector3(...c.target).sub(new T.Vector3(...c.position));
    if(direction.length()<.000001||direction.clone().cross(new T.Vector3(...c.up)).lengthSq()<1e-12)
      throw new MotionDiagnostic('evaluate','MOTION_SPATIAL_CAMERA','动画使相机视线退化。',{layerId:id,frame});
    camera.position.set(...c.position);camera.up.set(...c.up);camera.lookAt(new T.Vector3(...c.target));camera.near=c.near;camera.far=c.far;
    const layer=program.scene.layers.find(layer=>layer.id===id)!,aspect=layer.width/layer.height;
    if(camera instanceof T.PerspectiveCamera&&c.projection==='perspective'){camera.fov=c.fov;camera.aspect=aspect}
    if(camera instanceof T.OrthographicCamera&&c.projection==='orthographic'){camera.left=-c.height*aspect/2;camera.right=-camera.left;camera.top=c.height/2;camera.bottom=-camera.top}
    camera.updateProjectionMatrix();camera.updateMatrixWorld();
    for(const [key,spec] of state.objects){
      const object=world.objects.get(key)!;object.position.set(...spec.pose.position);object.rotation.set(...spec.pose.rotation.map(v=>v*Math.PI/180) as [number,number,number]);object.scale.setScalar(spec.pose.scale);
      if(spec.kind==='mesh'||spec.kind==='plane'){
        const alpha=spec.material.color.length===9?parseInt(spec.material.color.slice(7),16)/255:1;
        const opacity=(spec as typeof spec & {opacity?:number}).opacity??spec.material.opacity;
        ((object as T.Mesh).material as T.Material).opacity=opacity*alpha;object.visible=opacity>0;
      }
    }
    world.scene.updateMatrixWorld(true);
    for(const [key,spec] of state.objects)if(spec.kind==='points'||spec.kind==='shader')
      particles.get(id+'/'+key)!.update(spec,frame,camera,height,context!.getParameter(context!.ALIASED_POINT_SIZE_RANGE));
    renderer.setRenderTarget(target);renderer.clear();renderer.render(world.scene,camera);
    renderer.readRenderTargetPixels(target,0,0,width,height,read);renderer.setRenderTarget(null);
    if(shaderFailed)throw new MotionDiagnostic('draw','MOTION_SHADER_FAILED','应用内置着色器编译失败。',{layerId:id,frame});
    if(context!.isContextLost())throw new MotionDiagnostic('draw','MOTION_WEBGL_LOST','取帧时图形上下文已丢失。',{layerId:id,frame});
    straightSrgb(read,pixels!.data,width,height);ctx.putImageData(pixels!,0,0);return output;
  }
  return {draw,dispose,statistics:()=>({geometryBytes,textureBytes,objects:[...worlds.values()].reduce((n,w)=>n+w.objects.size,0),disposed}),
    loseContext:()=>context.getExtension('WEBGL_lose_context')?.loseContext()};
}

/** One deterministic local rebuild. Repeated loss is returned to the Job/UI. */
export function createSpatialRenderer(program:MotionCompiledProgram,images:ReadonlyMap<string,CanvasImageSource>){
  let core=createSpatialCore(program,images),rebuilds=0,disposed=false;
  return {
    draw(id:string,frame:number,width:number,height:number):HTMLCanvasElement{
      try{return core.draw(id,frame,width,height)}catch(error){
        if(disposed||!(error instanceof MotionDiagnostic)||error.code!=='MOTION_WEBGL_LOST'||rebuilds>=1)throw error;
        core.dispose();rebuilds++;core=createSpatialCore(program,images);return core.draw(id,frame,width,height);
      }
    },
    dispose(){disposed=true;core.dispose()},statistics:()=>({...core.statistics(),rebuilds}),loseContext:()=>core.loseContext(),
  };
}
