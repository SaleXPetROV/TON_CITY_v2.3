/**
 * PageHeader component - renders title with space for mobile burger menu
 * The burger button itself is in MobileNav (fixed position)
 * Usage: <PageHeader icon={<Building2 />} title="МОИ БИЗНЕСЫ" rightContent={...} actionButtons={...} />
 * - rightContent: Full action buttons (shown on desktop, stacked on mobile)
 * - actionButtons: Always shown in right corner (refresh, filter icons)
 * - help: the screen id of the «?» button (opens the «Справочник» articles about this screen)
 */
import WikiHelp from '@/wiki/WikiHelp';

export default function PageHeader({ icon, title, rightContent, actionButtons, closeButton, subtitle, help, className = '' }) {
  return (
    <div className={`tg-header-pad ${className}`}>
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <h1 className="text-base sm:text-lg lg:text-2xl font-bold text-white flex items-center gap-2 font-unbounded uppercase tracking-tight truncate">
            {icon}
            <span className="truncate">{title}</span>
          </h1>
        </div>
        {/* Action buttons, the «Справочник» (?) and the page close (✕) — one group in the right corner, ✕ right-most.
            (Two separate groups were spread apart by justify-between: the ? ended up in the middle of the row.) */}
        {(actionButtons || help || closeButton) && (
          <div className="flex items-center gap-1.5 flex-shrink-0">
            {actionButtons}
            {help && <WikiHelp screen={help} className="sm" />}
            {closeButton}
          </div>
        )}
        {/* Full rightContent only on desktop */}
        {rightContent && !actionButtons && !help && <div className="hidden sm:flex items-center gap-2 flex-shrink-0">{rightContent}</div>}
      </div>
      {subtitle && <p className="text-text-muted text-xs sm:text-sm mt-1">{subtitle}</p>}
      {/* Full rightContent below title on mobile */}
      {rightContent && <div className="sm:hidden mt-2">{rightContent}</div>}
    </div>
  );
}
