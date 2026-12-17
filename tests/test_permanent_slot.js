/**
 * Permanent slot flow: the admin portal offers a one-action "Permanent slot"
 * (weekly timetable row + upcoming dated sessions) wired to
 * POST /admin/students/{id}/permanent-slot.
 */
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const adminJs = fs.readFileSync(path.join(root, 'frontend', 'js', 'admin.js'), 'utf8');
const adminPy = fs.readFileSync(path.join(root, 'backend', 'app', 'api', 'v1', 'admin.py'), 'utf8');

let failures = 0;
function check(ok, label) {
    if (ok) console.log(`✓ ${label}`);
    else { console.error(`✗ ${label}`); failures++; }
}

// backend endpoint
check(/@router\.post\("\/students\/\{student_id\}\/permanent-slot"\)/.test(adminPy),
    'admin.py exposes POST /students/{id}/permanent-slot');
check(/class PermanentSlotIn\(BaseModel\)/.test(adminPy), 'PermanentSlotIn request model exists');
check(/student\.permanent_slot_set/.test(adminPy), 'permanent-slot writes an audit entry');
check(/held_for_reschedule/.test(adminPy), 'plan-cap extras are held free for reschedules');
check(/skipped_duplicates/.test(adminPy), 'duplicate dates are skipped (idempotent re-run)');

// frontend wiring
check(/wsPermanentToggle\(\)/.test(adminJs) && /wsPermanentSave\(\)/.test(adminJs),
    'admin.js defines the permanent-slot toggle/save handlers');
check(/permanent-slot`/.test(adminJs) || /\/permanent-slot/.test(adminJs),
    'admin.js POSTs to the permanent-slot endpoint');
check(/Permanent slot…/.test(adminJs), 'Permanent slot button rendered in the timetable section');
check(/id="psDay"/.test(adminJs) && /id="psStart"/.test(adminJs) && /id="psMonths"/.test(adminJs),
    'permanent-slot form has day/time/months fields');
check(/wsPermanentToggle\(\) \{ wsPermanentToggle\(\); \}/.test(adminJs),
    'handlers exposed on the Admin object');

if (failures) {
    console.error(`${failures} check(s) failed`);
    process.exit(1);
}
console.log('all permanent-slot checks passed');
