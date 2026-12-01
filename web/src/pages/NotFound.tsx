import { Link } from "react-router";
import { NAV_LINKS } from "../components/Navbar";

export default function NotFound() {
  return (
    <div className="p-4 nav:p-6">
      <title>Page not found · Modisa</title>
      <h1 className="text-h1 font-semibold text-ink">Page not found</h1>
      <p className="mt-1 text-body text-muted">There is nothing at this address. Try one of the screens.</p>
      <ul className="mt-4 flex flex-col">
        {NAV_LINKS.map((l) => (
          <li key={l.to}>
            <Link to={l.to} className="inline-flex min-h-11 items-center text-body font-medium text-ink underline">
              {l.label}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}
