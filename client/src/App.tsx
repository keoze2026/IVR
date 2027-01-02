/**
 * Routing and global providers.
 *
 * Retry policy is deliberate: nothing below 500 is retried. A 403 will never
 * become a 200, and retrying into a 429 spends a budget shared by every
 * operator in the organisation.
 */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Suspense, lazy, type ComponentType, type ReactNode } from "react";
import {
  BrowserRouter,
  Navigate,
  Outlet,
  Route,
  Routes,
  useLocation,
  useOutletContext,
} from "react-router-dom";

import { AppShell } from "@/components/AppShell";
import { PulseLoader } from "@/components/styled/PulseLoader";
import { EmptyState, PageHeader } from "@/components/ui";
import { ApiError } from "@/lib/errors";
import { useAppIdentity } from "@/lib/pwa";
import { SessionProvider, useSession } from "@/lib/session";

import { LoginPage } from "@/features/auth/LoginPage";
import { CampaignsPage } from "@/features/campaigns/CampaignsPage";
import type { Campaign } from "@/types/domain";

/**
 * Screens are downloaded when first opened rather than all at sign-in. Only
 * the sign-in page and the first screen after it are in the main file.
 */
function page<M, K extends keyof M>(load: () => Promise<M>, name: K) {
  return lazy(async () => ({
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    default: (await load())[name] as M[K] & ComponentType<any>,
  }));
}

const AccessKeysPage = page(() => import("@/features/admin/AccessKeysPage"), "AccessKeysPage");
const PeoplePage = page(() => import("@/features/admin/PeoplePage"), "PeoplePage");
const billingPages = () => import("@/features/billing/BillingPages");
const TariffsPage = page(billingPages, "TariffsPage");
const WalletPage = page(billingPages, "WalletPage");
const CdrPage = page(() => import("@/features/calls/CallHistoryPage"), "CdrPage");
const dashboardPage = () => import("@/features/dashboard/DashboardPage");
const CallsBreakdownPage = page(dashboardPage, "CallsBreakdownPage");
const DashboardPage = page(dashboardPage, "DashboardPage");
const ActiveJobsPage = page(() => import("@/features/jobs/ActiveJobsPage"), "ActiveJobsPage");
const JobsPage = page(() => import("@/features/jobs/JobsPage"), "JobsPage");
const poolsPage = () => import("@/features/telephony/PoolsPage");
const AudioPoolsPage = page(poolsPage, "AudioPoolsPage");
const CliPoolsPage = page(poolsPage, "CliPoolsPage");
const AdminLoginPage = page(() => import("@/features/platform/AdminLoginPage"), "AdminLoginPage");
const adminPortal = () => import("@/features/platform/AdminPortal");
const AdminCreatePage = page(adminPortal, "AdminCreatePage");
const AdminEditPage = page(adminPortal, "AdminEditPage");
const AdminListPage = page(adminPortal, "AdminListPage");
const AdminOverviewPage = page(adminPortal, "AdminOverviewPage");
const callerIdsPage = () => import("@/features/admin/CallerIdsPage");
const CallerIdsPage = page(callerIdsPage, "CallerIdsPage");
const SettingsPage = page(callerIdsPage, "SettingsPage");
const CallDetailPage = page(() => import("@/features/calls/CallDetailPage"), "CallDetailPage");
const CallsTable = page(() => import("@/features/calls/CallsTable"), "CallsTable");
const CampaignCallsPage = page(() => import("@/features/campaigns/CampaignCallsPage"), "CampaignCallsPage");
const campaignDetailPage = () => import("@/features/campaigns/CampaignDetailPage");
const CampaignDetailLayout = page(campaignDetailPage, "CampaignDetailLayout");
const CampaignOverview = page(campaignDetailPage, "CampaignOverview");
const CampaignSettingsPage = page(() => import("@/features/campaigns/CampaignSettingsPage"), "CampaignSettingsPage");
const LivePage = page(() => import("@/features/campaigns/LivePage"), "LivePage");
const NewCampaignPage = page(() => import("@/features/campaigns/NewCampaignPage"), "NewCampaignPage");
const compliancePages = () => import("@/features/compliance/CompliancePages");
const CallingWindowsPage = page(compliancePages, "CallingWindowsPage");
const ConsentPage = page(compliancePages, "ConsentPage");
const DncPage = page(compliancePages, "DncPage");
const contactListsPage = () => import("@/features/contacts/ContactListsPage");
const ContactListDetailPage = page(contactListsPage, "ContactListDetailPage");
const ContactListsPage = page(contactListsPage, "ContactListsPage");
const FlowBuilderPage = page(() => import("@/features/flows/FlowBuilderPage"), "FlowBuilderPage");
const flowsPage = () => import("@/features/flows/FlowsPage");
const FlowVersionsPage = page(flowsPage, "FlowVersionsPage");
const FlowsPage = page(flowsPage, "FlowsPage");
const helpPages = () => import("@/features/support/HelpPages");
const HelpPage = page(helpPages, "HelpPage");
const ContactPage = page(helpPages, "ContactPage");
const SupportInbox = page(() => import("@/features/support/SupportInbox"), "SupportInbox");
const AdminArea = lazy(async () => {
  const { RequireAdmin, AdminShell } = await adminPortal();
  return {
    default: () => (
      <RequireAdmin>
        <AdminShell>
          <Suspense fallback={<Waiting />}>
            <Outlet />
          </Suspense>
        </AdminShell>
      </RequireAdmin>
    ),
  };
});

