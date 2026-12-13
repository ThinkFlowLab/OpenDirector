/** Keep selection visible without changing the shared editor track capacity. */
export function rowScrollTop(top:number,bottom:number,scrollTop:number,height:number,ruler=26){
  if(top<scrollTop+ruler)return Math.max(0,top-ruler);
  if(bottom>scrollTop+height)return Math.max(0,bottom-height);
  return scrollTop;
}
