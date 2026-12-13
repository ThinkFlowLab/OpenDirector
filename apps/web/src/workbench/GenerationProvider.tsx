import {createContext,useContext,type ReactNode} from 'react';
import type {WorkspaceController,WorkspaceView} from '../client/workspace';
import {useGenerationPanel,type GenerationPanelState} from './useGenerationPanel';
const Context=createContext<GenerationPanelState|null>(null);
/** One generation draft owner across canvas and motion editor presentations. */
export function GenerationProvider({view,controller,enabled,children}:{view:WorkspaceView;controller:WorkspaceController;enabled:boolean;children:ReactNode}){
  const state=useGenerationPanel(view,controller,enabled);
  return <Context.Provider value={state}>{children}</Context.Provider>;
}
export function useSharedGeneration(){const value=useContext(Context);if(!value)throw Error('缺少生成配置上下文');return value}
