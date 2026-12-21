export type Language = 'zh' | 'en' | 'ja';
export const languages: Language[] = ['zh','en','ja'];
export const provinceNames: Record<number, string> = {
  11:'Beijing',12:'Tianjin',13:'Hebei',14:'Shanxi',15:'Inner Mongolia',21:'Liaoning',22:'Jilin',23:'Heilongjiang',
  31:'Shanghai',32:'Jiangsu',33:'Zhejiang',34:'Anhui',35:'Fujian',36:'Jiangxi',37:'Shandong',
  41:'Henan',42:'Hubei',43:'Hunan',44:'Guangdong',45:'Guangxi',46:'Hainan',50:'Chongqing',51:'Sichuan',
  52:'Guizhou',53:'Yunnan',54:'Tibet',61:'Shaanxi',62:'Gansu',63:'Qinghai',64:'Ningxia',65:'Xinjiang',
};

const copy = {
  title:['高考录取分数线','Gaokao admission scores','中国大学入試の合格最低点'],
  choose:['选择招生省','Select a province','出願地域を選択'],
  province:['招生省','Province','出願地域'],
  year:['年份','Year','年度'],
  subject:['科类','Track','科類'],
  batch:['批次','Round','募集区分'],
  type:['招生类型','Admission type','募集種別'],
  all:['全部','All','すべて'],
  lines:['院校与专业组录取线','University and group scores','大学・専攻グループ別の最低点'],
  search:['专业录取线','Major admission scores','専攻別の最低点'],
  findMajor:['搜索专业名或专业类','Search majors or categories','専攻名・分類を検索'],
  school:['院校','University','大学'],
  group:['专业组','Group','専攻グループ'],
  major:['专业','Major','専攻'],
  category:['专业类','Category','専攻分類'],
  code:['专业代码','Major code','専攻コード'],
  requirement:['选科要求','Required subjects','選択科目'],
  score:['最低分（分）','Min. score (pts)','最低点（点）'],
  rank:['最低位次','Min. rank','最低順位'],
  groupLine:['关联专业组线','Matched group','対応グループ'],
  previous:['上一页','Previous','前へ'],
  next:['下一页','Next','次へ'],
  page:['页码','Page','ページ'],
  noMatches:['请调整筛选条件。','Try changing the filters.','検索条件を変更してください。'],
  error:['请重新加载录取记录。','Please reload admission records.','合格記録を再読み込みしてください。'],
  retry:['重试','Retry','再試行'],
  loading:['正在读取录取数据…','Loading records…','読み込み中…'],
  profile:['院校详情','University profile','大学情報'],
  reset:['重置筛选','Reset filters','条件をリセット'],
  records:['条记录','records','件'],
};
export function labels(locale: Language) {
  return Object.fromEntries(Object.entries(copy).map(([key, values]) => [key, values[languages.indexOf(locale)]])) as Record<keyof typeof copy, string>;
}
