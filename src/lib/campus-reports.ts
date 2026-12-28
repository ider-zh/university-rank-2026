export const categories = {
  Criminal_Offenses: ['刑事案件','Criminal offenses','刑事事件'],
  VAWA_Offenses: ['暴力与骚扰','Violence and stalking','暴力・ストーカー行為'],
  Disciplinary_Actions: ['纪律处分','Disciplinary actions','懲戒処分'],
  Hate_Crimes: ['仇恨犯罪','Hate crimes','ヘイトクライム'],
  Fires: ['宿舍火灾','Residence fires','学生寮の火災'],
};
export const geographies = {
  campus: ['校内','On campus','学内'],
  housing: ['学生宿舍（校内）','On-campus housing','学生寮（学内）'],
  noncampus: ['校外学校物业','Noncampus property','学外の学校施設'],
  public: ['公共区域','Public property','公共区域'],
};
const items: Record<string, [string,string]> = {
  'Murder/Non-negligent manslaughter': ['谋杀／非过失杀人','殺人・非過失致死'],
  'Negligent manslaughter': ['过失杀人','過失致死'],
  'Rape': ['强奸','強姦'],
  'Fondling': ['猥亵','わいせつ行為'],
  'Incest': ['乱伦','近親相姦'],
  'Statutory rape': ['法定强奸','法定強姦'],
  'Robbery': ['抢劫','強盗'],
  'Aggravated assault': ['严重袭击','加重暴行'],
  'Burglary': ['入室盗窃','侵入窃盗'],
  'Motor vehicle theft': ['机动车盗窃','自動車盗難'],
  'Arson': ['纵火','放火'],
  'Domestic violence': ['家庭暴力','家庭内暴力'],
  'Dating violence': ['约会暴力','交際相手からの暴力'],
  'Stalking': ['跟踪骚扰','ストーカー行為'],
  'Illegal weapons possession': ['非法持有武器','武器の不法所持'],
  'Drug law violations': ['毒品法规违规','薬物法違反'],
  'Liquor law violations': ['酒类法规违规','酒類法違反'],
  'Simple assault': ['普通袭击','単純暴行'],
  'Larceny-theft': ['盗窃','窃盗'],
  'Intimidation': ['恐吓','脅迫'],
  'Destruction/damage/ vandalism of property': ['破坏财产','器物損壊'],
  'Total Fires': ['报告火灾数','火災報告数'],
};
export function reportItem(key: string, locale: string) {
  const label = items[key];
  return label && locale !== 'en' ? label[locale === 'zh' ? 0 : 1] : key;
}

export type Cell = { value: number | null; status?: string };
export type Metric = Cell & {
  unit: string;
  reportingYear?: string | number | null;
  observationYearKnown?: boolean;
  sourceFile?: string | null;
  sourceLabel?: string | null;
};
export type Safety = {
  year: number; campusId: string; campusName: string; facility?: string;
  category: keyof typeof categories; geography: keyof typeof geographies;
  conflict?: boolean; metrics: (Cell & { key: string })[];
};

// Older snapshots carry value alone. Updated exports also distinguish a raw
// zero from blank, suppressed, invalid and conflicting cells.
export function disclosed(cell: Cell) {
  return typeof cell.value === 'number' && Number.isFinite(cell.value) && cell.value >= 0
    && (cell.status === undefined || cell.status === 'value' || (cell.status === 'zero' && cell.value === 0));
}
export function reportingYear(metric: Metric) {
  if (metric.observationYearKnown === false || /^(?:scorecard_)?mrc$/i.test(metric.sourceLabel ?? '')
    || /most-recent-cohorts/i.test(metric.sourceFile ?? '')) return '';
  const year = String(metric.reportingYear ?? '');
  const m = /^(19\d\d|20\d\d)(?:[–-](\d{2}|\d{4}))?$/.exec(year);
  if (!m || +m[1] > new Date().getUTCFullYear()) return '';
  if (m[2] && String(+m[1]+1).slice(-m[2].length) !== m[2]) return '';
  return year;
}
