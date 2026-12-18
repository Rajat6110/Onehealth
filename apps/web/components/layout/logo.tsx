export function Logo({ className = "h-6 w-6" }: { className?: string }) {
  // Three interlocking rings: human, animal, environment.
  return (
    <svg viewBox="0 0 32 32" className={className} aria-hidden>
      <circle cx="12" cy="13" r="7.5" fill="none" stroke="#176B68" strokeWidth="2.4" />
      <circle cx="20" cy="13" r="7.5" fill="none" stroke="#3575A3" strokeWidth="2.4" />
      <circle cx="16" cy="20" r="7.5" fill="none" stroke="#D99B37" strokeWidth="2.4" />
    </svg>
  );
}
