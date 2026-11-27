import { Outlet, Route, Routes } from 'react-router-dom'
import { LoginPage } from '@/features/auth/AuthPages'
import { RegisterPage } from '@/features/registration/RegisterPage'
import { RedirectIfAuthed, RequireAuth } from '@/features/auth/RequireAuth'
import { AccountDetailPage } from '@/features/bank/AccountDetailPage'
import { BankPage } from '@/features/bank/BankPage'
import { FamiliesPage } from '@/features/family/FamiliesPage'
import { FamilyHomePage } from '@/features/family/FamilyHomePage'
import { LocationPage } from '@/features/location/LocationPage'
import { LocationSharingProvider } from '@/features/location/LocationSharingProvider'
import { NotesPage } from '@/features/notes/NotesPage'
import { RealtimeProvider } from '@/features/notifications/RealtimeProvider'
import { NotFoundPage } from '@/pages/NotFoundPage'

export function App() {
  return (
    <Routes>
      <Route path="/login" element={<RedirectIfAuthed><LoginPage /></RedirectIfAuthed>} />
      <Route path="/register" element={<RedirectIfAuthed><RegisterPage /></RedirectIfAuthed>} />
      <Route element={<RequireAuth><RealtimeProvider><LocationSharingProvider><Outlet /></LocationSharingProvider></RealtimeProvider></RequireAuth>}>
        <Route path="/" element={<FamiliesPage />} />
        <Route path="/families/:familyId" element={<FamilyHomePage />} />
        <Route path="/families/:familyId/notes" element={<NotesPage />} />
        <Route path="/families/:familyId/bank" element={<BankPage />} />
        <Route path="/families/:familyId/bank/accounts/:accountId" element={<AccountDetailPage />} />
        <Route path="/families/:familyId/location" element={<LocationPage />} />
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  )
}
