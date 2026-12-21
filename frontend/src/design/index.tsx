// Design 46, stage 1: the three looks as working screens. Mounted at /design by the development server only
// (src/App.tsx); a production build does not contain this folder.
import { Route, Routes, useParams, useSearchParams } from "react-router";
import "./design.css";
import "./screens.css";
import "../styles/looks/legacy.css";
import "../styles/looks/a.css";
import "../styles/looks/b.css";
import "../styles/looks/c.css";
import "../styles/looks/lab.css";
import { RunsPage } from "../lab/RunsPage";
import { TopologyPage } from "../lab/TopologyPage";
import { NotFound } from "../shell/NotFound";
import { ComparePage } from "./ComparePage";
import { HomeScreen } from "./HomeScreen";
import { LabLook } from "./LabLook";
import { lookOf } from "./looks";
import { PartsPage } from "./PartsPage";
import { ResultScreen } from "./ResultScreen";
import { ReviewScreen } from "./ReviewScreen";

function Screen({ name }: { name: "review" | "result" | "home" }) {
  const { look } = useParams();
  const [params] = useSearchParams();
  const chosen = lookOf(look);
  // a look or a state is a fresh screen: local edits never carry over from another one
  if (name === "review") return <ReviewScreen key={`${chosen.id}-${params.get("state") ?? ""}`} look={chosen} />;
  if (name === "result") return <ResultScreen key={chosen.id} look={chosen} />;
  return <HomeScreen key={chosen.id} look={chosen} />;
}

export function DesignRoutes() {
  return (
    <Routes>
      <Route index element={<ComparePage />} />
      <Route path="parts" element={<PartsPage />} />
      <Route path=":look/review" element={<Screen name="review" />} />
      <Route path=":look/result" element={<Screen name="result" />} />
      <Route path=":look/home" element={<Screen name="home" />} />
      <Route path=":look/lab" element={<LabLook />}>
        <Route path="runs" element={<RunsPage />} />
        <Route path="runs/:runId" element={<TopologyPage />} />
      </Route>
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
