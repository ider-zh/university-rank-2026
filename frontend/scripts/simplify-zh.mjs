// Build/preprocessing only. OpenCC dictionaries are never imported by browser code.
import { Converter } from 'opencc-js';
const convert = Converter({from:'t',to:'cn'});
export function simplifyDisplay(value) {
  if (typeof value === 'string') {
    if (/^(?:https?:\/\/|\/)/.test(value)) return value;
    // Plaintext extraction can leave empty pronunciation/translation brackets.
    // Remove only empty or punctuation-only pairs; retain names, dates and facts.
    let cleaned=value.replace(/（[\s\u200b\uFEFF，,；;：:、]*）|\([\s\u200b\uFEFF，,；;：:、]*\)/g,'');
    while(cleaned!==value){
      value=cleaned;
      cleaned=value.replace(/（[\s\u200b\uFEFF，,；;：:、]*）|\([\s\u200b\uFEFF，,；;：:、]*\)/g,'');
    }
    // Phrase conversion can expose a character requiring a second pass (位於).
    for (let pass=0;pass<5;pass++) {
      const next=convert(value);
      if(next===value)return value;
      value=next;
    }
    throw new Error('Chinese normalization did not converge');
  }
  if (Array.isArray(value)) return value.map(simplifyDisplay);
  // Gallery captions use [zh, en, ja]. Preserve Japanese kanji and verbatim credits.
  if (value?.schemaVersion === 1 && Array.isArray(value.photos) &&
      value.photos.every(p => p.url?.startsWith(`/media/${value.release}/campus/${value.id}/`) &&
        Array.isArray(p.caption) && p.caption.length === 3)) {
    return { ...value, photos: value.photos.map(photo => ({
      ...photo, caption: [simplifyDisplay(photo.caption[0]), photo.caption[1], photo.caption[2]],
    })) };
  }
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([key,child])=>{
    const normalized=simplifyDisplay(child);
    // A fact consisting solely of extraction debris is missing, not a fact.
    return [key,key==='infobox'&&Array.isArray(normalized)?normalized.filter(field=>typeof field.value==='string'&&field.value.trim().length>0):normalized];
  }));
  return value;
}
