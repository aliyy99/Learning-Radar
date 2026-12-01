// Check before `npm run dev` (in the frontend folder):
// - If port 5173 is taken, explains which process holds it and stops (instead of Vite's lock error)
// - Warns if the backend (8000) is down; the frontend still starts
import { describeBusyPort, isPortInUse } from '../../scripts/devtools.mjs'

const busy = await describeBusyPort(5173, 'Frontend (Vite)')
if (busy) {
  console.error(`\n${busy}\n`)
  process.exit(1)
}
if (!(await isPortInUse(8000))) {
  console.warn(
    '\n⚠ Backend (port 8000) is not running — the UI will open but data cannot be loaded.\n' +
      '  In a separate terminal:  cd backend  →  .venv\\Scripts\\python -m uvicorn app.main:app --reload --port 8000\n' +
      '  Or, to start both together, in the project root:  npm run dev\n',
  )
}
