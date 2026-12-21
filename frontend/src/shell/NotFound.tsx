import { Link } from "react-router";
import { BrandMark } from "../ui";

/** An address that leads nowhere: the frame's header stays, and the message with the two ways back hangs from its left edge. */
export function NotFound() {
  return (
    <div className="app-root theme-service">
      <header className="app-header">
        <Link to="/" className="brand" aria-label="PrivFrame 홈">
          <BrandMark />
          PrivFrame
        </Link>
      </header>
      <main className="not-found">
        <h1 className="not-found-title">없는 페이지입니다</h1>
        <p className="not-found-text">주소가 바뀌었거나 잘못 적힌 주소입니다. (404)</p>
        <div className="not-found-actions">
          <Link to="/" className="btn btn-secondary">
            서비스로
          </Link>
          <Link to="/lab" className="btn btn-secondary">
            실험실로
          </Link>
        </div>
      </main>
    </div>
  );
}
