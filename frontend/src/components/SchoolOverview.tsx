import type { Locale } from '../lib/catalog-types';
export interface Overview { id:string;release:string;sourceSnapshot:string;paragraphs:Record<Locale,string[]>;polish?:{summary:string;model:string;status:string;sourceUrls:string[]} }
export function overviewText(value:Overview|null|undefined,locale:Locale){
  const language=value?.paragraphs[locale]?.length?locale:(value?.paragraphs.en?.length?'en':'zh');
  return {paragraphs:value?.paragraphs[language]||[],language:language as Locale};
}
