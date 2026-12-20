/** M11: total strength of every buff on a business after the server caps (the same rule as the production tick). */
import { useLanguage } from '@/context/LanguageContext';
import { useTranslation } from '@/lib/translations';
import { buffTimeLeft } from '@/components/BusinessBuffs';

const LANGS = ['en', 'ru', 'es', 'zh', 'fr', 'de', 'ja', 'ko', 'id'];
const T = {
  title: ['Total buff strength', 'Итоговая сила усилителей', 'Fuerza total de potenciadores', '增益总强度', 'Force totale des boosts', 'Gesamtstärke der Booster', 'ブーストの合計効果', '부스터 총 효과', 'Total kekuatan booster'],
  output: ['Output', 'Выпуск', 'Producción', '产量', 'Production', 'Ausstoß', '生産量', '생산량', 'Produksi'],
  inputs: ['Raw material use', 'Расход сырья', 'Consumo de materias primas', '原料消耗', 'Consommation de matières', 'Rohstoffverbrauch', '原料消費', '원자재 소비', 'Pemakaian bahan baku'],
  crit: ['Critical output chance', 'Шанс двойного выпуска', 'Probabilidad de producción doble', '双倍产出概率', 'Chance de production double', 'Chance auf doppelten Ausstoß', '2倍生産の確率', '2배 생산 확률', 'Peluang produksi ganda'],
  cap: ['cap', 'предел', 'límite', '上限', 'plafond', 'Grenze', '上限', '상한', 'batas'],
  capped: ['Buffs stack only up to the cap: output ×{o} at most, raw materials ×{i} at least, critical chance {c}% at most.',
    'Усилители складываются только до предела: выпуск не больше ×{o}, расход сырья не меньше ×{i}, шанс двойного выпуска не больше {c}%.',
    'Los potenciadores se suman solo hasta el límite: producción como máximo ×{o}, materias primas como mínimo ×{i}, probabilidad doble como máximo {c}%.',
    '增益叠加有上限：产量最多 ×{o}，原料消耗最少 ×{i}，双倍产出概率最多 {c}%。',
    'Les boosts se cumulent jusqu’au plafond : production ×{o} au plus, matières ×{i} au moins, chance double {c}% au plus.',
    'Booster addieren sich nur bis zur Grenze: Ausstoß höchstens ×{o}, Rohstoffe mindestens ×{i}, Chance auf doppelten Ausstoß höchstens {c}%.',
    'ブーストは上限まで重なります：生産量は最大 ×{o}、原料消費は最小 ×{i}、2倍生産の確率は最大 {c}%。',
    '부스터는 상한까지만 합산됩니다: 생산량 최대 ×{o}, 원자재 최소 ×{i}, 2배 생산 확률 최대 {c}%.',
    'Booster hanya bertumpuk sampai batas: produksi paling banyak ×{o}, bahan baku paling sedikit ×{i}, peluang ganda paling tinggi {c}%.'],
  until: ['First buff ends in {t}', 'Первый усилитель закончится через {t}', 'El primer potenciador termina en {t}', '首个增益将在 {t} 后结束', 'Le premier boost se termine dans {t}', 'Der erste Booster endet in {t}', '最初のブースト終了まで {t}', '첫 부스터 종료까지 {t}', 'Booster pertama berakhir dalam {t}'],
};
const tr = (key, lang) => T[key][Math.max(0, LANGS.indexOf(lang))] || T[key][0];
const fill = (s, v) => s.replace(/\{(\w)\}/g, (_, k) => v[k]);
const num = (x, lang) => Number(x).toLocaleString(lang, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const pct = (x, lang) => Number(x * 100).toLocaleString(lang, { maximumFractionDigits: 1 });

export default function ProductionEffects({ business }) {
  const { language: lang } = useLanguage();
  const { t } = useTranslation(lang);
  const fx = business?.production_effects;
  const stack = fx?.stack;
  if (!stack) return null;
  const limited = new Set(fx.limited || []);
  const rows = [
    ['output', `×${num(stack.output, lang)}`, Math.abs(stack.output - 1) > 1e-9],
    ['inputs', `×${num(stack.inputs, lang)}`, Math.abs(stack.inputs - 1) > 1e-9],
    ['crit', `${pct(stack.critical_chance, lang)}%`, stack.critical_chance > 0, 'critical_chance'],
  ].filter((r) => r[2]);
  if (!rows.length) return null;
  const caps = fx.caps || {};
  const live = fx.next_expiry && new Date(fx.next_expiry).getTime() > Date.now();
  return (
    <div className="rounded-xl border border-emerald-400/30 bg-emerald-500/5 p-3 space-y-1.5" data-testid="production-effects">
      <div className="text-[11px] uppercase tracking-wider text-emerald-300">{tr('title', lang)}</div>
      {rows.map(([key, value, , field]) => (
        <div key={key} className="flex items-center justify-between gap-2 text-sm" data-testid={`production-effect-${key}`}>
          <span className="text-white/80">{tr(key, lang)}</span>
          <span className="font-mono font-bold text-white">
            {value}
            {limited.has(field || key) && <span className="ml-1 text-amber-300 text-xs font-sans">({tr('cap', lang)})</span>}
          </span>
        </div>
      ))}
      {fx.caps_applied && caps.output && (
        <div className="text-[11px] text-text-muted">
          {fill(tr('capped', lang), { o: num(caps.output, lang), i: num(caps.inputs, lang), c: pct(caps.critical_chance, lang) })}
        </div>
      )}
      {live && <div className="text-[11px] text-emerald-200">{fill(tr('until', lang), { t: buffTimeLeft(fx.next_expiry, t) })}</div>}
    </div>
  );
}
