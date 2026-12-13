/** Browser-only readonly presentation fixture. Not an Agent media tool or production entry. */
import {createRoot} from 'react-dom/client';
import {AgentResults} from '../../src/workbench/AgentResults';
import {PlaybackContext,PreviewCoordinator} from '../../src/workbench/PreviewMedia';
import {DeletedAssetsContext} from '../../src/workbench/AssetAvailability';
import {NotificationProvider} from '../../src/notifications/Notifications';
import {NotificationCenter} from '../../src/notifications/store';
import type {AssistantToolCall} from '@opendirector/contracts';
import type {WorkspaceView} from '../../src/client/workspace';
import '../../src/workbench/assistant.css';
import '../../src/workbench/node-content.css';
export function mount(view:WorkspaceView,calls:AssistantToolCall[]){
 const element=document.createElement('div');element.id='agent-result-fixture';element.style.cssText='position:fixed;inset:10px;z-index:400;background:#19191a;overflow:auto;padding:20px';document.body.append(element);
 const root=createRoot(element),coordinator=new PreviewCoordinator(),notifications=new NotificationCenter();
 function render(fullscreen=true,enabled=true){root.render(<NotificationProvider center={notifications}><PlaybackContext.Provider value={coordinator}><DeletedAssetsContext.Provider value={new Set()}><AgentResults calls={calls} view={view} fullscreen={fullscreen} enabled={enabled} onLocate={async()=>true}/></DeletedAssetsContext.Provider></PlaybackContext.Provider></NotificationProvider>)}
 render();return {render,close:()=>{root.unmount();element.remove()}};
}
