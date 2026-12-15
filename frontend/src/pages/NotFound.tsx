import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="page narrow">
      <h1>Page not found</h1>
      <p className="muted">That address does not match any page.</p>
      <p>
        <Link to="/">Home</Link> · <Link to="/courses">Browse courses</Link> · <Link to="/recommend">Get recommendations</Link>
      </p>
    </div>
  );
}
