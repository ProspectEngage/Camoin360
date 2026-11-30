import { useEffect, useState } from "react";
import {
  clearAuthToken,
  getAllowedDashboardViews,
  getAuthToken,
  getCurrentUser,
  getDefaultDashboardView,
  getPreferredAllowedDashboardView,
  loginUser,
  onUnauthorized,
  savePreferredDashboardView,
} from "./auth";
import { BackgroundProcessingProvider } from "./backgroundProcessing";
import AdminDashboard from "./adminDashboard";
import LandingPage from "./landingPage";
import LegalPage from "./legalPages";
import Login from "./login";
import QuickBooksSettings from "./QuickBooksSettings";
import ConsultingDashboard from "./consultingDashboard";
import ManagementDashboard from "./managementDashboard";
import ProspectingDashboard from "./prospectingDashboard";

export default function App() {
  const [isLoggedIn, setIsLoggedIn] = useState(() => Boolean(getAuthToken()));
  const [currentUser, setCurrentUser] = useState(getCurrentUser);
  const [dashboardView, setDashboardView] = useState(() => getPreferredAllowedDashboardView(getCurrentUser()));

  useEffect(() => {
    return onUnauthorized(() => {
      setIsLoggedIn(false);
      setCurrentUser(null);
    });
  }, []);

  async function handleLogin(credentials, nextDashboardView) {
    const user = await loginUser(credentials);
    const allowedDashboardViews = getAllowedDashboardViews(user);
    const requestedManagementView = /^\/management(?:\/|$)/.test(window.location.pathname) &&
      allowedDashboardViews.some((option) => option.value === "management");
    const resolvedDashboardView = requestedManagementView
      ? "management"
      : allowedDashboardViews.some((option) => option.value === nextDashboardView)
        ? nextDashboardView
        : getDefaultDashboardView(user);

    savePreferredDashboardView(resolvedDashboardView);
    setCurrentUser(user);
    setDashboardView(resolvedDashboardView);
    setIsLoggedIn(true);
  }

  function handleLogout() {
    clearAuthToken();
    setIsLoggedIn(false);
    setCurrentUser(null);
  }

  if (window.location.pathname === "/terms") {
    return <LegalPage type="terms" />;
  }

  if (window.location.pathname === "/privacy") {
    return <LegalPage type="privacy" />;
  }

  if (isLoggedIn) {
    if (window.location.pathname === "/settings/integrations/quickbooks") {
      return <BackgroundProcessingProvider><QuickBooksSettings onLogout={handleLogout} /></BackgroundProcessingProvider>;
    }

    const allowedDashboardViews = getAllowedDashboardViews(currentUser);
    const requestedManagementView = /^\/management(?:\/|$)/.test(window.location.pathname) &&
      allowedDashboardViews.some((option) => option.value === "management");
    const resolvedDashboardView = requestedManagementView
      ? "management"
      : allowedDashboardViews.some((option) => option.value === dashboardView)
      ? dashboardView
      : getDefaultDashboardView(currentUser);

    if (resolvedDashboardView === "admin") {
      return <BackgroundProcessingProvider><AdminDashboard onLogout={handleLogout} /></BackgroundProcessingProvider>;
    }

    if (resolvedDashboardView === "management") {
      return <BackgroundProcessingProvider><ManagementDashboard onLogout={handleLogout} /></BackgroundProcessingProvider>;
    }

    if (resolvedDashboardView === "prospecting") {
      return <BackgroundProcessingProvider><ProspectingDashboard onLogout={handleLogout} /></BackgroundProcessingProvider>;
    }

    if (resolvedDashboardView === "consulting") {
      return <BackgroundProcessingProvider><ConsultingDashboard onLogout={handleLogout} /></BackgroundProcessingProvider>;
    }

    return <BackgroundProcessingProvider><LandingPage onLogout={handleLogout} /></BackgroundProcessingProvider>;
  }

  return <Login onLogin={handleLogin} />;
}
