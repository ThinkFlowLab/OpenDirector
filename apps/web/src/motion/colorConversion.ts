/** Exact finite mapping for RGBA8 linear premultiplied -> straight sRGB bytes. */
let table:Uint8Array|null=null;
function channels(){
  if(table)return table;
  table=new Uint8Array(256*256);
  for(let alpha=1;alpha<256;alpha++)for(let value=0;value<256;value++){
    const v=Math.min(1,value/alpha);
    table[alpha*256+value]=Math.round(255*(v<=.0031308?v*12.92:1.055*v**(1/2.4)-.055));
  }
  return table;
}

export function straightSrgb(bytes:Uint8Array,destination:Uint8ClampedArray,width:number,height:number){
  const lookup=channels(),stride=width*4;
  for(let y=0;y<height;y++)for(let x=0;x<stride;x+=4){
    const src=(height-y-1)*stride+x,dst=y*stride+x,a=bytes[src+3],base=a*256;
    destination[dst]=lookup[base+bytes[src]];
    destination[dst+1]=lookup[base+bytes[src+1]];
    destination[dst+2]=lookup[base+bytes[src+2]];
    destination[dst+3]=a;
  }
}
