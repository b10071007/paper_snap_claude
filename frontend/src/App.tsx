import { Link, NavLink, Route, Routes, useLocation } from "react-router-dom";
import ClassicsPage from "./pages/ClassicsPage";
import JobsPage from "./pages/JobsPage";
import PaperDetailPage from "./pages/PaperDetailPage";
import PaperListPage from "./pages/PaperListPage";

export default function App() {
  const { pathname } = useLocation();
  // A paper's detail page belongs to the "論文" tab.
  const papersActive = pathname === "/" || pathname.startsWith("/papers/");
  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand">
            <span className="seal">摘</span>
            <span className="brand-text">
              <strong>Paper Snap</strong>
              <small>每日 AI 論文摘要</small>
            </span>
          </Link>
          <nav className="nav">
            <NavLink to="/" className={() => (papersActive ? "active" : "")}>
              論文
            </NavLink>
            <NavLink to="/classics">365 經典</NavLink>
            <NavLink to="/jobs">排程</NavLink>
          </nav>
        </div>
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<PaperListPage />} />
          <Route path="/papers/:id" element={<PaperDetailPage />} />
          <Route path="/classics" element={<ClassicsPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="*" element={<p className="empty">找不到這個頁面。</p>} />
        </Routes>
      </main>
      <footer className="site-footer">
        論文來源 arXiv · 摘要由 Claude 閱讀全文後整理，內容以原論文為準
      </footer>
    </div>
  );
}
