import { Link, Outlet, createRootRoute } from '@tanstack/react-router'

export const Route = createRootRoute({
  component: Shell,
  notFoundComponent: () => (
    <p className="px-4 py-6 text-ink-2">
      No such page.{' '}
      <Link to="/" className="underline">
        Back to the start
      </Link>
      .
    </p>
  ),
})

function Shell() {
  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-20 border-b border-rule bg-surface">
        <div className="flex h-11 items-center gap-4 px-4">
          <Link to="/" className="font-semibold tracking-tight text-ink">
            lite-prompt
          </Link>
        </div>
      </header>
      <main className="flex-1">
        <Outlet />
      </main>
    </div>
  )
}
