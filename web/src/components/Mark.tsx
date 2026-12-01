import { Link } from "react-router";

export function CrookIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path d="M7 19V7a4 4 0 0 1 8 0v1.5" stroke="#0b0c0d" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function Mark() {
  return (
    <Link to="/tickets" className="inline-flex items-center gap-2 rounded-control text-lead font-semibold text-ink no-underline">
      <CrookIcon />
      Modisa
    </Link>
  );
}
