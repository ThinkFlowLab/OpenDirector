export class MotionDiagnostic extends Error {
  constructor(public stage:'resource'|'evaluate'|'draw',public code:string,message:string,
    public detail:{layerId?:string;frame?:number;resourceId?:string}={}){super(message);this.name='MotionDiagnostic'}
}
