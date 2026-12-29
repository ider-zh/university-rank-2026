import type { Language } from '../lib/gaokao-copy';

export interface Overview {
  id:string;
  release:string;
  paragraphs:Partial<Record<Language,string[]>>;
}

export function overviewText(value:Overview|null|undefined,locale:Language){
  for (const language of [locale,'en','zh','ja'] as const) {
    const paragraphs = value?.paragraphs[language];
    if (Array.isArray(paragraphs) && paragraphs.length && paragraphs.every(line => typeof line === 'string'))
      return {paragraphs,language};
  }
  return {paragraphs:[],language:locale};
}
