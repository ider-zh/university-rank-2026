import type {
  InlineToken,
  MarkdownBlock,
  ProfileValidation,
} from './school-profile-types';

export const PROFILE_SCHEMA: 'school-profile-v1';
export const PROFILE_LOCALES: Array<'zh' | 'en' | 'ja'>;
export function copyFor(locale: string): {
  introHeading: string;
  infoboxHeading: string;
  sourceNote: string;
  more: string;
  emptyInfobox: string;
  pending: string;
  sample: string;
};
export function profileUrl(release: string, qid: string): string;
export function isProfileLocale(value: string): boolean;
export function profileDisplayName(
  profile: unknown,
  locale: string,
  catalogName?: string | null,
  englishName?: string | null,
): string;
export function markdownIssues(text: string): string[];
export function inlineTokens(text: string): InlineToken[];
export function hasUnmatchedEmphasis(text: string): boolean;
export function parseMarkdown(text: string): MarkdownBlock[];
export function validateSchoolProfile(
  value: unknown,
  expected: { release: string; qid: string },
): ProfileValidation;
export function requestSchoolProfile(apiBase:string, id:string, release:string, signal:AbortSignal, staticFallback?:boolean): Promise<{
  status:'ok'|'invalid'|'missing'; profile:import('./school-profile-types').SchoolProfile|null;
}>;
