export default function RewardState({ completed, reason, lang }) {
  if (!completed && !reason) return null;
  const ru = lang === 'ru';
  return <div role="status" className={'mt-3 rounded-xl border p-3 text-sm leading-relaxed ' +
    (completed ? 'border-green-400/30 bg-green-500/10 text-green-300' : 'border-amber-400/30 bg-amber-400/5 text-amber-200')}>
    <strong>{completed ? (ru ? 'Награда получена' : 'Reward claimed') : (ru ? 'Награда ожидает получения' : 'Reward pending')}</strong>
    {!completed && <p className="mt-1 text-xs text-gray-200">{reason}</p>}
  </div>;
}
