import {useEffect, useRef, useState, useSyncExternalStore} from 'react';
import type {RuntimeCapabilityCatalog, RuntimeHealthResponse} from '@opendirector/contracts';
import {clearSession, readCapabilities, readHealth, sessionState, stopHost} from '../client/local';
import {exchangeWorkbenchConnection,installWorkbenchConnection} from '../client/harmonyConnection';
import {Workbench} from '../workbench/Workbench';
import {WorkspaceController} from '../client/workspace';
import './app.css';

export function App() {
  const [connection, setConnection] = useState<RuntimeHealthResponse | null>(null);
  const [catalog, setCatalog] = useState<RuntimeCapabilityCatalog | null>(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [stopped, setStopped] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [workspace] = useState(() => new WorkspaceController());
  const workspaceView = useSyncExternalStore(workspace.subscribe, workspace.getState);
  const [harmony,setHarmony]=useState(false);
  const native=useRef<ReturnType<typeof installWorkbenchConnection>|null>(null);
  const identity=useRef('');

  useEffect(() => {
    if (stopped) return;
    const controller = new AbortController();
    setError(''); setConnection(null);
    Promise.all([readHealth(controller.signal).then(health=>{if(health.platform==='harmonyos')setHarmony(true);return health}), readCapabilities(controller.signal)])
      .then(([health, capabilities]) => {setConnection(health); setCatalog(capabilities)})
      .catch((cause: unknown) => {
        if (!controller.signal.aborted) setError(cause instanceof Error ? cause.message : '连接失败');
      });
    return () => controller.abort();
  }, [attempt, stopped]);

  useEffect(() => {
    if (!connection || stopped || stopping) return;
    void workspace.initialize();
    return () => {void workspace.disconnect()};
  }, [connection, stopped, stopping, workspace]);

  useEffect(()=>{
    if(!harmony)return;
    let alive=true;
    const binding=installWorkbenchConnection(async(url,instanceId)=>{
      const controller=new AbortController();const timer=setTimeout(()=>controller.abort(),20000);
      try{
      await exchangeWorkbenchConnection(url,controller.signal);clearSession();
      const session=await sessionState(controller.signal);
      if(session.instanceId!==instanceId)throw new Error('工作台实例已变化');
      await readCapabilities(controller.signal);
      if(!alive)return;
      identity.current=instanceId;
      const state=workspace.getState();
      if(state.workspace){
        // Keep mounted editors, pending receipts and tasks. This only restarts reads.
        if(!state.pending&&['UNAUTHORIZED','SYNC_DISCONNECTED'].includes(state.errorCode))workspace.clearError();
        if(state.snapshot)workspace.sync.start(state.snapshot.project.id,state.snapshot);
        void workspace.refreshList(true);
      }else setAttempt(value=>value+1);
      setError('');
      }finally{clearTimeout(timer)}
    },async()=>{
      const state=workspace.getState();
      if(state.pending||state.saving||state.layoutPending||state.intentPending)return false;
      return workspace.prepareContent();
    },()=>!!workspace.getState().workspace);
    native.current=binding;
    void sessionState().then(session=>{if(alive){identity.current=session.instanceId;binding.identify(session.instanceId)}}).catch(()=>binding.request('session'));
    return()=>{alive=false;binding.dispose();if(native.current===binding)native.current=null};
  },[harmony,workspace]);

  useEffect(()=>{
    const binding=native.current;if(!binding)return;
    if(stopped||stopping){binding.update(identity.current,'stopped');return}
    if(error){binding.request('connection');return}
    if(workspaceView.workspace)binding.update(identity.current,'ready');
    else if(workspaceView.error)binding.update(identity.current,'failed','workspace');
    else binding.update(identity.current,'loading');
  },[harmony,error,stopped,stopping,workspaceView]);

  async function exitWorkbench() {
    setStopping(true);
    try {await stopHost(); setStopped(true); setConnection(null); setError('')}
    catch (cause: unknown) {setError(cause instanceof Error ? cause.message : '退出尚未确认')}
    finally {setStopping(false)}
  }

  const status = stopped ? '已请求退出' : stopping ? '正在退出' : error ? '连接失败' :
    connection?.status === 'ready' ? '本机已连接' : connection?.status === 'recovering' ? '正在恢复' :
    connection ? '工作台正在收尾' : '正在连接';
  return <Workbench nodeTypes={catalog?.nodeTypes ?? []} status={status} error={error} nativeRecovery={harmony}
    workspace={workspaceView} workspaceController={workspace}
    tone={stopped ? 'stopped' : error ? 'failed' : connection?.status === 'ready' && !stopping ? 'ready' : 'pending'}
    canExit={!!connection && !stopping && !stopped} stopping={stopping} stopped={stopped}
    onReconnect={async() => {
      if(harmony){native.current?.request();return}
      const state=workspace.getState();
      if(state.syncStatus==='connected'&&(state.saving||!state.pending)&&!await workspace.prepareContent())return;
      clearSession(); setAttempt(value => value + 1);
    }} onExit={exitWorkbench}/>;
}
