/**
 * Achievement celebration photos: the four student photos ship as bundled
 * assets, are linked to achievements by an exact student+title mapping
 * (seed script + preview seed), and the portal renders them as the grand
 * "Proud Moments" gallery — never cropped, never guessed.
 */
const fs = require('fs');
const path = require('path');

const root = path.join(__dirname, '..');
const portal = fs.readFileSync(path.join(root, 'frontend', 'js', 'portal.js'), 'utf8');
const preview = fs.readFileSync(path.join(root, 'frontend', 'js', 'preview-api.js'), 'utf8');
const css = fs.readFileSync(path.join(root, 'frontend', 'css', 'portal.css'), 'utf8');
const seedScript = fs.readFileSync(
    path.join(root, 'backend', 'scripts', 'seed_achievement_photos.py'), 'utf8');
const serializer = fs.readFileSync(
    path.join(root, 'backend', 'app', 'api', 'v1', 'achievements.py'), 'utf8');

const PHOTO_DIR = path.join(root, 'frontend', 'assets', 'achievement-photos');
const EXPECTED = [
    ['prakhyaat-verma-rsl-ukulele.jpg', 'Prakhyaat Verma', 'Rockschool Ukulele Entry Level — Distinction'],
    ['raina-singh-trinity-keyboard-initial.jpg', 'Raina Singh', 'Trinity Initial Electronic Keyboard — Distinction'],
    ['sana-muttalli-trinity-keyboard-initial.jpg', 'Sana Muttalli', 'Trinity Initial Electronic Keyboard — Distinction'],
    ['siri-hosangadi-trinity-keyboard-initial.jpg', 'Siri Hosangadi', 'Trinity Initial Electronic Keyboard — Distinction'],
];

let failures = 0;
function check(ok, label) {
    if (ok) console.log(`✓ ${label}`);
    else { console.error(`✗ ${label}`); failures++; }
}

// --- the four photos ship with the site, web-sized ---
for (const [file] of EXPECTED) {
    const p = path.join(PHOTO_DIR, file);
    check(fs.existsSync(p), `photo asset exists: ${file}`);
    if (fs.existsSync(p)) {
        const size = fs.statSync(p).size;
        check(size > 20000 && size < 900000, `photo is web-sized (${file}: ${size} bytes)`);
    }
}
const dirFiles = fs.readdirSync(PHOTO_DIR).filter(f => !f.startsWith('.'));
check(dirFiles.length === 4, `exactly4 photos in the asset dir (found ${dirFiles.length})`);

// --- exact mapping, identical in both seeds ---
for (const [file, student, title] of EXPECTED) {
    check(seedScript.includes(`"${file}"`) &&
          seedScript.includes(`"${student}"`) &&
          seedScript.includes(`"${title}"`),
        `seed script maps ${student} -> ${file}`);
    check(preview.includes(`file: '${file}'`) &&
          preview.includes(`student: '${student}'`) &&
          preview.includes(`title: '${title}'`),
        `preview seed maps ${student} -> ${file}`);
}
// Siri's photo belongs to the Initial certificate, never Grade 1
const siriBlock = seedScript.slice(seedScript.indexOf('Siri Hosangadi'));
check(/Siri Hosangadi[\s\S]{0,400}Trinity Initial Electronic Keyboard — Distinction[\s\S]{0,120}siri-hosangadi-trinity-keyboard-initial\.jpg/
          .test(seedScript),
    "seed script: Siri photo links to the Initial achievement (not Grade 1)");

// --- backend serves the photo as a relative bundled-asset URL ---
check(/"photo": photo_url/.test(serializer), 'serializer exposes a photo field');
check(/achievement-photos/.test(serializer), 'serializer resolves photos from assets/achievement-photos');
check(/cert_static/.test(serializer) && /assets["], "certificates"/.test(serializer),
    'serializer exposes static URLs for bundled certificates (img cannot send Bearer)');

// --- portal renders the grand gallery ---
check(/function proudMoments\(/.test(portal), 'portal.js defines the Proud Moments gallery');
check(/proudMoments\(list\)/.test(portal), 'gallery is rendered on the Hall of Fame page');
check(/data-action="view-photo"/.test(portal), 'gallery photos open in a lightbox');
check(/action === 'view-photo'/.test(portal), 'view-photo action is handled');
check(/a\.photo/.test(portal), 'dashboard strip prefers the celebration photo');
check(/aspect-ratio: 3 \/ 4/.test(css) && /object-fit: contain/.test(css),
    'gallery frames show the whole photo (no cropping)');
check(/\.hall__proud\b/.test(css) && /\.hall-photo__frame/.test(css),
    'gallery styles exist in portal.css');
check(/hall-photo__badge/.test(css), 'result badge styled for gallery photos');

// --- preview parity: seed version bumped so returning demo visitors get photos ---
check(/seed_version = 5/.test(preview), 'preview seed_version bumped to 5');
check(/function seedAchievementPhotos\(/.test(preview), 'preview backfills achievement photos');

if (failures) {
    console.error(`${failures} check(s) failed`);
    process.exit(1);
}
console.log('all achievement-photo checks passed');
