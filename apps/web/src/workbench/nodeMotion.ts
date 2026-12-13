/** Shared visibility observer; no per-node timer or React animation ticks. */
let observer:IntersectionObserver|null=null;
let users=0;
export function observeNodeMotion(element:HTMLElement){
  if(!observer)observer=new IntersectionObserver(entries=>{
    for(const entry of entries)(entry.target as HTMLElement).dataset.motionVisible=String(entry.isIntersecting);
  });
  observer.observe(element);users++;
  return ()=>{observer?.unobserve(element);delete element.dataset.motionVisible;
    if(--users===0){observer?.disconnect();observer=null}};
}
