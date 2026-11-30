import { Center, Loader } from '@mantine/core';
import { Navigate, Route, Routes } from 'react-router-dom';

import { useAuth } from './auth';
import Layout from './components/Layout';
import AuditPage from './pages/Audit';
import CandidatesPage from './pages/Candidates';
import LoginPage from './pages/Login';
import SettingsPage from './pages/Settings';
import TemplatesPage from './pages/Templates';
import ScenariosPage from './pages/Scenarios';
import ScenarioEditor from './pages/ScenarioEditor';
import CampaignsPage from './pages/Campaigns';
import CampaignDetail from './pages/CampaignDetail';
import InterviewsPage from './pages/Interviews';
import InboxPage from './pages/Inbox';
import AnalyticsPage from './pages/Analytics';
import UsersPage from './pages/Users';
import VacanciesPage from './pages/Vacancies';

export default function App() {
  const { user, loading, can } = useAuth();
  if (loading)
    return (
      <Center h="100vh">
        <Loader />
      </Center>
    );
  if (!user)
    return (
      <Routes>
        <Route path="*" element={<LoginPage />} />
      </Routes>
    );
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Navigate to="/candidates" replace />} />
        <Route path="/candidates" element={<CandidatesPage />} />
        <Route path="/vacancies" element={<VacanciesPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/templates" element={<TemplatesPage />} />
        <Route path="/scenarios" element={<ScenariosPage />} />
        <Route path="/scenarios/:id" element={<ScenarioEditor />} />
        <Route path="/campaigns" element={<CampaignsPage />} />
        <Route path="/campaigns/:id" element={<CampaignDetail />} />
        <Route path="/slots" element={<InterviewsPage />} />
        <Route path="/inbox" element={<InboxPage />} />
        <Route path="/analytics" element={<AnalyticsPage />} />
        {can('admin') && <Route path="/users" element={<UsersPage />} />}
        {can('admin', 'lead') && <Route path="/audit" element={<AuditPage />} />}
        <Route path="*" element={<Navigate to="/candidates" replace />} />
      </Route>
    </Routes>
  );
}
