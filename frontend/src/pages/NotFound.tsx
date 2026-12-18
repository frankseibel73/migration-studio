import { Link } from "react-router-dom";

export default function NotFound() {
  return (
    <main className="page">
      <h1>Page not found</h1>
      <p className="page__lede">
        This address doesn't match any page. <Link to="/">Go to projects</Link>.
      </p>
    </main>
  );
}
