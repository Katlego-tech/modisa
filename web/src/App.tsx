import { Navigate, Route, Routes } from "react-router";
import { useAuth } from "./auth/AuthProvider";
import { Shell } from "./components/Shell";
import About from "./pages/About";
import Fleet from "./pages/Fleet";
import NotFound from "./pages/NotFound";
import Rules from "./pages/Rules";
import SignIn from "./pages/SignIn";
import StressTest from "./pages/StressTest";
import Tickets from "./pages/Tickets";

function RequireSignIn() {
  const { status } = useAuth();
  return status === "signed-in" ? <Shell /> : <Navigate to="/signin" replace />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/signin" element={<SignIn />} />
      <Route element={<RequireSignIn />}>
        <Route path="/" element={<Navigate to="/tickets" replace />} />
        <Route path="/tickets" element={<Tickets />} />
        <Route path="/tickets/:ticketId" element={<Tickets />} />
        <Route path="/fleet" element={<Fleet />} />
        <Route path="/fleet/:labId" element={<Fleet />} />
        <Route path="/rules" element={<Rules />} />
        <Route path="/stress-test" element={<StressTest />} />
        <Route path="/about" element={<About />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}

