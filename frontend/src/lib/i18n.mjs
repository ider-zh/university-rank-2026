import { SITE_LOCALES } from './locale-routing.mjs';

export const messages = {
  compareLimit: ["最多对比 4 所大学，请先移除一所。", "Compare up to four universities. Remove one first.", "比較できる大学は4校までです。先に1校を外してください。"],
  subjectWeights: ["学科榜不适用", "Not applicable to subject rankings", "分野別ランキングは対象外です"],
  customMode: ["自定义模式", "Custom mode", "カスタム設定"],
  defaultMode: ["默认权重", "Default weights", "標準の重み"],
  listLoading: ["正在加载完整榜单…", "Loading complete rankings…", "ランキングを読み込み中…"],
  weightsRequired: ["请至少启用一项大于 0 的权重。", "Enable at least one positive weight.", "少なくとも1項目の重みを0より大きくしてください。"],
  tableDescription: ["大学排名表，可横向滚动", "University rankings, horizontally scrollable", "大学ランキング表、横にスクロールできます"],
  loading: ['正在加载…', 'Loading…', '読み込み中…'],
  retry: ['重新加载', 'Try again', '再読み込み'],
  choose: ['请从榜单选择大学', 'Choose a university from the rankings', 'ランキングから大学を選択してください'],
  profile: ['院校详情', 'University profile', '大学情報'],
  results: ['找到 {count} 所大学', '{count} universities found', '{count}大学'],
  compare: ['对比 {name}', 'Compare {name}', '{name}を比較'],
  other: ['其他排名', 'Other rankings', 'その他のランキング'],
  rank: ['本站名次', 'Site rank', 'サイト順位'],
  subjectRank: ['学科名次', 'Subject rank', '分野別順位'],
  customRank: ['自定义名次', 'Custom rank', 'カスタム順位'],
  score: ['综合分', 'Score', '総合スコア'],
  loadingPeople: ['正在加载人物…', 'Loading people…', '人物を読み込み中…'],
  alumni: ['校友与人物', 'Alumni & people', '卒業生と人物'],
  newsImages: ['新闻配图', 'News photography', 'ニュース写真'],
  credits: ['图片来源与授权', 'Image credits & licenses', '画像のクレジットとライセンス'],
  campus: ['校园相册照片署名', 'Campus gallery credits', 'キャンパス写真のクレジット'],
  photos: ['校徽与主图 {count} 张', 'Logos and cover images · {count}', '校章とカバー写真 · {count}点'],
  photo: ['图片', 'Image', '画像'],
  hero: ['校园照片', 'Campus photograph', 'キャンパス写真'],
  logo: ['校徽', 'Logo', '校章'],
  original: ['原作', 'Original work', '原作品'],
  article: ['学校介绍与资料', 'University descriptions and facts', '大学の紹介と基本情報'],
  wiki: ['维基百科贡献者 · 节选与改编', 'Wikipedia contributors · Excerpts and adaptations', 'ウィキペディアの執筆者 · 抜粋と翻案'],
  us: ['美国校园安全与学生收入', 'US campus safety & student outcomes', '米国のキャンパス安全情報と学生の収入'],
  institution: ['统计机构', 'Reporting institution', '報告機関'],
  median6: ['入学后第 6 年收入中位数', 'Median earnings 6 years after entry', '入学6年後の収入の中央値'],
  median10: ['入学后第 10 年收入中位数', 'Median earnings 10 years after entry', '入学10年後の収入の中央値'],
  debt: ['毕业生联邦贷款债务中位数', 'Median federal debt of graduates', '卒業生の連邦学生ローン残高の中央値'],
  repayment3: ['进入还款 3 年后的还款率', '3-year repayment rate', '返済開始3年後の返済率'],
  borrowers: ['还款率为进入还款后 3 年内至少偿还 1 美元本金的借款人比例。', 'The repayment rate covers borrowers who repaid at least $1 of principal within three years.', '返済率は返済開始後3年以内に元本を1米ドル以上返済した人の割合です。'],
  earnings: ['收入统计对象为接受联邦资助、已工作且已离校的原学生。', 'Earnings cover federally aided former students who are working and no longer enrolled.', '収入の対象は連邦の支援を受け、現在は就業し在学していない元学生です。'],
  campusName: ['校区', 'Campus', 'キャンパス'],
  year: ['报告年份', 'Report year', '報告年'],
  category: ['报告类别', 'Category', '報告区分'],
  geography: ['地点', 'Location', '場所'],
  reports: ['校园安全事件报告数（件）', 'Campus incident reports (count)', 'キャンパスの事件報告数（件）'],
  missing: ['未披露', 'Undisclosed', '非公表'],
};

export function ui(locale, key, values = {}) {
  return messages[key][SITE_LOCALES.indexOf(locale)].replace(/\{(\w+)\}/g, (_, name) => values[name]);
}

const formats = new Map(SITE_LOCALES.map(locale => [locale,
  new Intl.NumberFormat(locale, {minimumFractionDigits:2, maximumFractionDigits:2})]));
export function score(value, locale) {
  return formats.get(locale).format(value);
}

export function localizedText(values, locale) {
  for (const lang of [locale, 'en', 'zh', 'ja']) {
    const text = values?.[lang];
    if (typeof text === 'string' && text.trim()) return {lang, text:text.trim()};
  }
  return null;
}
