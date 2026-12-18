/**
 * Instructor weekly timetable PDF: endpoints exist, both portals wire the
 * download buttons, branding text is present, and admin.js never calls the
 * non-existent token() helper (regression).
 */
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const portal = fs.readFileSync(path.join(root, 'frontend', 'js', 'portal.js'), 'utf8');
const admin = fs.readFileSync(path.join(root, 'frontend', 'js', 'admin.js'), 'utf8');
const sessionsPy = fs.readFileSync(path.join(root, 'backend', 'app', 'api', 'v1', 'sessions.py'), 'utf8');
const adminPy = fs.readFileSync(path.join(root, 'backend', 'app', 'api', 'v1', 'admin.py'), 'utf8');
const timetable = fs.readFileSync(path.join(root, 'backend', 'app', 'services', 'timetable.py'), 'utf8');
const reqs = fs.readFileSync(path.join(root, 'backend', 'requirements.txt'), 'utf8');

let failures = 0;
function check(ok, label) {
    if (ok) console.log(`✓ ${label}`);
    else { console.error(`✗ ${label}`); failures++; }
}

// backend routes
check(sessionsPy.includes('@router.get("/weekly-timetable")'),
    'sessions.py exposes GET /sessions/weekly-timetable (instructor self)');
check(sessionsPy.indexOf('/weekly-timetable') < sessionsPy.indexOf('@router.get("/{session_id}")'),
    'timetable route registered before /{session_id}');
check(adminPy.includes('@router.get("/instructors/{instructor_id}/weekly-timetable")'),
    'admin.py exposes GET /admin/instructors/{id}/weekly-timetable');

// branding + requirements
check(timetable.includes('ChankArts Music Academy'), 'PDF carries the ChankArts brand name');
check(timetable.includes('Valid for:'), 'PDF shows the validity week');
check(timetable.includes('may be rescheduled'), 'PDF carries the reschedule notice');
check(timetable.includes('Fixed weekly pattern'), 'PDF lists the fixed weekly pattern');
check(/reportlab==/.test(reqs), 'reportlab pinned in requirements.txt');

// instructor portal button
check(/download-timetable/.test(portal), 'portal.js has the Timetable (PDF) action');
check(/sessions\/weekly-timetable/.test(portal), 'portal.js hits the timetable endpoint');
check(/Timetable \(PDF\)/.test(portal), 'portal Classes header shows the download button');

// admin button + helper
check(/downloadInstructorTimetable/.test(admin), 'admin.js defines downloadInstructorTimetable');
check(/weekly-timetable\?week=/.test(admin), 'admin.js hits the timetable endpoint');
check(/Timetable \(PDF\)/.test(admin), 'instructors table has the Timetable (PDF) button');

// regression: token() does not exist in admin.js
check(!/\btoken\(\)/.test(admin), 'admin.js never calls the non-existent token() helper');

if (failures) {
    console.error(`${failures} check(s) failed`);
    process.exit(1);
}
console.log('all weekly-timetable checks passed');
