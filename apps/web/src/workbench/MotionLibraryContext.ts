import {createContext,useContext} from 'react';
import type {MotionLibraryItem} from '@opendirector/contracts';

export interface MotionLibraryActions {
  projectId?:string;
  open:(select?:((item:MotionLibraryItem)=>void),item?:MotionLibraryItem)=>void;
  save:(nodeId:string,prepare?:()=>Promise<boolean>)=>void;
}
export const MotionLibraryContext=createContext<MotionLibraryActions|null>(null);
export const useMotionLibrary=()=>useContext(MotionLibraryContext);
