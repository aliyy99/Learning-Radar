import { NavLink, Outlet, useLocation } from 'react-router-dom'

function NavItem({ to, children, end }) {
  return (
    <NavLink
      to={to}
      end={end}
      className={({ isActive }) =>
        `block whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium ${
          isActive ? 'bg-white/15 text-white' : 'text-blue-100 hover:bg-white/10 hover:text-white'
        }`
      }
    >
      {children}
    </NavLink>
  )
}

export default function Layout() {
  const assessmentId = useLocation().pathname.match(/^\/assessments\/(\d+)/)?.[1]
  return (
    <div className="min-h-screen lg:flex">
      <aside className="no-print bg-brand-dark text-white lg:sticky lg:top-0 lg:h-screen lg:w-60 lg:shrink-0 lg:overflow-y-auto">
        <div className="flex items-center gap-2 px-5 py-5">
          <img src="/radar.svg" alt="" className="h-8 w-8" />
          <div>
            <p className="font-semibold leading-tight">Learning Radar</p>
            <p className="text-xs text-blue-200">Teacher dashboard</p>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 lg:block lg:space-y-1">
          <NavItem to="/" end>
            Home
          </NavItem>
          <NavItem to="/assessments/new">New assessment</NavItem>
          {assessmentId && (
            <>
              <p className="hidden px-3 pt-4 text-xs font-semibold uppercase tracking-wide text-blue-300 lg:block">
                Assessment #{assessmentId}
              </p>
              <NavItem to={`/assessments/${assessmentId}/answers`}>Answer entry</NavItem>
              <NavItem to={`/assessments/${assessmentId}/diagnosis`}>Learning map</NavItem>
              <NavItem to={`/assessments/${assessmentId}/recommendations`}>Teaching recommendations</NavItem>
            </>
          )}
        </nav>
        <p className="hidden px-5 pt-6 text-xs leading-relaxed text-blue-200 lg:block">
          “From the student’s wrong answer to the teacher’s right intervention.”
        </p>
      </aside>
      <main className="flex-1 px-4 py-6 sm:px-8 lg:min-w-0 lg:py-8">
        <div className="mx-auto max-w-7xl">
          <Outlet />
        </div>
      </main>
    </div>
  )
}
