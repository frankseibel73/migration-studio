import { Outlet, Route, Routes } from "react-router-dom";
import AppHeader from "./components/AppHeader";
import NotFound from "./pages/NotFound";
import ProjectList from "./pages/ProjectList";
import ProjectWorkspace from "./pages/ProjectWorkspace";
import Settings from "./pages/Settings";

function Shell() {
  return (
    <>
      <AppHeader />
      <Outlet />
    </>
  );
}

export default function App() {
  return (
    <Routes>
      <Route element={<Shell />}>
        <Route path="/" element={<ProjectList />} />
        <Route path="/projects/:id" element={<ProjectWorkspace />} />
        <Route path="/projects/:id/:step" element={<ProjectWorkspace />} />
        <Route path="/settings" element={<Settings />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
