// Types mirroring the runtime contract in school-profile.mjs (school-profile-v1).
export type ProfileLocale = 'zh' | 'en' | 'ja';

export interface SchoolProfileField {
  key: string;
  label: string;
  valueMd: string;
}

export interface SchoolProfileLocale {
  descriptionMd: string;
  infobox: SchoolProfileField[];
}

export interface SchoolProfile {
  schemaVersion: 'school-profile-v1';
  release: string;
  qid: string;
  locales: Record<ProfileLocale, SchoolProfileLocale>;
}

export interface ProfileIssue {
  code: string;
  path: string;
  detail: string;
}

export type ProfileValidation =
  | { ok: true; profile: SchoolProfile; warnings: ProfileIssue[] }
  | { ok: false; issues: ProfileIssue[]; warnings?: ProfileIssue[] };

export type InlineToken =
  | { type: 'text'; value: string }
  | { type: 'strong'; value: string }
  | { type: 'em'; value: string };

export interface MarkdownBlock {
  lines: InlineToken[][];
}