function Waiting({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex min-h-dvh items-center justify-center">
      <PulseLoader label={label} />
    </div>
  );
}

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      refetchOnWindowFocus: true,
      retry(failureCount, error) {
        if (error instanceof ApiError && error.status < 500) return false;
        return failureCount < 2;
      },
    },
    mutations: { retry: false },
  },
});

function RequireSession({ children }: { children: ReactNode }) {
  const { isAuthenticated, isLoading } = useSession();
  const location = useLocation();

  if (isLoading) {
    return <Waiting label="Checking your session" />;
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <>{children}</>;
}

/** Hands the loaded campaign down to the overview tab. */
function CampaignOverviewRoute() {
  const campaign = useOutletContext<Campaign>();
  return <CampaignOverview campaign={campaign} />;
}

function GlobalCalls() {
  return (
    <div className="space-y-6">
      <PageHeader
        title="Calls"
        subtitle="Every attempt and how it ended. Filter by outcome, or open a campaign to see only its calls."
      />
      <CallsTable />
    </div>
  );
}

/** Keeps the app name, icon and install details right for the area shown. */
function AppIdentity() {
  useAppIdentity(useLocation().pathname);
  return null;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <AppIdentity />
        <SessionProvider>
          <Suspense fallback={<Waiting />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/contact" element={<ContactPage />} />
            <Route path="/admin/login" element={<AdminLoginPage />} />

            {/* System administration. A separate area with its own sign-in:
                a platform administrator has no organisation, so none of the
                tenant-scoped screens below would have anything to show. */}
            <Route
              path="/admin"
              element={<AdminArea />}
            >
              <Route index element={<AdminOverviewPage />} />
              <Route path="support" element={<SupportInbox />} />
              <Route path=":resource" element={<AdminListPage />} />
              <Route path=":resource/new" element={<AdminCreatePage />} />
              <Route path=":resource/:id" element={<AdminEditPage />} />
            </Route>

            <Route
              element={
                <RequireSession>
                  <AppShell />
                </RequireSession>
              }
            >
              <Route index element={<Navigate to="/campaigns" replace />} />

              {/* --- campaigns ------------------------------------- */}
              <Route path="/campaigns" element={<CampaignsPage />} />
              <Route path="/dashboard" element={<DashboardPage />} />
              <Route path="/dashboard/breakdown" element={<CallsBreakdownPage />} />
              <Route path="/jobs" element={<JobsPage />} />
              <Route path="/jobs/active" element={<ActiveJobsPage />} />
              <Route path="/cdr" element={<CdrPage />} />
              <Route path="/audio-pools" element={<AudioPoolsPage />} />
              <Route path="/cli-pools" element={<CliPoolsPage />} />
              <Route path="/wallet" element={<WalletPage />} />
              <Route path="/tariffs" element={<TariffsPage />} />
              <Route path="/campaigns/new" element={<NewCampaignPage />} />
              <Route path="/campaigns/:id" element={<CampaignDetailLayout />}>
                <Route index element={<CampaignOverviewRoute />} />
                <Route path="live" element={<LivePage />} />
                <Route path="calls" element={<CampaignCallsPage />} />
                <Route path="settings" element={<CampaignSettingsPage />} />
              </Route>

              {/* --- contacts -------------------------------------- */}
              <Route path="/contact-lists" element={<ContactListsPage />} />
              <Route
                path="/contact-lists/:id"
                element={<ContactListDetailPage />}
              />

              {/* --- flows ----------------------------------------- */}
              <Route path="/flows" element={<FlowsPage />} />
              <Route path="/flows/:id" element={<FlowVersionsPage />} />
              <Route
                path="/flows/:id/versions/:versionId"
                element={<FlowBuilderPage />}
              />

              {/* --- calls ----------------------------------------- */}
              <Route path="/calls" element={<GlobalCalls />} />
              <Route path="/calls/:id" element={<CallDetailPage />} />

              {/* --- compliance ------------------------------------ */}
              <Route path="/compliance" element={<Outlet />}>
                <Route index element={<Navigate to="/compliance/dnc" replace />} />
                <Route path="dnc" element={<DncPage />} />
                <Route path="consent" element={<ConsentPage />} />
                <Route path="windows" element={<CallingWindowsPage />} />
              </Route>

              <Route path="/help" element={<HelpPage />} />

              {/* --- admin ----------------------------------------- */}
              <Route path="/caller-ids" element={<CallerIdsPage />} />
              <Route path="/access-keys" element={<AccessKeysPage />} />
              <Route path="/people" element={<PeoplePage />} />
              <Route path="/settings" element={<SettingsPage />} />

              <Route
                path="*"
                element={
                  <EmptyState
                    title="No such page"
                    description="Check the address, or head back to your campaigns."
                  />
                }
              />
            </Route>
          </Routes>
          </Suspense>
        </SessionProvider>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
