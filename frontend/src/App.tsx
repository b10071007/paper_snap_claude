import { NavLink, Route, Routes } from "react-router-dom";
import ClassicsPage from "./pages/ClassicsPage";
import JobsPage from "./pages/JobsPage";
import PaperDetailPage from "./pages/PaperDetailPage";
import PaperListPage from "./pages/PaperListPage";

export default function App() {
  return (
    <div className="app">
      <header className="topbar">
        <NavLink to="/" className="brand">
          Paper Snap
        </NavLink>
        <nav>
          <NavLink to="/" end>
            論文
          </NavLink>
          <NavLink to="/classics">365 經典</NavLink>
          <NavLink to="/jobs">排程</NavLink>
        </nav>
      </header>
      <main className="content">
        <Routes>
          <Route path="/" element={<PaperListPage />} />
          <Route path="/papers/:id" element={<PaperDetailPage />} />
          <Route path="/classics" element={<ClassicsPage />} />
          <Route path="/jobs" element={<JobsPage />} />
          <Route path="*" element={<p className="muted">找不到這個頁面。</p>} />
        </Routes>
      </main>
    </div>
  );
}
