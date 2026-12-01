type HeaderProps = {
  highContrast: boolean;
  onToggleContrast: () => void;
};

export default function Header({ highContrast, onToggleContrast }: HeaderProps) {
  return (
    <header className="site-header sticky top-0 z-[1100] border-b border-slate-800 bg-slate-950 text-white">
      {/* Wraps the button below the title when large text leaves no room beside it. */}
      <div className="mx-auto flex min-h-14 max-w-7xl flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-1.5 sm:px-6">
        <h1 className="text-lg font-extrabold tracking-tight sm:text-xl">
          UNLV <span className="text-red-500">Parking</span>
        </h1>

        <button
          type="button"
          onClick={onToggleContrast}
          aria-pressed={highContrast}
          className="min-h-11 rounded-lg border border-slate-400 px-3 text-sm font-semibold transition hover:border-white aria-pressed:border-yellow-300 aria-pressed:bg-yellow-300 aria-pressed:text-black"
        >
          High contrast
        </button>
      </div>
    </header>
  );
}
