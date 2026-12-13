import type {MotionPath,MotionGradient} from '@opendirector/contracts';

/** Fixed subdivision makes path progress reproducible across seeks and hosts. */
export function tracePath(ctx:CanvasRenderingContext2D,path:MotionPath){
  ctx.beginPath();
  for(const row of path){
    switch(row[0]){
      case 'M':ctx.moveTo(row[1],row[2]);break;
      case 'L':ctx.lineTo(row[1],row[2]);break;
      case 'Q':ctx.quadraticCurveTo(row[1],row[2],row[3],row[4]);break;
      case 'C':ctx.bezierCurveTo(row[1],row[2],row[3],row[4],row[5],row[6]);break;
      case 'Z':ctx.closePath();break;
    }
  }
}

export function flattenPath(path:MotionPath){
  const paths:number[][]=[];let points:number[]=[],x=0,y=0,sx=0,sy=0;
  for(const row of path){
    if(row[0]==='M'){
      points=[row[1],row[2]];paths.push(points);x=sx=row[1];y=sy=row[2];continue;
    }
    if(row[0]==='Z'){points.push(sx,sy);x=sx;y=sy;continue}
    if(row[0]==='L'){points.push(row[1],row[2]);x=row[1];y=row[2];continue}
    const ox=x,oy=y;
    for(let n=1;n<=32;n++){
      const t=n/32,u=1-t;
      if(row[0]==='Q'){
        x=u*u*ox+2*u*t*row[1]+t*t*row[3];y=u*u*oy+2*u*t*row[2]+t*t*row[4];
      }else{
        x=u*u*u*ox+3*u*u*t*row[1]+3*u*t*t*row[3]+t*t*t*row[5];
        y=u*u*u*oy+3*u*u*t*row[2]+3*u*t*t*row[4]+t*t*t*row[6];
      }
      points.push(x,y);
    }
  }
  return paths;
}

export function paint(ctx:CanvasRenderingContext2D,value:string|MotionGradient){
  if(typeof value==='string')return value;
  const g=value.type==='linear'?ctx.createLinearGradient(value.from[0],value.from[1],value.to[0],value.to[1]):
    ctx.createRadialGradient(value.from[0],value.from[1],value.from[2],value.to[0],value.to[1],value.to[2]);
  for(const stop of value.stops)g.addColorStop(stop.at,stop.color);
  return g;
}

/** One continuous path, with fixed subdivisions shared with stroke rendering. */
export function pathSampler(path:MotionPath){
  const points=flattenPath(path)[0],lengths:number[]=[];let total=0;
  for(let i=2;i<points.length;i+=2){total+=Math.hypot(points[i]-points[i-2],points[i+1]-points[i-1]);lengths.push(total)}
  return (progress:number):readonly [number,number]=>{
    const distance=Math.max(0,Math.min(1,progress))*total;
    for(let i=0;i<lengths.length;i++)if(distance<=lengths[i]){
      const begin=i?lengths[i-1]:0,span=lengths[i]-begin,amount=span?(distance-begin)/span:0;
      return [points[i*2]+(points[i*2+2]-points[i*2])*amount-points[0],points[i*2+1]+(points[i*2+3]-points[i*2+1])*amount-points[1]];
    }
    return [points[points.length-2]-points[0],points[points.length-1]-points[1]];
  };
}
