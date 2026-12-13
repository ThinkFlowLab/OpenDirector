import deepseek from '../assets/providers/deepseek.svg';
import minimax from '../assets/providers/minimax.png';
import {Icon} from '../ui/Icon';

const logos:Record<string,string>={deepseek,minimax};

export function ProviderIcon({id}:{id:string}){
  return logos[id]?<img className="provider-brand-icon" src={logos[id]} alt="" draggable={false}/>:<Icon name="sparkles"/>;
}
