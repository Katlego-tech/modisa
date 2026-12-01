export function LoadError({ message = "Could not load this. Try again.", onRetry }: { message?: string; onRetry: () => void }) {
  return (
    <div role="alert" className="text-body text-ink">
      <p>{message}</p>
      <button type="button" onClick={onRetry} className="mt-1 h-9 font-medium underline">
        Try again
      </button>
    </div>
  );
}

export function Bars({ rows = 3, className = "" }: { rows?: number; className?: string }) {
  return (
    <div aria-hidden="true" className={`flex flex-col gap-2 ${className}`}>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="h-4 rounded-chip bg-raised" style={{ width: `${90 - i * 15}%` }} />
      ))}
    </div>
  );
}
