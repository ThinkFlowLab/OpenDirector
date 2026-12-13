import {useLayoutEffect,type RefObject} from 'react';
import {rowScrollTop} from './timelineTrackLayout';

export function useTimelineTrackLayout(scroll:RefObject<HTMLElement|null>,selected:string|null,ready:boolean){
  useLayoutEffect(()=>{
    const el=scroll.current;if(!el||!selected)return;
    const row=el.querySelector<HTMLElement>(`[data-clip-id="${CSS.escape(selected)}"]`)?.closest<HTMLElement>('.timeline-edit-track');if(!row)return;
    const box=row.getBoundingClientRect(),view=el.getBoundingClientRect(),top=box.top-view.top+el.scrollTop;
    el.scrollTop=rowScrollTop(top,top+box.height,el.scrollTop,el.clientHeight);
  },[selected,ready,scroll]);
}
